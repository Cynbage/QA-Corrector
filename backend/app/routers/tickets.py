"""人工纠错工单、四眼审核与全局审计留痕接口（Spec 01 4.4）。"""

from __future__ import annotations

from typing import NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..schemas import (
    AuditLogOut,
    TicketCorrectRequest,
    TicketDetailResponse,
    TicketFromQaRequest,
    TicketListResponse,
    TicketOut,
    TicketReviewRequest,
)
from ..services.workflow_service import (
    WorkflowError,
    create_or_update_ticket_from_qa,
    get_ticket_detail,
    list_audit_logs as list_audit_logs_service,
    list_tickets as list_tickets_service,
    review_ticket as review_ticket_service,
    submit_correction as submit_correction_service,
)

router = APIRouter(prefix="/api/tickets", tags=["tickets"])
audit_router = APIRouter(prefix="/api", tags=["audit"])

CORRECTION_ACTOR_ID = "analyst_zhang"


def _ensure_correction_permission(analyst_id: str) -> None:
    """纠错提交仅开放给高级行业分析师张工；员工与复核人只能查看。"""
    if analyst_id != CORRECTION_ACTOR_ID:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "CORRECTION_FORBIDDEN",
                "message": "仅高级行业分析师张工可以填写或提交纠错，当前角色为只读权限。",
            },
        )


def _raise_workflow_http(exc: WorkflowError) -> NoReturn:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("", response_model=TicketListResponse)
def list_tickets_endpoint(
    status: str = Query(default="ALL"),
    db: Session = Depends(get_db),
) -> TicketListResponse:
    try:
        return list_tickets_service(db, status)
    except WorkflowError as exc:
        _raise_workflow_http(exc)


@router.post("/from-qa", response_model=TicketOut)
def create_ticket_from_qa(
    payload: TicketFromQaRequest,
    db: Session = Depends(get_db),
) -> TicketOut:
    _ensure_correction_permission(payload.analyst_id)
    try:
        ticket = create_or_update_ticket_from_qa(db, payload)
    except WorkflowError as exc:
        _raise_workflow_http(exc)
    return TicketOut.model_validate(ticket)


@router.get("/{ticket_id}", response_model=TicketDetailResponse)
def get_ticket(
    ticket_id: str,
    db: Session = Depends(get_db),
) -> TicketDetailResponse:
    try:
        return get_ticket_detail(db, ticket_id)
    except WorkflowError as exc:
        _raise_workflow_http(exc)


@router.put("/{ticket_id}/correct", response_model=TicketOut)
def correct_ticket(
    ticket_id: str,
    payload: TicketCorrectRequest,
    db: Session = Depends(get_db),
) -> TicketOut:
    _ensure_correction_permission(payload.analyst_id)
    try:
        ticket = submit_correction_service(db, ticket_id, payload)
    except WorkflowError as exc:
        _raise_workflow_http(exc)
    return TicketOut.model_validate(ticket)


@router.post("/{ticket_id}/review", response_model=TicketOut)
def review_ticket_endpoint(
    ticket_id: str,
    payload: TicketReviewRequest,
    db: Session = Depends(get_db),
) -> TicketOut:
    try:
        ticket = review_ticket_service(db, ticket_id, payload)
    except WorkflowError as exc:
        _raise_workflow_http(exc)
    return TicketOut.model_validate(ticket)


@audit_router.get("/audit-logs", response_model=list[AuditLogOut])
def get_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    entity_type: str = Query(default="ALL"),
    db: Session = Depends(get_db),
) -> list[AuditLogOut]:
    try:
        return list_audit_logs_service(db, limit=limit, entity_type=entity_type)
    except WorkflowError as exc:
        _raise_workflow_http(exc)


__all__ = ["router", "audit_router"]
