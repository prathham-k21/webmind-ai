"""Grounded Question-Answering and lightweight follow-up conversation routes (M4.5)."""

from collections.abc import Iterator
from datetime import UTC, datetime
import json
import logging
import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    get_project_with_member,
    get_rag_service,
    get_workspace_with_member,
)
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.core.security import enforce_ask_rate_limit
from app.db.session import get_db
from app.models.conversation import ResearchConversation, ResearchMessage
from app.models.user import User
from app.rag.service import GroundedRAGService, RAGAnswerResult
from app.retrieval.hydration import validate_retrieval_scope
from app.retrieval.types import RetrievalScope
from app.schemas.ask import (
    AskRequest,
    AskResponse,
    CitationResponse,
    CitationValidationResponse,
    ConversationDetailResponse,
    ConversationMessageRead,
    LLMMetadataResponse,
    RetrievalMetadataResponse,
)

logger = logging.getLogger("webmind.api.ask")

router = APIRouter(prefix="/ask", tags=["ask"])

_STREAM_OPENAPI_DESCRIPTION = (
    "Server-Sent Events (`text/event-stream`) stream emitting:\n"
    "- `start`: `{\"conversation_id\", \"turn_number\"}`\n"
    "- `chunk`: `{\"delta\", \"accumulated_text\", \"citations_validated\": false}` "
    "(incremental unvalidated text)\n"
    "- `final`: serialized `AskResponse` JSON with validated citations (`citations_validated: true`)\n"
    "- `error`: `{\"code\", \"message\"}` if generation fails mid-stream\n"
)


def _format_sse(event_name: str, payload: dict[str, object]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"


def _to_ask_response(
    *,
    result: RAGAnswerResult,
    conversation_id: uuid.UUID,
    turn_number: int,
) -> AskResponse:
    trace = result.retrieval_trace
    val = result.citation_validation
    return AskResponse(
        answer=result.answer,
        citations=[
            CitationResponse(
                citation_id=c.citation_id,
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                document_version_id=c.document_version_id,
                source_id=c.source_id,
                canonical_url=c.canonical_url,
                title=c.title,
                section_heading=c.section_heading,
                chunk_index=c.chunk_index,
                excerpt=c.excerpt,
                rrf_score=c.rrf_score,
                dense_score=c.dense_score,
                bm25_score=c.bm25_score,
                rerank_score=c.rerank_score,
                page_number=c.page_number,
                page_numbers=list(c.page_numbers),
            )
            for c in result.citations
        ],
        insufficient_evidence=result.insufficient_evidence,
        insufficient_evidence_reason=result.insufficient_evidence_reason,
        citation_validation=CitationValidationResponse(
            valid_citation_ids=list(val.valid_citation_ids),
            invalid_citation_ids=list(val.invalid_citation_ids),
            total_claims=val.total_claims,
            cited_claims=val.cited_claims,
            citation_coverage=val.citation_coverage,
            mean_lexical_overlap=val.mean_lexical_overlap,
            has_invalid_citations=val.has_invalid_citations,
        ),
        conversation_id=conversation_id,
        turn_number=turn_number,
        remaining_turns=None,
        retrieval_metadata=RetrievalMetadataResponse(
            dense_candidate_count=trace.dense_candidate_count,
            sparse_candidate_count=trace.sparse_candidate_count,
            unique_candidate_count=trace.unique_candidate_count,
            final_candidate_count=trace.final_candidate_count,
            dropped_invalid_count=trace.dropped_invalid_count,
            reranker_enabled=trace.reranker_enabled,
            reranker_applied=trace.reranker_applied,
            reranker_status=trace.reranker_status,
            total_latency_ms=trace.total_latency_ms,
        ),
        llm_metadata=(
            LLMMetadataResponse(
                provider=result.llm_metadata.provider,
                model=result.llm_metadata.model,
                latency_ms=result.llm_metadata.latency_ms,
                prompt_tokens=result.llm_metadata.prompt_tokens,
                completion_tokens=result.llm_metadata.completion_tokens,
                total_tokens=result.llm_metadata.total_tokens,
            )
            if result.llm_metadata is not None
            else None
        ),
    )


def _validate_and_load_ask_context(
    *,
    payload: AskRequest,
    db: Session,
    current_user: User,
    settings: Settings,
) -> tuple[
    RetrievalScope,
    ResearchConversation | None,
    list[tuple[str, str]],
    int,
]:
    """Validate workspace membership, project/source scope, ownership, and 4-turn limit."""
    get_workspace_with_member(
        workspace_id=payload.workspace_id,
        db=db,
        user=current_user,
    )
    project, _ = get_project_with_member(
        project_id=payload.project_id,
        db=db,
        user=current_user,
    )
    if project.workspace_id != payload.workspace_id:
        raise AppError(
            "Project does not belong to the requested workspace.",
            code="project_workspace_mismatch",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    scope = RetrievalScope.build(
        workspace_id=payload.workspace_id,
        project_id=payload.project_id,
        source_ids=payload.source_ids,
    )
    validate_retrieval_scope(db, scope)

    conversation: ResearchConversation | None = None
    history: list[tuple[str, str]] = []
    history_msg_limit = settings.RAG_MAX_HISTORY_TURNS * 2

    if payload.conversation_id is not None:
        conversation = db.scalar(
            select(ResearchConversation).where(
                ResearchConversation.id == payload.conversation_id
            )
        )
        if conversation is None:
            raise AppError(
                "Research conversation not found.",
                code="conversation_not_found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if conversation.user_id != current_user.id:
            raise AppError(
                "You do not have access to this conversation.",
                code="conversation_access_denied",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        if (
            conversation.workspace_id != payload.workspace_id
            or conversation.project_id != payload.project_id
        ):
            raise AppError(
                "Conversation does not belong to the specified workspace and project.",
                code="conversation_scope_mismatch",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        # Bound loaded history window regardless of total conversation length
        recent_desc = db.scalars(
            select(ResearchMessage)
            .where(ResearchMessage.conversation_id == conversation.id)
            .order_by(ResearchMessage.turn_number.desc(), ResearchMessage.created_at.desc())
            .limit(history_msg_limit)
        ).all()
        history = [(msg.role, msg.content) for msg in reversed(recent_desc)]
        turn_number = conversation.user_turn_count + 1
    else:
        turn_number = 1

    return scope, conversation, history, turn_number


def _persist_turn(
    *,
    db: Session,
    conversation: ResearchConversation | None,
    new_conversation_id: uuid.UUID,
    user: User,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    question: str,
    rag_result: RAGAnswerResult,
) -> tuple[ResearchConversation, int]:
    """Atomically create or advance a conversation by one user/assistant turn pair."""
    now = datetime.now(UTC)
    if conversation is None:
        created = ResearchConversation(
            id=new_conversation_id,
            user_id=user.id,
            workspace_id=workspace_id,
            project_id=project_id,
            user_turn_count=1,
            created_at=now,
            updated_at=now,
        )
        db.add(created)
        db.flush()
        db.add(
            ResearchMessage(
                conversation_id=created.id,
                turn_number=1,
                role="user",
                content=question,
                insufficient_evidence=False,
            )
        )
        db.add(
            ResearchMessage(
                conversation_id=created.id,
                turn_number=1,
                role="assistant",
                content=rag_result.answer,
                insufficient_evidence=rag_result.insufficient_evidence,
            )
        )
        db.commit()
        db.refresh(created)
        return created, 1

    conv_id = conversation.id
    for attempt in range(4):
        # End any stale read snapshot before acquiring row lock / latest turn count
        db.expire_all()
        locked = db.scalar(
            select(ResearchConversation)
            .where(ResearchConversation.id == conv_id)
            .with_for_update()
        )
        if locked is None:
            raise AppError(
                "Research conversation not found.",
                code="conversation_not_found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        max_existing = db.scalar(
            select(func.coalesce(func.max(ResearchMessage.turn_number), 0)).where(
                ResearchMessage.conversation_id == locked.id
            )
        )
        turn_number = max(locked.user_turn_count, int(max_existing or 0)) + 1
        db.add(
            ResearchMessage(
                conversation_id=locked.id,
                turn_number=turn_number,
                role="user",
                content=question,
                insufficient_evidence=False,
            )
        )
        db.add(
            ResearchMessage(
                conversation_id=locked.id,
                turn_number=turn_number,
                role="assistant",
                content=rag_result.answer,
                insufficient_evidence=rag_result.insufficient_evidence,
            )
        )
        locked.user_turn_count = turn_number
        locked.updated_at = datetime.now(UTC)
        try:
            db.commit()
            db.refresh(locked)
            return locked, turn_number
        except IntegrityError:
            db.rollback()
            if attempt == 3:
                raise

    raise AppError(
        "Unable to persist conversation turn due to concurrent updates.",
        code="conversation_conflict",
        status_code=status.HTTP_409_CONFLICT,
    )


def _serialize_conversation_detail(
    db: Session, conversation: ResearchConversation
) -> ConversationDetailResponse:
    messages = db.scalars(
        select(ResearchMessage)
        .where(ResearchMessage.conversation_id == conversation.id)
        .order_by(ResearchMessage.turn_number.asc(), ResearchMessage.created_at.asc())
    ).all()
    return ConversationDetailResponse(
        id=conversation.id,
        workspace_id=conversation.workspace_id,
        project_id=conversation.project_id,
        user_turn_count=conversation.user_turn_count,
        messages=[ConversationMessageRead.model_validate(m) for m in messages],
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
    )


@router.get(
    "/conversations/latest",
    response_model=ConversationDetailResponse | None,
    summary="Fetch the latest persisted conversation for a workspace/project",
)
def get_latest_conversation(
    workspace_id: uuid.UUID = Query(...),
    project_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ConversationDetailResponse | None:
    """Restore the most recent conversation for the authenticated user across reloads."""
    get_workspace_with_member(workspace_id=workspace_id, db=db, user=current_user)
    project, _ = get_project_with_member(project_id=project_id, db=db, user=current_user)
    if project.workspace_id != workspace_id:
        raise AppError(
            "Project does not belong to the requested workspace.",
            code="project_workspace_mismatch",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    latest = db.scalar(
        select(ResearchConversation)
        .where(
            ResearchConversation.user_id == current_user.id,
            ResearchConversation.workspace_id == workspace_id,
            ResearchConversation.project_id == project_id,
        )
        .order_by(
            ResearchConversation.updated_at.desc(),
            ResearchConversation.created_at.desc(),
            ResearchConversation.user_turn_count.desc(),
        )
        .limit(1)
    )
    if latest is None:
        return None
    return _serialize_conversation_detail(db, latest)


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailResponse,
    summary="Fetch persisted messages for a specific conversation",
)
def get_conversation_detail(
    conversation_id: uuid.UUID,
    workspace_id: uuid.UUID = Query(...),
    project_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ConversationDetailResponse:
    """Return a persisted ResearchConversation owned by the authenticated user."""
    get_workspace_with_member(workspace_id=workspace_id, db=db, user=current_user)
    project, _ = get_project_with_member(project_id=project_id, db=db, user=current_user)
    if project.workspace_id != workspace_id:
        raise AppError(
            "Project does not belong to the requested workspace.",
            code="project_workspace_mismatch",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    conv = db.scalar(
        select(ResearchConversation).where(ResearchConversation.id == conversation_id)
    )
    if conv is None:
        raise AppError(
            "Research conversation not found.",
            code="conversation_not_found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    if conv.user_id != current_user.id:
        raise AppError(
            "You do not have access to this conversation.",
            code="conversation_access_denied",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    if conv.workspace_id != workspace_id or conv.project_id != project_id:
        raise AppError(
            "Conversation does not belong to the specified workspace and project.",
            code="conversation_scope_mismatch",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    return _serialize_conversation_detail(db, conv)


@router.post(
    "",
    response_model=AskResponse,
    summary="Submit a grounded research question",
    description=(
        "Execute fresh hybrid retrieval + grounded LLM generation within an authorized workspace "
        "and project scope, returning validated inline citations with persistent conversation tracking."
    ),
    responses={
        401: {"description": "Missing or invalid Bearer authentication token."},
        403: {"description": "Workspace, project, source, or conversation access denied."},
        404: {"description": "Workspace, project, source, or conversation not found."},
        429: {"description": "Per-user research request rate limit exceeded."},
        502: {"description": "Upstream local LLM inference failure."},
        503: {"description": "Configured local LLM provider unavailable."},
        504: {"description": "Configured local LLM provider timed out."},
    },
)
def ask_question(
    payload: AskRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    rag_service: GroundedRAGService = Depends(get_rag_service),
) -> AskResponse:
    """Answer a research question grounded in active indexed workspace passages."""
    enforce_ask_rate_limit(request, settings, current_user.id)
    scope, conversation, history, _ = _validate_and_load_ask_context(
        payload=payload,
        db=db,
        current_user=current_user,
        settings=settings,
    )

    rag_result = rag_service.answer(
        db=db,
        question=payload.question,
        scope=scope,
        use_reranker=payload.use_reranker,
        conversation_history=history or None,
    )

    target_id = conversation.id if conversation is not None else uuid.uuid4()
    saved_conv, saved_turn = _persist_turn(
        db=db,
        conversation=conversation,
        new_conversation_id=target_id,
        user=current_user,
        workspace_id=payload.workspace_id,
        project_id=payload.project_id,
        question=payload.question,
        rag_result=rag_result,
    )

    logger.info(
        "Completed grounded Ask request",
        extra={
            "workspace_id": str(payload.workspace_id),
            "project_id": str(payload.project_id),
            "conversation_id": str(saved_conv.id),
            "turn_number": saved_turn,
            "insufficient_evidence": rag_result.insufficient_evidence,
        },
    )
    return _to_ask_response(
        result=rag_result,
        conversation_id=saved_conv.id,
        turn_number=saved_turn,
    )


@router.post(
    "/stream",
    summary="Stream a grounded research answer over Server-Sent Events",
    description=_STREAM_OPENAPI_DESCRIPTION,
    responses={
        200: {
            "description": "SSE event stream (`start`, `chunk`, `final`, `error`).",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        401: {"description": "Missing or invalid Bearer authentication token."},
        403: {"description": "Workspace, project, source, or conversation access denied."},
        404: {"description": "Workspace, project, source, or conversation not found."},
        429: {"description": "Per-user research request rate limit exceeded."},
    },
)
def ask_question_stream(
    payload: AskRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    rag_service: GroundedRAGService = Depends(get_rag_service),
) -> StreamingResponse:
    """Validate authorization before opening SSE stream, emit chunks, then validate & persist."""
    enforce_ask_rate_limit(request, settings, current_user.id)
    scope, conversation, history, turn_number = _validate_and_load_ask_context(
        payload=payload,
        db=db,
        current_user=current_user,
        settings=settings,
    )
    target_conv_id = conversation.id if conversation is not None else uuid.uuid4()

    def _event_stream() -> Iterator[str]:
        yield _format_sse(
            "start",
            {
                "conversation_id": str(target_conv_id),
                "turn_number": turn_number,
            },
        )
        try:
            for event in rag_service.answer_stream(
                db=db,
                question=payload.question,
                scope=scope,
                use_reranker=payload.use_reranker,
                conversation_history=history or None,
            ):
                if event.event_type == "chunk":
                    yield _format_sse(
                        "chunk",
                        {
                            "delta": event.delta,
                            "accumulated_text": event.accumulated_text,
                            "citations_validated": False,
                        },
                    )
                elif event.event_type == "final" and event.final_result is not None:
                    saved_conv, saved_turn = _persist_turn(
                        db=db,
                        conversation=conversation,
                        new_conversation_id=target_conv_id,
                        user=current_user,
                        workspace_id=payload.workspace_id,
                        project_id=payload.project_id,
                        question=payload.question,
                        rag_result=event.final_result,
                    )
                    ask_payload = _to_ask_response(
                        result=event.final_result,
                        conversation_id=saved_conv.id,
                        turn_number=saved_turn,
                    ).model_dump(mode="json")
                    ask_payload["citations_validated"] = True
                    yield _format_sse("final", ask_payload)
        except GeneratorExit:
            db.rollback()
            raise
        except AppError as exc:
            db.rollback()
            logger.warning(
                "Ask streaming failed with application error",
                extra={"code": exc.code, "conversation_id": str(target_conv_id)},
            )
            yield _format_sse("error", {"code": exc.code, "message": exc.message})
        except Exception:
            db.rollback()
            logger.exception(
                "Ask streaming failed unexpectedly",
                extra={"conversation_id": str(target_conv_id)},
            )
            yield _format_sse(
                "error",
                {"code": "internal_stream_error", "message": "An unexpected streaming error occurred."},
            )

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
