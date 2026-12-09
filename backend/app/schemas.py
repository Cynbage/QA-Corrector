"""Pydantic v2 请求/响应契约模型（严格对齐 Spec 01 第 4 节返回结构）。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ORMModel(BaseModel):
    """允许直接从 SQLAlchemy ORM 对象构造的基础模型。"""

    model_config = ConfigDict(from_attributes=True)


# --------------------------------------------------------------------------- #
# 文档与切片
# --------------------------------------------------------------------------- #
class DocumentOut(ORMModel):
    """文档对象（对应 `documents` 表）。"""

    id: str
    filename: str
    file_type: str
    company: str | None = None
    report_period: str | None = None
    doc_type: str
    char_count: int = 0
    chunk_count: int = 0
    status: str = "indexed"
    created_at: datetime


class ChunkOut(ORMModel):
    """切片对象（切片预览接口返回，含向量化上下文文本便于核对）。"""

    id: str
    document_id: str
    chunk_index: int
    content: str
    embedding_text: str
    section_title: str | None = None
    page_num: int | None = None
    company: str | None = None
    report_period: str | None = None
    source_type: str = "document_chunk"
    is_active: bool = True
    created_at: datetime


class SeedRequest(BaseModel):
    """预置语料初始化请求体（可选）。"""

    reset_all: bool = Field(
        default=False,
        description="为 true 时清空全部文档、工单与历史并重新初始化演示环境",
    )


class SeedResponse(BaseModel):
    """预置语料初始化响应体。"""

    seeded_count: int
    total_chunks: int
    documents: list[DocumentOut]


class DeleteDocumentResponse(BaseModel):
    """软删除文档响应体。"""

    doc_id: str
    filename: str
    deleted_chunk_count: int
    status: str = "deleted"


# --------------------------------------------------------------------------- #
# 健康检查
# --------------------------------------------------------------------------- #
class HealthStats(BaseModel):
    document_count: int
    active_chunk_count: int
    verified_correction_count: int
    pending_review_count: int
    open_escalation_count: int


class HealthResponse(BaseModel):
    status: str = "ok"
    embedding_model: str
    llm_model: str
    llm_configured: bool
    stats: HealthStats


# --------------------------------------------------------------------------- #
# 后续模块复用的通用基础模型
# --------------------------------------------------------------------------- #
class ActorBase(BaseModel):
    """演示角色身份（Spec 01 第 1 节）。"""

    actor_id: str = "analyst_zhang"
    actor_name: str = "张工（高级行业分析师）"
    actor_role: str = "ANALYST"


class AuditLogOut(ORMModel):
    """审计留痕条目。"""

    id: str
    entity_type: str
    entity_id: str
    action: str
    actor_id: str
    actor_name: str
    actor_role: str
    before_state_json: str | None = None
    after_state_json: str | None = None
    detail: str
    created_at: datetime


# --------------------------------------------------------------------------- #
# 智能问答（Spec 01 4.3 / Spec 02 第 3 节）
# --------------------------------------------------------------------------- #
ErrorCategory = Literal[
    "MISSING_KNOWLEDGE",
    "PERIOD_CONFUSION",
    "WRONG_NUMBER",
    "HALLUCINATION",
    "CITATION_ERROR",
    "OTHER",
]
RejectReasonType = Literal[
    "NONE",
    "NO_EVIDENCE",
    "LOW_CONFIDENCE",
    "PERIOD_MISMATCH",
    "NUMBER_DOUBTFUL",
]
TicketStatus = Literal[
    "OPEN_ESCALATION",
    "DRAFT_SAVED",
    "PENDING_REVIEW",
    "APPROVED_INDEXED",
    "REJECTED",
]


class CitationOut(BaseModel):
    """回答引用的原文片段卡片。"""

    chunk_id: str
    document_id: str
    filename: str
    section_title: str | None = None
    page_num: int | None = None
    company: str | None = None
    report_period: str | None = None
    quote: str
    score: float
    source_type: str = "document_chunk"


class GuardrailOut(BaseModel):
    """三层护栏诊断结果。"""

    parsed_company: str | None = None
    parsed_period: str | None = None
    claim_numbers_in_query: list[str] = Field(default_factory=list)
    top_retrieval_score: float = 0.0
    period_check_passed: bool = True
    numeric_grounding_passed: bool = True
    has_verified_correction_hit: bool = False
    reason: str = ""


class AskRequest(BaseModel):
    """问答请求体。"""

    question: str = Field(min_length=1, description="用户原始提问")
    asker_id: str = "emp_chen"
    asker_name: str = "陈琳（投研部员工）"
    create_ticket_on_reject: bool = Field(
        default=True,
        description="拒答转人工时是否自动创建 OPEN_ESCALATION 工单",
    )

    @field_validator("question")
    @classmethod
    def _strip_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("提问不能为空")
        return value


class AskResponse(BaseModel):
    """问答响应体（严格对齐 Spec 01 4.3）。"""

    qa_id: str
    question: str
    decision: str
    reject_reason_type: str
    answer: str
    confidence: float
    citations: list[CitationOut] = Field(default_factory=list)
    guardrail: GuardrailOut
    auto_ticket_id: str | None = None
    latency_ms: int
    created_at: datetime


class QaHistoryItemOut(BaseModel):
    """问答历史条目（附带关联纠错工单状态）。"""

    qa_id: str
    question: str
    asker_id: str
    asker_name: str
    decision: str
    reject_reason_type: str
    answer: str
    confidence: float
    citations: list[CitationOut] = Field(default_factory=list)
    guardrail: GuardrailOut
    latency_ms: int
    created_at: datetime
    ticket_id: str | None = None
    ticket_status: str | None = None


# --------------------------------------------------------------------------- #
# 人工纠错与四眼审核（Spec 01 第 3 节 / 4.4）
# --------------------------------------------------------------------------- #
class TicketFromQaRequest(BaseModel):
    """分析师在问答界面主动标记错题并提交纠错。"""

    qa_log_id: str
    error_category: ErrorCategory | None = None
    corrected_answer: str | None = None
    evidence_note: str | None = None
    company: str | None = None
    report_period: str | None = None
    enqueue_review: bool = False
    analyst_id: str = "analyst_zhang"
    analyst_name: str = "张工（高级行业分析师）"


class TicketCorrectRequest(BaseModel):
    """分析师处理自动转人工工单、编辑草稿或修改被驳回工单。"""

    error_category: ErrorCategory | None = None
    corrected_answer: str | None = None
    evidence_note: str | None = None
    company: str | None = None
    report_period: str | None = None
    enqueue_review: bool = False
    analyst_id: str = "analyst_zhang"
    analyst_name: str = "张工（高级行业分析师）"


class TicketReviewRequest(BaseModel):
    """第二人审核确认或驳回。"""

    action: str = Field(description="APPROVE 或 REJECT")
    review_comment: str | None = None
    reviewer_id: str = "reviewer_li"
    reviewer_name: str = "李总（投研风控主管）"


class TicketOut(ORMModel):
    """纠错工单完整对象。"""

    id: str
    qa_log_id: str
    question: str
    original_answer: str
    original_decision: str
    trigger_source: str
    trigger_reason: str
    status: str
    error_category: str | None = None
    company: str | None = None
    report_period: str | None = None
    corrected_answer: str | None = None
    evidence_note: str | None = None
    enqueue_review: bool = False
    analyst_id: str | None = None
    analyst_name: str | None = None
    corrected_at: datetime | None = None
    reviewer_id: str | None = None
    reviewer_name: str | None = None
    review_comment: str | None = None
    reviewed_at: datetime | None = None
    kb_chunk_id: str | None = None
    created_at: datetime
    updated_at: datetime


class TicketListResponse(BaseModel):
    """工单列表与各状态计数。"""

    total: int
    counts: dict[str, int]
    tickets: list[TicketOut] = Field(default_factory=list)


class TicketDetailResponse(BaseModel):
    """工单详情、关联问答记录与审计时间轴。"""

    ticket: TicketOut
    qa_log: QaHistoryItemOut | None = None
    audit_logs: list[AuditLogOut] = Field(default_factory=list)


__all__ = [
    "ORMModel",
    "DocumentOut",
    "ChunkOut",
    "SeedRequest",
    "SeedResponse",
    "DeleteDocumentResponse",
    "HealthStats",
    "HealthResponse",
    "ActorBase",
    "AuditLogOut",
    "ErrorCategory",
    "RejectReasonType",
    "TicketStatus",
    "CitationOut",
    "GuardrailOut",
    "AskRequest",
    "AskResponse",
    "QaHistoryItemOut",
    "TicketFromQaRequest",
    "TicketCorrectRequest",
    "TicketReviewRequest",
    "TicketOut",
    "TicketListResponse",
    "TicketDetailResponse",
]
