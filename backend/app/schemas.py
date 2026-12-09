"""Pydantic v2 请求/响应契约模型（严格对齐 Spec 01 第 4 节返回结构）。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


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
]
