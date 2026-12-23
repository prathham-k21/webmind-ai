"""Structured research report generation, listing, and PDF download endpoints (M5)."""

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    get_project_with_member,
    get_rag_service,
    get_workspace_with_member,
)
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError
from app.db.session import get_db
from app.models.report import ResearchReport
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.rag.service import GroundedRAGService
from app.retrieval.hydration import validate_retrieval_scope
from app.retrieval.types import RetrievalScope
from app.schemas.reports import ReportCreateRequest, ReportResponse
from app.services.report_pdf import build_report_pdf_bytes
from app.services.report_service import generate_and_persist_report

router = APIRouter(prefix="/reports", tags=["reports"])


def _to_report_response(report: ResearchReport) -> ReportResponse:
    data = report.report_data if isinstance(report.report_data, dict) else {}
    return ReportResponse(
        id=report.id,
        workspace_id=report.workspace_id,
        project_id=report.project_id,
        title=str(data.get("title") or report.title),
        research_objective=str(data.get("research_objective") or report.research_objective),
        executive_summary=str(data.get("executive_summary") or ""),
        sources_examined=list(data.get("sources_examined") or []),
        key_findings=list(data.get("key_findings") or []),
        comparative_analysis=data.get("comparative_analysis"),
        evidence_and_citations=list(data.get("evidence_and_citations") or []),
        limitations_and_gaps=list(data.get("limitations_and_gaps") or []),
        conclusion=str(data.get("conclusion") or ""),
        references=list(data.get("references") or []),
        insufficient_evidence=bool(
            data.get("insufficient_evidence", report.insufficient_evidence)
        ),
        insufficient_evidence_reason=data.get("insufficient_evidence_reason"),
        citation_validation=data["citation_validation"],
        retrieval_metadata=data["retrieval_metadata"],
        llm_metadata=data.get("llm_metadata"),
        created_at=report.created_at,
    )


def _get_authorized_report(
    *,
    report_id: uuid.UUID,
    db: Session,
    current_user: User,
) -> ResearchReport:
    report = db.scalar(select(ResearchReport).where(ResearchReport.id == report_id))
    if report is None:
        raise AppError(
            "Research report not found.",
            code="report_not_found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    get_workspace_with_member(workspace_id=report.workspace_id, db=db, user=current_user)
    return report


@router.post(
    "",
    response_model=ReportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate and persist a grounded structured research report",
)
def create_report(
    payload: ReportCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
    rag_service: GroundedRAGService = Depends(get_rag_service),
) -> ReportResponse:
    """Validate project/source scope, synthesize grounded report via RAG service, and persist."""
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

    report = generate_and_persist_report(
        db=db,
        current_user=current_user,
        settings=settings,
        rag_service=rag_service,
        workspace_id=payload.workspace_id,
        project_id=payload.project_id,
        research_objective=payload.research_objective,
        title_override=payload.title,
        source_ids=payload.source_ids,
        use_reranker=payload.use_reranker,
    )
    return _to_report_response(report)


@router.get(
    "",
    response_model=list[ReportResponse],
    summary="List persisted research reports in an authorized project or workspace",
)
def list_reports(
    project_id: uuid.UUID | None = Query(default=None),
    workspace_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[ReportResponse]:
    """List research reports scoped to the authorized project or workspace."""
    if project_id is not None:
        get_project_with_member(project_id=project_id, db=db, user=current_user)
        stmt = select(ResearchReport).where(ResearchReport.project_id == project_id)
    elif workspace_id is not None:
        get_workspace_with_member(workspace_id=workspace_id, db=db, user=current_user)
        stmt = select(ResearchReport).where(ResearchReport.workspace_id == workspace_id)
    else:
        stmt = (
            select(ResearchReport)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == ResearchReport.workspace_id)
            .where(WorkspaceMember.user_id == current_user.id)
        )

    rows = db.scalars(
        stmt.order_by(ResearchReport.created_at.desc()).offset(offset).limit(limit)
    ).all()
    return [_to_report_response(row) for row in rows]


@router.get(
    "/{report_id}",
    response_model=ReportResponse,
    summary="Get structured research report details",
)
def get_report(
    report_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ReportResponse:
    """Return a persisted ResearchReport if authorized."""
    report = _get_authorized_report(report_id=report_id, db=db, current_user=current_user)
    return _to_report_response(report)


@router.get(
    "/{report_id}/pdf",
    summary="Download formatted PDF export of a structured research report",
    responses={
        200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}}
    },
)
def download_report_pdf(
    report_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    """Render and stream a persisted ResearchReport as a downloadable application/pdf binary."""
    report = _get_authorized_report(report_id=report_id, db=db, current_user=current_user)
    pdf_bytes = build_report_pdf_bytes(report)
    filename = f"webmind-report-{str(report.id)[:8]}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
