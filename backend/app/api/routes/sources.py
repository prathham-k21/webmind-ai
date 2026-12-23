"""Knowledge base DataSource registration and management endpoints."""

from collections.abc import Callable
import logging
import uuid

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import (
    WRITE_ROLES,
    get_current_user,
    get_embedding_provider,
    get_optional_object_storage,
    get_project_with_member,
    get_qdrant_store,
    get_source_with_member,
    get_workspace_with_member,
)
from app.api.routes.crawl_jobs import enqueue_crawl_job_for_source, get_crawl_dispatcher
from app.api.routes.documents import _serialize_documents_with_active_metadata
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.db.session import get_db
from app.embeddings.base import EmbeddingProvider
from app.models.knowledge import DataSource, Document
from app.models.project import Project
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.schemas.ingestion import CrawlJobRead, SourceCrawlRequest
from app.schemas.knowledge import DataSourceCreate, DataSourceRead, DocumentRead
from app.services.ingestion_service import ingest_uploaded_pdf
from app.services.outbox_service import (
    collect_snapshot_keys_for_scope,
    enqueue_delete_outbox_event,
    process_outbox_event,
)
from app.services.url_utils import compute_url_hash, normalize_and_validate_url
from app.storage.base import ObjectStorage
from app.vector_store.qdrant_store import QdrantStore

logger = logging.getLogger("webmind.sources")

router = APIRouter(prefix="/sources", tags=["sources"])


@router.post(
    "",
    response_model=DataSourceRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a website URL data source in a project",
)
def create_source(
    payload: DataSourceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DataSourceRead:
    """Validate and register a DataSource and its initial Document metadata record."""
    project, _ = get_project_with_member(
        project_id=payload.project_id,
        db=db,
        user=current_user,
        allowed_roles=WRITE_ROLES,
    )

    clean_url, canonical_url, domain = normalize_and_validate_url(payload.url)
    url_hash = compute_url_hash(canonical_url)

    existing = db.scalar(
        select(DataSource).where(
            DataSource.project_id == payload.project_id,
            DataSource.url_hash == url_hash,
        )
    )
    if existing is not None:
        raise AppError(
            "This URL is already registered in the selected project.",
            code="duplicate_data_source",
            status_code=status.HTTP_409_CONFLICT,
        )

    source = DataSource(
        project_id=payload.project_id,
        url=clean_url,
        canonical_url=canonical_url,
        url_hash=url_hash,
        domain=domain,
        status="pending",
    )
    db.add(source)
    db.flush()

    initial_document = db.scalar(
        select(Document).where(
            Document.project_id == payload.project_id,
            Document.url_hash == url_hash,
        )
    )
    if initial_document is None:
        initial_document = Document(
            data_source_id=source.id,
            project_id=payload.project_id,
            workspace_id=project.workspace_id,
            canonical_url=canonical_url,
            url_hash=url_hash,
            title=None,
            content_hash=None,
            status="registered",
        )
        db.add(initial_document)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(
            "This URL is already registered in the selected project.",
            code="duplicate_data_source",
            status_code=status.HTTP_409_CONFLICT,
        ) from exc

    db.refresh(source)
    return DataSourceRead.model_validate(source)


@router.post(
    "/upload-pdf",
    response_model=DocumentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Explicitly upload and index a local PDF file into a project",
)
def upload_local_pdf(
    project_id: uuid.UUID = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    storage: ObjectStorage | None = Depends(get_optional_object_storage),
    embedder: EmbeddingProvider = Depends(get_embedding_provider),
    qdrant: QdrantStore = Depends(get_qdrant_store),
) -> DocumentRead:
    """Validate, extract, chunk, and index an uploaded PDF via the existing ingestion pipeline."""
    project, _ = get_project_with_member(
        project_id=project_id,
        db=db,
        user=current_user,
        allowed_roles=WRITE_ROLES,
    )

    max_bytes = settings.PDF_MAX_DOWNLOAD_BYTES
    chunks: list[bytes] = []
    total_read = 0
    try:
        while True:
            chunk = file.file.read(65536)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > max_bytes:
                raise AppError(
                    f"Uploaded PDF exceeds maximum allowed size ({max_bytes} bytes).",
                    code="pdf_file_too_large",
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                )
            chunks.append(chunk)
    finally:
        file.file.close()

    doc = ingest_uploaded_pdf(
        db,
        workspace_id=project.workspace_id,
        project_id=project.id,
        filename=file.filename,
        raw_bytes=b"".join(chunks),
        settings=settings,
        storage=storage,
        embedder=embedder,
        qdrant=qdrant,
    )
    return _serialize_documents_with_active_metadata(db, [doc])[0]


@router.get("", response_model=list[DataSourceRead], summary="List accessible data sources")
def list_sources(
    project_id: uuid.UUID | None = Query(default=None),
    workspace_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[DataSourceRead]:
    """List data sources filtered by project or workspace, strictly scoped by membership."""
    if project_id is not None:
        get_project_with_member(project_id=project_id, db=db, user=current_user)
        rows = db.scalars(
            select(DataSource)
            .where(DataSource.project_id == project_id)
            .order_by(DataSource.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return [DataSourceRead.model_validate(row) for row in rows]

    if workspace_id is not None:
        get_workspace_with_member(workspace_id=workspace_id, db=db, user=current_user)
        rows = db.scalars(
            select(DataSource)
            .join(Project, Project.id == DataSource.project_id)
            .where(Project.workspace_id == workspace_id)
            .order_by(DataSource.created_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return [DataSourceRead.model_validate(row) for row in rows]

    rows = db.scalars(
        select(DataSource)
        .join(Project, Project.id == DataSource.project_id)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Project.workspace_id)
        .where(WorkspaceMember.user_id == current_user.id)
        .order_by(DataSource.created_at.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return [DataSourceRead.model_validate(row) for row in rows]


@router.post(
    "/{source_id}/crawl",
    response_model=CrawlJobRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Trigger an asynchronous crawl for a registered data source",
)
def trigger_source_crawl(
    source_id: uuid.UUID,
    payload: SourceCrawlRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    dispatch_fn: Callable[[uuid.UUID], str] = Depends(get_crawl_dispatcher),
) -> CrawlJobRead:
    """Trigger an asynchronous CrawlJob for an existing DataSource."""
    source, project, _ = get_source_with_member(
        source_id=source_id,
        db=db,
        user=current_user,
        allowed_roles=WRITE_ROLES,
    )
    opts = payload or SourceCrawlRequest()
    job = enqueue_crawl_job_for_source(
        db=db,
        source=source,
        project=project,
        user=current_user,
        crawl_mode=opts.crawl_mode,
        max_depth=opts.max_depth,
        max_pages=opts.max_pages,
        settings=settings,
        dispatch_fn=dispatch_fn,
    )
    return CrawlJobRead.model_validate(job)


@router.get("/{source_id}", response_model=DataSourceRead, summary="Get data source by ID")
def get_source(
    source_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DataSourceRead:
    """Return a single DataSource if the user belongs to its workspace."""
    source, _, _ = get_source_with_member(source_id=source_id, db=db, user=current_user)
    return DataSourceRead.model_validate(source)


@router.delete(
    "/{source_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a data source",
)
def delete_source(
    source_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    qdrant: QdrantStore = Depends(get_qdrant_store),
    storage: ObjectStorage | None = Depends(get_optional_object_storage),
) -> Response:
    """Delete a DataSource (write role required) and enqueue/process vector + snapshot cleanup."""
    source, project, _ = get_source_with_member(
        source_id=source_id,
        db=db,
        user=current_user,
        allowed_roles=WRITE_ROLES,
    )
    workspace_id = project.workspace_id
    storage_keys = collect_snapshot_keys_for_scope(
        db,
        workspace_id=workspace_id,
        project_id=project.id,
        source_id=source_id,
    )
    outbox = enqueue_delete_outbox_event(
        db,
        workspace_id=workspace_id,
        project_id=project.id,
        source_id=source_id,
        storage_keys=storage_keys,
        scope="source_delete",
    )
    db.delete(source)
    db.commit()

    process_outbox_event(db, outbox.id, qdrant=qdrant, storage=storage)
    db.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)
