"""Authentication and workspace-scoped authorization dependencies."""

from functools import lru_cache
import uuid

from fastapi import Depends, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.ingestion import CrawlJob
from app.models.knowledge import DataSource, Document
from app.models.project import Project
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember, WorkspaceRole
from app.rag.service import GroundedRAGService
from app.retrieval.dense import DenseRetriever
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.reranker import create_reranker_provider
from app.retrieval.sparse import SparseBM25Retriever
from app.embeddings.base import EmbeddingProvider
from app.embeddings.sentence_transformers_provider import create_embedding_provider
from app.llm.base import LLMProvider
from app.llm.factory import create_llm_provider
from app.storage.base import ObjectStorage
from app.storage.s3 import create_object_storage
from app.vector_store.qdrant_store import QdrantStore

_bearer_scheme = HTTPBearer(auto_error=False)

WRITE_ROLES = {WorkspaceRole.OWNER, WorkspaceRole.ADMIN, WorkspaceRole.EDITOR}
ADMIN_ROLES = {WorkspaceRole.OWNER, WorkspaceRole.ADMIN}


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    """Validate Bearer JWT and return the active authenticated User."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise AppError(
            "Authentication credentials were not provided.",
            code="not_authenticated",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    payload = decode_access_token(credentials.credentials, settings)
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise AppError(
            "Invalid authentication token subject.",
            code="invalid_token",
            status_code=status.HTTP_401_UNAUTHORIZED,
        ) from exc

    user = db.scalar(select(User).where(User.id == user_id))
    if user is None or not user.is_active:
        raise AppError(
            "Authenticated user not found or inactive.",
            code="user_inactive_or_missing",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    return user


def get_workspace_with_member(
    *,
    workspace_id: uuid.UUID,
    db: Session,
    user: User,
    allowed_roles: set[WorkspaceRole] | None = None,
) -> tuple[Workspace, WorkspaceMember]:
    """Load a workspace and enforce membership + optional role checks."""
    workspace = db.scalar(select(Workspace).where(Workspace.id == workspace_id))
    if workspace is None:
        raise AppError(
            "Workspace not found.",
            code="workspace_not_found",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    member = db.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user.id,
        )
    )
    if member is None:
        raise AppError(
            "You do not have access to this workspace.",
            code="workspace_access_denied",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    if allowed_roles is not None and member.role not in {r.value for r in allowed_roles}:
        raise AppError(
            "Insufficient permissions in this workspace.",
            code="insufficient_workspace_role",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    return workspace, member


def get_project_with_member(
    *,
    project_id: uuid.UUID,
    db: Session,
    user: User,
    allowed_roles: set[WorkspaceRole] | None = None,
) -> tuple[Project, WorkspaceMember]:
    """Load a project and enforce membership in its parent workspace."""
    project = db.scalar(select(Project).where(Project.id == project_id))
    if project is None:
        raise AppError(
            "Project not found.",
            code="project_not_found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    _, member = get_workspace_with_member(
        workspace_id=project.workspace_id,
        db=db,
        user=user,
        allowed_roles=allowed_roles,
    )
    return project, member


def get_source_with_member(
    *,
    source_id: uuid.UUID,
    db: Session,
    user: User,
    allowed_roles: set[WorkspaceRole] | None = None,
) -> tuple[DataSource, Project, WorkspaceMember]:
    """Load a data source and enforce membership in its project's workspace."""
    source = db.scalar(select(DataSource).where(DataSource.id == source_id))
    if source is None:
        raise AppError(
            "Data source not found.",
            code="source_not_found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    project, member = get_project_with_member(
        project_id=source.project_id,
        db=db,
        user=user,
        allowed_roles=allowed_roles,
    )
    return source, project, member


def get_document_with_member(
    *,
    document_id: uuid.UUID,
    db: Session,
    user: User,
) -> tuple[Document, DataSource, Project, WorkspaceMember]:
    """Load a document and enforce membership in its workspace."""
    document = db.scalar(select(Document).where(Document.id == document_id))
    if document is None:
        raise AppError(
            "Document not found.",
            code="document_not_found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    source, project, member = get_source_with_member(
        source_id=document.data_source_id,
        db=db,
        user=user,
    )
    return document, source, project, member


def get_crawl_job_with_member(
    *,
    job_id: uuid.UUID,
    db: Session,
    user: User,
    allowed_roles: set[WorkspaceRole] | None = None,
) -> tuple[CrawlJob, WorkspaceMember]:
    """Load a crawl job and enforce membership in its workspace."""
    job = db.scalar(select(CrawlJob).where(CrawlJob.id == job_id))
    if job is None:
        raise AppError(
            "Crawl job not found.",
            code="crawl_job_not_found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    _, member = get_workspace_with_member(
        workspace_id=job.workspace_id,
        db=db,
        user=user,
        allowed_roles=allowed_roles,
    )
    return job, member


@lru_cache
def _cached_qdrant_store(
    url: str,
    collection_name: str,
    embedding_model: str,
    embedding_dimension: int,
) -> QdrantStore:
    return QdrantStore(
        url=url,
        collection_name=collection_name,
        embedding_model=embedding_model,
        embedding_dimension=embedding_dimension,
    )


def get_qdrant_store(settings: Settings = Depends(get_settings)) -> QdrantStore:
    """Dependency returning a safely cached persistent QdrantStore."""
    return _cached_qdrant_store(
        settings.QDRANT_URL,
        settings.QDRANT_COLLECTION_NAME,
        settings.EMBEDDING_MODEL,
        settings.EMBEDDING_DIMENSION,
    )


def get_object_storage(settings: Settings = Depends(get_settings)) -> ObjectStorage:
    """Dependency returning configured S3-compatible ObjectStorage."""
    return create_object_storage(settings)


def get_optional_object_storage(settings: Settings = Depends(get_settings)) -> ObjectStorage | None:
    """Return configured ObjectStorage if dependencies are available, else None."""
    try:
        return create_object_storage(settings)
    except Exception:
        return None


def get_embedding_provider(settings: Settings = Depends(get_settings)) -> EmbeddingProvider:
    """Dependency returning the configured lazy-loaded local EmbeddingProvider."""
    return create_embedding_provider(settings)


def get_llm_provider(settings: Settings = Depends(get_settings)) -> LLMProvider:
    """Dependency returning the configured LLMProvider (local Ollama default)."""
    return create_llm_provider(settings)


def get_hybrid_retriever(
    settings: Settings = Depends(get_settings),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider),
    qdrant_store: QdrantStore = Depends(get_qdrant_store),
) -> HybridRetriever:
    """Build HybridRetriever using default Dense + BM25 + RRF (reranker opt-in only)."""
    dense = DenseRetriever(embedding_provider=embedding_provider, qdrant_store=qdrant_store)
    sparse = SparseBM25Retriever(k1=settings.BM25_K1, b=settings.BM25_B)
    reranker = create_reranker_provider(settings) if settings.RERANKER_ENABLED else None
    return HybridRetriever.from_settings(
        dense_retriever=dense,
        sparse_retriever=sparse,
        settings=settings,
        reranker=reranker,
    )


def get_rag_service(
    hybrid_retriever: HybridRetriever = Depends(get_hybrid_retriever),
    llm_provider: LLMProvider = Depends(get_llm_provider),
    settings: Settings = Depends(get_settings),
) -> GroundedRAGService:
    """Dependency wiring GroundedRAGService for grounded Q&A endpoints."""
    return GroundedRAGService(
        hybrid_retriever=hybrid_retriever,
        llm_provider=llm_provider,
        settings=settings,
    )
