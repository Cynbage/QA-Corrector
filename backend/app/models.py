"""5 张核心 ORM 数据表模型（严格对齐 Spec 01 第 2 节，字段名/类型/默认值一致）。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    """统一使用不带时区信息的 UTC 时间（SQLite 友好，序列化为 ISO 字符串）。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Document(Base):
    """知识库文档表。"""

    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(20), nullable=False)  # txt | md | pdf | correction
    company: Mapped[str | None] = mapped_column(String(100), nullable=True)
    report_period: Mapped[str | None] = mapped_column(String(50), nullable=True)
    doc_type: Mapped[str] = mapped_column(String(50), nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="indexed")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    chunks: Mapped[list["Chunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )


class Chunk(Base):
    """向量切片表。"""

    __tablename__ = "chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id"), nullable=False, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_text: Mapped[str] = mapped_column(Text, nullable=False)
    section_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    page_num: Mapped[int | None] = mapped_column(Integer, nullable=True)
    company: Mapped[str | None] = mapped_column(String(100), nullable=True)
    report_period: Mapped[str | None] = mapped_column(String(50), nullable=True)
    source_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="document_chunk"
    )  # document_chunk | verified_correction
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    document: Mapped[Document] = relationship(back_populates="chunks")


class QaLog(Base):
    """问答日志表。"""

    __tablename__ = "qa_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    asker_id: Mapped[str] = mapped_column(String(50), nullable=False)
    asker_name: Mapped[str] = mapped_column(String(100), nullable=False)
    parsed_query_json: Mapped[str] = mapped_column(Text, nullable=False)
    decision: Mapped[str] = mapped_column(String(30), nullable=False)  # ANSWER | REJECT_TO_HUMAN
    reject_reason_type: Mapped[str] = mapped_column(
        String(40), nullable=False, default="NONE"
    )  # NONE | NO_EVIDENCE | LOW_CONFIDENCE | PERIOD_MISMATCH | NUMBER_DOUBTFUL
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    citations_json: Mapped[str] = mapped_column(Text, nullable=False)
    guardrail_detail_json: Mapped[str] = mapped_column(Text, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class CorrectionTicket(Base):
    """人工纠错与审核工单表。"""

    __tablename__ = "correction_tickets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    qa_log_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("qa_logs.id"), nullable=False, index=True
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    original_answer: Mapped[str] = mapped_column(Text, nullable=False)
    original_decision: Mapped[str] = mapped_column(String(30), nullable=False)
    trigger_source: Mapped[str] = mapped_column(
        String(30), nullable=False
    )  # AUTO_ESCALATED | MANUAL_FLAGGED
    trigger_reason: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, index=True
    )  # OPEN_ESCALATION | DRAFT_SAVED | PENDING_REVIEW | APPROVED_INDEXED | REJECTED
    error_category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    company: Mapped[str | None] = mapped_column(String(100), nullable=True)
    report_period: Mapped[str | None] = mapped_column(String(50), nullable=True)
    corrected_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    enqueue_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    analyst_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    analyst_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    corrected_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reviewer_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    reviewer_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    review_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    kb_chunk_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class AuditLog(Base):
    """全程审计留痕表（只增不改）。"""

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    entity_type: Mapped[str] = mapped_column(
        String(30), nullable=False, index=True
    )  # DOCUMENT | QA | TICKET | KNOWLEDGE_BASE
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(50), nullable=False)
    actor_name: Mapped[str] = mapped_column(String(100), nullable=False)
    actor_role: Mapped[str] = mapped_column(
        String(30), nullable=False
    )  # SYSTEM | EMPLOYEE | ANALYST | REVIEWER
    before_state_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    after_state_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


__all__ = [
    "Document",
    "Chunk",
    "QaLog",
    "CorrectionTicket",
    "AuditLog",
    "utcnow",
]
