"""FastAPI 应用入口：CORS、生命周期初始化与健康检查。"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func
from sqlalchemy.orm import Session

from .config import settings
from .database import Base, SessionLocal, engine, get_db
from .models import Chunk, CorrectionTicket, Document
from .routers import documents, evaluation, qa, tickets
from .schemas import HealthResponse, HealthStats
from .services.hybrid_index import get_hybrid_index
from .services.seed_service import seed_corpus

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """启动时建表、自动初始化预置语料或校验同步混合索引。"""
    Base.metadata.create_all(bind=engine)
    index = get_hybrid_index()
    db = SessionLocal()
    try:
        document_count = (
            db.query(func.count(Document.id))
            .filter(Document.status != "deleted")
            .scalar()
            or 0
        )
        if document_count == 0:
            logger.info("数据库暂无有效文档，开始初始化预置投研语料库并构建混合索引……")
            seed_corpus(db, index)
        else:
            synced = index.sync_with_db(db)
            logger.info("混合索引已与数据库同步，活跃切片 %s 条。", synced)
    finally:
        db.close()
    yield


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(documents.router)
app.include_router(qa.router)
app.include_router(tickets.router)
app.include_router(tickets.audit_router)
app.include_router(evaluation.router)


@app.get("/api/health", response_model=HealthResponse, tags=["system"])
def health_check(db: Session = Depends(get_db)) -> HealthResponse:
    """健康检查与系统统计（严格对齐 Spec 01 4.1 响应格式）。"""
    document_count = (
        db.query(func.count(Document.id))
        .filter(Document.status != "deleted")
        .scalar()
        or 0
    )
    active_chunk_count = (
        db.query(func.count(Chunk.id))
        .filter(Chunk.is_active.is_(True))
        .scalar()
        or 0
    )
    verified_correction_count = (
        db.query(func.count(Chunk.id))
        .filter(
            Chunk.is_active.is_(True),
            Chunk.source_type == "verified_correction",
        )
        .scalar()
        or 0
    )
    pending_review_count = (
        db.query(func.count(CorrectionTicket.id))
        .filter(CorrectionTicket.status == "PENDING_REVIEW")
        .scalar()
        or 0
    )
    open_escalation_count = (
        db.query(func.count(CorrectionTicket.id))
        .filter(CorrectionTicket.status == "OPEN_ESCALATION")
        .scalar()
        or 0
    )
    return HealthResponse(
        status="ok",
        embedding_model=settings.embedding_model_name,
        llm_model=settings.deepseek_model,
        llm_configured=settings.llm_configured,
        stats=HealthStats(
            document_count=document_count,
            active_chunk_count=active_chunk_count,
            verified_correction_count=verified_correction_count,
            pending_review_count=pending_review_count,
            open_escalation_count=open_escalation_count,
        ),
    )


__all__ = ["app", "lifespan"]
