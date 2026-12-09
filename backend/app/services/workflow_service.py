"""人工纠错与双人四眼审核闭环（Spec 01 第 3 节状态机与硬性风控规则）。"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..models import AuditLog, Chunk, CorrectionTicket, Document, QaLog, utcnow
from ..schemas import (
    AuditLogOut,
    QaHistoryItemOut,
    TicketCorrectRequest,
    TicketDetailResponse,
    TicketFromQaRequest,
    TicketListResponse,
    TicketOut,
    TicketReviewRequest,
)
from .audit_service import log_audit
from .embedder import get_embedder
from .hybrid_index import get_hybrid_index
from .parser import build_embedding_text
from .rag_service import qa_log_to_history

VERIFIED_CORRECTIONS_DOC_ID = "doc_verified_corrections"
VERIFIED_CORRECTIONS_FILENAME = "经审核人工纠错权威知识库"
VERIFIED_CORRECTION_SECTION = "人工纠错权威条目"

TICKET_STATUSES: tuple[str, ...] = (
    "OPEN_ESCALATION",
    "DRAFT_SAVED",
    "PENDING_REVIEW",
    "APPROVED_INDEXED",
    "REJECTED",
)
EDITABLE_STATUSES = {"OPEN_ESCALATION", "DRAFT_SAVED", "REJECTED"}
REVIEWER_ACTOR_IDS = {"analyst_wang", "reviewer_li"}
AUDIT_ENTITY_TYPES = ("DOCUMENT", "QA", "TICKET", "KNOWLEDGE_BASE")


class WorkflowError(Exception):
    """工作流业务异常（由路由转换为对应 HTTP 状态码）。"""

    def __init__(
        self,
        message: str,
        status_code: int = 400,
        detail: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.detail = detail if detail is not None else message


class MakerCheckerViolationError(WorkflowError):
    """违反四眼原则：纠错提交人试图审核自己的工单。"""

    def __init__(self) -> None:
        message = (
            "违反双人复核（四眼原则）：待审核条目必须由第二人确认，"
            "纠错提交人不能审核自己的工单。"
        )
        super().__init__(
            message,
            status_code=403,
            detail={"code": "MAKER_CHECKER_VIOLATION", "message": message},
        )


# --------------------------------------------------------------------------- #
# 通用辅助
# --------------------------------------------------------------------------- #
def _get_ticket(db: Session, ticket_id: str) -> CorrectionTicket:
    ticket = db.get(CorrectionTicket, ticket_id)
    if ticket is None:
        raise WorkflowError("纠错工单不存在", status_code=404)
    return ticket


def _ticket_snapshot(ticket: CorrectionTicket) -> dict[str, Any]:
    return {
        "status": ticket.status,
        "enqueue_review": ticket.enqueue_review,
        "analyst_id": ticket.analyst_id,
        "reviewer_id": ticket.reviewer_id,
        "corrected_answer": ticket.corrected_answer,
        "kb_chunk_id": ticket.kb_chunk_id,
    }


def _effective_answer(request_answer: str | None, ticket: CorrectionTicket | None) -> str | None:
    if request_answer is not None:
        return request_answer
    return ticket.corrected_answer if ticket is not None else None


def _validate_review_enqueue(corrected_answer: str | None) -> None:
    if corrected_answer is None or len(corrected_answer.strip()) < 5:
        raise WorkflowError(
            "提交待审核队列时，权威修正答案去除首尾空白后长度必须不少于 5 个字符",
            status_code=400,
        )


def _target_status(enqueue_review: bool) -> str:
    return "PENDING_REVIEW" if enqueue_review else "DRAFT_SAVED"


def _apply_correction_fields(
    ticket: CorrectionTicket,
    request: TicketFromQaRequest | TicketCorrectRequest,
) -> None:
    if request.error_category is not None:
        ticket.error_category = request.error_category
    if request.corrected_answer is not None:
        ticket.corrected_answer = request.corrected_answer
    if request.evidence_note is not None:
        ticket.evidence_note = request.evidence_note
    if request.company is not None:
        ticket.company = request.company
    if request.report_period is not None:
        ticket.report_period = request.report_period
    ticket.enqueue_review = request.enqueue_review
    ticket.analyst_id = request.analyst_id
    ticket.analyst_name = request.analyst_name
    if ticket.corrected_answer:
        ticket.corrected_at = utcnow()


def _write_correction_audit(
    db: Session,
    ticket: CorrectionTicket,
    *,
    action: str,
    before: dict[str, Any] | None,
    detail: str,
    actor_id: str,
    actor_name: str,
) -> None:
    log_audit(
        db,
        entity_type="TICKET",
        entity_id=ticket.id,
        action=action,
        detail=detail,
        actor_id=actor_id,
        actor_name=actor_name,
        actor_role="ANALYST",
        before_state=before,
        after_state=_ticket_snapshot(ticket),
        commit=False,
    )


# --------------------------------------------------------------------------- #
# 工单创建 / 编辑
# --------------------------------------------------------------------------- #
def create_or_update_ticket_from_qa(
    db: Session,
    request: TicketFromQaRequest,
) -> CorrectionTicket:
    """分析师主动标记错题：存在未入库工单则复用更新，否则新建 MANUAL_FLAGGED 工单。"""
    qa_log = db.get(QaLog, request.qa_log_id)
    if qa_log is None:
        raise WorkflowError("关联的问答记录不存在", status_code=404)

    ticket = (
        db.query(CorrectionTicket)
        .filter(
            CorrectionTicket.qa_log_id == qa_log.id,
            CorrectionTicket.status != "APPROVED_INDEXED",
        )
        .order_by(CorrectionTicket.updated_at.desc())
        .first()
    )
    created = ticket is None
    before = _ticket_snapshot(ticket) if ticket else None

    effective_answer = _effective_answer(request.corrected_answer, ticket)
    if request.enqueue_review:
        _validate_review_enqueue(effective_answer)

    if ticket is None:
        parsed: dict[str, Any] = {}
        try:
            parsed = json.loads(qa_log.parsed_query_json or "{}")
        except (TypeError, ValueError):
            parsed = {}
        if not isinstance(parsed, dict):
            parsed = {}
        ticket = CorrectionTicket(
            qa_log_id=qa_log.id,
            question=qa_log.question,
            original_answer=qa_log.answer,
            original_decision=qa_log.decision,
            trigger_source="MANUAL_FLAGGED",
            trigger_reason=(
                f"投研分析师主动标记错题（错误类别：{request.error_category or 'OTHER'}）"
            ),
            status=_target_status(request.enqueue_review),
            company=request.company or parsed.get("company"),
            report_period=request.report_period or parsed.get("report_period"),
            error_category=request.error_category,
            corrected_answer=request.corrected_answer,
            evidence_note=request.evidence_note,
            enqueue_review=request.enqueue_review,
            analyst_id=request.analyst_id,
            analyst_name=request.analyst_name,
            corrected_at=utcnow() if request.corrected_answer else None,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        db.add(ticket)
        db.flush()
    else:
        _apply_correction_fields(ticket, request)
        ticket.status = _target_status(request.enqueue_review)
        ticket.updated_at = utcnow()

    if created:
        _write_correction_audit(
            db,
            ticket,
            action="TICKET_MANUAL_FLAGGED",
            before=None,
            detail=(
                f"分析师标记错题并创建纠错工单：原始决策={ticket.original_decision}，"
                f"错误类别={ticket.error_category or 'OTHER'}。"
            ),
            actor_id=request.analyst_id,
            actor_name=request.analyst_name,
        )

    action = (
        "CORRECTION_SUBMITTED_FOR_REVIEW"
        if request.enqueue_review
        else "CORRECTION_SAVED_DRAFT"
    )
    _write_correction_audit(
        db,
        ticket,
        action=action,
        before=before,
        detail=(
            f"分析师{'提交纠错进入待审核队列' if request.enqueue_review else '保存纠错草稿'}："
            f"工单状态变为 {ticket.status}。"
        ),
        actor_id=request.analyst_id,
        actor_name=request.analyst_name,
    )
    db.commit()
    return ticket


def submit_correction(
    db: Session,
    ticket_id: str,
    request: TicketCorrectRequest,
) -> CorrectionTicket:
    """分析师处理自动转人工工单、编辑草稿或修改被驳回工单。"""
    ticket = _get_ticket(db, ticket_id)
    if ticket.status not in EDITABLE_STATUSES:
        raise WorkflowError(
            f"工单当前状态为 {ticket.status}，仅支持 OPEN_ESCALATION / "
            "DRAFT_SAVED / REJECTED 状态下编辑纠错内容",
            status_code=400,
        )

    effective_answer = _effective_answer(request.corrected_answer, ticket)
    if request.enqueue_review:
        _validate_review_enqueue(effective_answer)

    before = _ticket_snapshot(ticket)
    _apply_correction_fields(ticket, request)
    ticket.status = _target_status(request.enqueue_review)
    ticket.updated_at = utcnow()

    action = (
        "CORRECTION_SUBMITTED_FOR_REVIEW"
        if request.enqueue_review
        else "CORRECTION_SAVED_DRAFT"
    )
    _write_correction_audit(
        db,
        ticket,
        action=action,
        before=before,
        detail=(
            f"分析师{'修改并重新提交纠错进入待审核队列' if request.enqueue_review else '编辑并保存纠错草稿'}："
            f"工单状态变为 {ticket.status}。"
        ),
        actor_id=request.analyst_id,
        actor_name=request.analyst_name,
    )
    db.commit()
    return ticket


# --------------------------------------------------------------------------- #
# 第二人四眼审核
# --------------------------------------------------------------------------- #
def _ensure_verified_corrections_document(db: Session) -> Document:
    document = db.get(Document, VERIFIED_CORRECTIONS_DOC_ID)
    if document is None:
        document = Document(
            id=VERIFIED_CORRECTIONS_DOC_ID,
            filename=VERIFIED_CORRECTIONS_FILENAME,
            file_type="correction",
            company=None,
            report_period=None,
            doc_type="verified_qa",
            char_count=0,
            chunk_count=0,
            status="indexed",
        )
        db.add(document)
        db.flush()
    elif document.status == "deleted":
        document.status = "indexed"
    return document


def _build_correction_content(
    ticket: CorrectionTicket,
    reviewer_name: str,
) -> str:
    return (
        "【经双人复核权威纠错知识】\n"
        f"标准问题：{ticket.question}\n"
        f"权威核实答案：{ticket.corrected_answer}\n"
        f"依据与口径说明：{ticket.evidence_note or '经投研分析师纠错与风控复核确认'}\n"
        f"纠错人：{ticket.analyst_name or '未标注'} | 复核确认人：{reviewer_name}"
    )


def review_ticket(
    db: Session,
    ticket_id: str,
    request: TicketReviewRequest,
) -> CorrectionTicket:
    """第二人审核确认或驳回；必须执行四眼原则校验。"""
    ticket = _get_ticket(db, ticket_id)
    if ticket.status != "PENDING_REVIEW":
        raise WorkflowError(
            f"工单当前状态为 {ticket.status}，仅 PENDING_REVIEW 状态可执行审核",
            status_code=400,
        )

    action = (request.action or "").strip().upper()
    if action not in {"APPROVE", "REJECT"}:
        raise WorkflowError("审核动作仅支持 APPROVE 或 REJECT", status_code=400)

    # 四眼原则：先持久化审计留痕，再抛出 403
    if request.reviewer_id == ticket.analyst_id:
        log_audit(
            db,
            entity_type="TICKET",
            entity_id=ticket.id,
            action="REVIEW_BLOCKED_SAME_USER",
            detail=(
                "四眼原则拦截：纠错提交人 "
                f"{ticket.analyst_name or ticket.analyst_id} 试图审核自己提交的工单，"
                "操作已被拒绝。"
            ),
            actor_id=request.reviewer_id,
            actor_name=request.reviewer_name,
            actor_role="REVIEWER",
            before_state=_ticket_snapshot(ticket),
            after_state={"attempted_action": action, "blocked": True},
            commit=True,
        )
        raise MakerCheckerViolationError()

    if request.reviewer_id not in REVIEWER_ACTOR_IDS:
        raise WorkflowError(
            "当前角色无复核权限：审核只开放给王博或李总，且提交人不能审核自己的工单。",
            status_code=403,
            detail={
                "code": "REVIEW_FORBIDDEN",
                "message": "当前角色无复核权限：审核只开放给王博或李总。",
            },
        )

    now = utcnow()
    before = _ticket_snapshot(ticket)

    if action == "REJECT":
        ticket.status = "REJECTED"
        ticket.reviewer_id = request.reviewer_id
        ticket.reviewer_name = request.reviewer_name
        ticket.review_comment = request.review_comment
        ticket.reviewed_at = now
        ticket.updated_at = now
        log_audit(
            db,
            entity_type="TICKET",
            entity_id=ticket.id,
            action="REVIEW_REJECTED",
            detail=(
                f"第二审核人 {request.reviewer_name} 驳回纠错工单。"
                f"审核意见：{request.review_comment or '无'}"
            ),
            actor_id=request.reviewer_id,
            actor_name=request.reviewer_name,
            actor_role="REVIEWER",
            before_state=before,
            after_state=_ticket_snapshot(ticket),
            commit=False,
        )
        db.commit()
        return ticket

    # APPROVE：权威纠错正文 -> 切片 -> 实时向量化写入知识库
    if not ticket.corrected_answer or len(ticket.corrected_answer.strip()) < 5:
        raise WorkflowError(
            "工单缺少有效的权威修正答案，无法审核通过", status_code=400
        )

    document = _ensure_verified_corrections_document(db)
    content = _build_correction_content(ticket, request.reviewer_name)
    embedding_text = build_embedding_text(
        document.filename,
        ticket.company,
        ticket.report_period,
        VERIFIED_CORRECTION_SECTION,
        content,
    )
    vector = get_embedder().encode_passages([embedding_text])

    max_chunk_index = (
        db.query(func.max(Chunk.chunk_index))
        .filter(Chunk.document_id == document.id)
        .scalar()
    )
    next_chunk_index = (max_chunk_index + 1) if max_chunk_index is not None else 0

    chunk = Chunk(
        document_id=document.id,
        chunk_index=next_chunk_index,
        content=content,
        embedding_text=embedding_text,
        section_title=VERIFIED_CORRECTION_SECTION,
        page_num=None,
        company=ticket.company,
        report_period=ticket.report_period,
        source_type="verified_correction",
        is_active=True,
    )
    db.add(chunk)
    db.flush()

    document.chunk_count = (document.chunk_count or 0) + 1
    document.char_count = (document.char_count or 0) + len(content)

    ticket.status = "APPROVED_INDEXED"
    ticket.kb_chunk_id = chunk.id
    ticket.reviewer_id = request.reviewer_id
    ticket.reviewer_name = request.reviewer_name
    ticket.review_comment = request.review_comment
    ticket.reviewed_at = now
    ticket.updated_at = now

    log_audit(
        db,
        entity_type="TICKET",
        entity_id=ticket.id,
        action="REVIEW_APPROVED",
        detail=(
            f"第二审核人 {request.reviewer_name} 审核通过纠错工单："
            f"权威纠错切片 {chunk.id} 已写入知识库。"
        ),
        actor_id=request.reviewer_id,
        actor_name=request.reviewer_name,
        actor_role="REVIEWER",
        before_state=before,
        after_state=_ticket_snapshot(ticket),
        commit=False,
    )
    log_audit(
        db,
        entity_type="KNOWLEDGE_BASE",
        entity_id=chunk.id,
        action="KB_UPDATED_FROM_CORRECTION",
        detail=(
            f"人工纠错知识库实时更新：工单 {ticket.id} 审核通过，"
            f"新增权威纠错切片（主体={ticket.company or '未标注'}，"
            f"报告期={ticket.report_period or '未标注'}）。"
        ),
        actor_id=request.reviewer_id,
        actor_name=request.reviewer_name,
        actor_role="REVIEWER",
        after_state={
            "ticket_id": ticket.id,
            "chunk_id": chunk.id,
            "document_id": document.id,
            "chunk_count": document.chunk_count,
        },
        commit=False,
    )
    db.commit()

    index = get_hybrid_index()
    try:
        index.add_chunks([chunk], vector)
    except Exception:  # noqa: BLE001 - 增量失败时全量重建兜底
        index.rebuild_from_db(db)
    return ticket


# --------------------------------------------------------------------------- #
# 查询接口
# --------------------------------------------------------------------------- #
def list_tickets(db: Session, status: str = "ALL") -> TicketListResponse:
    status = (status or "ALL").upper()
    if status != "ALL" and status not in TICKET_STATUSES:
        raise WorkflowError(
            f"不支持的工单状态过滤值：{status}", status_code=400
        )

    total_all = db.query(func.count(CorrectionTicket.id)).scalar() or 0
    counts = {"ALL": int(total_all)}
    for status_name in TICKET_STATUSES:
        counts[status_name] = int(
            db.query(func.count(CorrectionTicket.id))
            .filter(CorrectionTicket.status == status_name)
            .scalar()
            or 0
        )

    query = db.query(CorrectionTicket)
    if status != "ALL":
        query = query.filter(CorrectionTicket.status == status)
    tickets = query.order_by(CorrectionTicket.updated_at.desc()).all()
    return TicketListResponse(
        total=len(tickets),
        counts=counts,
        tickets=[TicketOut.model_validate(ticket) for ticket in tickets],
    )


def get_ticket_detail(db: Session, ticket_id: str) -> TicketDetailResponse:
    ticket = _get_ticket(db, ticket_id)
    qa_log: QaLog | None = db.get(QaLog, ticket.qa_log_id)
    audit_rows = (
        db.query(AuditLog)
        .filter(
            or_(
                (AuditLog.entity_type == "TICKET")
                & (AuditLog.entity_id == ticket.id),
                (AuditLog.entity_type == "QA")
                & (AuditLog.entity_id == ticket.qa_log_id),
            )
        )
        .order_by(AuditLog.created_at.asc())
        .all()
    )
    qa_history: QaHistoryItemOut | None = (
        qa_log_to_history(db, qa_log) if qa_log is not None else None
    )
    if qa_history is not None:
        # 详情页以当前工单为准展示关联状态
        qa_history.ticket_id = ticket.id
        qa_history.ticket_status = ticket.status
    return TicketDetailResponse(
        ticket=TicketOut.model_validate(ticket),
        qa_log=qa_history,
        audit_logs=[AuditLogOut.model_validate(row) for row in audit_rows],
    )


def list_audit_logs(
    db: Session,
    limit: int = 100,
    entity_type: str = "ALL",
) -> list[AuditLogOut]:
    entity_type = (entity_type or "ALL").upper()
    if entity_type != "ALL" and entity_type not in AUDIT_ENTITY_TYPES:
        raise WorkflowError(
            f"不支持的审计实体类型：{entity_type}", status_code=400
        )
    limit = max(1, min(500, int(limit or 100)))
    query = db.query(AuditLog)
    if entity_type != "ALL":
        query = query.filter(AuditLog.entity_type == entity_type)
    rows = query.order_by(AuditLog.created_at.desc()).limit(limit).all()
    return [AuditLogOut.model_validate(row) for row in rows]


__all__ = [
    "VERIFIED_CORRECTIONS_DOC_ID",
    "VERIFIED_CORRECTIONS_FILENAME",
    "VERIFIED_CORRECTION_SECTION",
    "TICKET_STATUSES",
    "WorkflowError",
    "MakerCheckerViolationError",
    "create_or_update_ticket_from_qa",
    "submit_correction",
    "review_ticket",
    "list_tickets",
    "get_ticket_detail",
    "list_audit_logs",
]
