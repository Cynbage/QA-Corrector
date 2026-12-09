"""文档管理接口（严格对齐 Spec 01 4.2）。"""

from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..models import Chunk, Document
from ..schemas import (
    ChunkOut,
    DeleteDocumentResponse,
    DocumentOut,
    SeedRequest,
    SeedResponse,
)
from ..services.audit_service import log_audit
from ..services.embedder import get_embedder
from ..services.hybrid_index import get_hybrid_index
from ..services.parser import detect_file_type, parse_and_chunk
from ..services.seed_service import seed_corpus

router = APIRouter(prefix="/api/documents", tags=["documents"])

_UNSAFE_FILENAME_RE = re.compile(r'[\\/:*?"<>|]+')


def _safe_stored_filename(filename: str) -> str:
    """过滤 Windows 非法文件名字符，避免路径穿越与写入失败。"""
    base = filename.replace("\\", "/").split("/")[-1]
    return _UNSAFE_FILENAME_RE.sub("_", base) or "uploaded_file"


# --------------------------------------------------------------------------- #
# 1. 幂等导入预置语料
# --------------------------------------------------------------------------- #
@router.post("/seed", response_model=SeedResponse)
def seed_documents(
    payload: SeedRequest | None = Body(default=None),
    db: Session = Depends(get_db),
) -> SeedResponse:
    reset_all = bool(payload.reset_all) if payload is not None else False
    result = seed_corpus(db, get_hybrid_index(), reset_all=reset_all)
    return SeedResponse(
        seeded_count=result["seeded_count"],
        total_chunks=result["total_chunks"],
        documents=[DocumentOut.model_validate(document) for document in result["documents"]],
    )


# --------------------------------------------------------------------------- #
# 2. 上传文档并建索引
# --------------------------------------------------------------------------- #
@router.post("/upload", response_model=DocumentOut)
async def upload_document(
    file: UploadFile = File(...),
    company: str | None = Form(default=None),
    report_period: str | None = Form(default=None),
    doc_type: str = Form(default="financial_report"),
    actor_id: str = Form(default="analyst_zhang"),
    actor_name: str = Form(default="张工（高级行业分析师）"),
    db: Session = Depends(get_db),
) -> DocumentOut:
    original_filename = (file.filename or "").strip()
    if not original_filename:
        raise HTTPException(status_code=400, detail="上传文件缺少文件名")
    try:
        file_type = detect_file_type(original_filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="上传文件内容为空")
    if len(raw_bytes) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"文件过大，最大支持 {settings.max_upload_bytes // (1024 * 1024)}MB",
        )

    stored_name = f"{uuid.uuid4().hex}_{_safe_stored_filename(original_filename)}"
    stored_path = settings.uploads_dir / stored_name
    stored_path.write_bytes(raw_bytes)

    try:
        parsed, drafts = parse_and_chunk(
            stored_path,
            filename=original_filename,
            file_type=file_type,
            company=company or None,
            report_period=report_period or None,
            doc_type=doc_type or None,
        )
    except Exception as exc:  # noqa: BLE001 - 统一转换为 400 客户端错误
        stored_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"文档解析失败：{exc}") from exc

    if not drafts:
        stored_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="文档未解析出有效切片")

    document = Document(
        filename=original_filename,
        file_type=file_type,
        company=parsed.company,
        report_period=parsed.report_period,
        doc_type=parsed.doc_type,
        char_count=parsed.char_count,
        chunk_count=len(drafts),
        status="indexed",
    )
    db.add(document)
    db.flush()

    chunk_rows = [
        Chunk(
            document_id=document.id,
            chunk_index=index,
            content=draft.content,
            embedding_text=draft.embedding_text,
            section_title=draft.section_title,
            page_num=draft.page_num,
            company=parsed.company,
            report_period=parsed.report_period,
            source_type="document_chunk",
            is_active=True,
        )
        for index, draft in enumerate(drafts)
    ]
    db.add_all(chunk_rows)
    db.commit()

    try:
        vectors = get_embedder().encode_passages(
            [row.embedding_text for row in chunk_rows]
        )
        get_hybrid_index().add_chunks(chunk_rows, vectors)
    except Exception as exc:  # noqa: BLE001 - 向量化失败需回滚元数据
        db.query(Chunk).filter(Chunk.document_id == document.id).delete(
            synchronize_session=False
        )
        db.query(Document).filter(Document.id == document.id).delete(
            synchronize_session=False
        )
        db.commit()
        stored_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"文档向量化失败：{exc}") from exc

    log_audit(
        db,
        entity_type="DOCUMENT",
        entity_id=document.id,
        action="DOC_UPLOADED",
        detail=(
            f"上传文档《{document.filename}》并完成切片索引："
            f"{document.chunk_count} 个切片，主体={document.company or '未识别'}，"
            f"报告期={document.report_period or '未标注'}。"
        ),
        actor_id=actor_id,
        actor_name=actor_name,
        actor_role="ANALYST",
        after_state={
            "filename": document.filename,
            "file_type": document.file_type,
            "doc_type": document.doc_type,
            "chunk_count": document.chunk_count,
            "company": document.company,
            "report_period": document.report_period,
            "status": document.status,
        },
    )
    db.refresh(document)
    return DocumentOut.model_validate(document)


# --------------------------------------------------------------------------- #
# 3. 文档列表
# --------------------------------------------------------------------------- #
@router.get("", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db)) -> list[DocumentOut]:
    documents = (
        db.query(Document)
        .filter(Document.status != "deleted")
        .order_by(Document.created_at.desc(), Document.id.asc())
        .all()
    )
    return [DocumentOut.model_validate(document) for document in documents]


# --------------------------------------------------------------------------- #
# 4. 切片预览
# --------------------------------------------------------------------------- #
@router.get("/{doc_id}/chunks", response_model=list[ChunkOut])
def list_document_chunks(doc_id: str, db: Session = Depends(get_db)) -> list[ChunkOut]:
    document = db.get(Document, doc_id)
    if document is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    chunks = (
        db.query(Chunk)
        .filter(Chunk.document_id == doc_id, Chunk.is_active.is_(True))
        .order_by(Chunk.chunk_index.asc())
        .all()
    )
    return [ChunkOut.model_validate(chunk) for chunk in chunks]


# --------------------------------------------------------------------------- #
# 5. 软删除文档并同步刷新索引
# --------------------------------------------------------------------------- #
@router.delete("/{doc_id}", response_model=DeleteDocumentResponse)
def delete_document(
    doc_id: str,
    actor_id: str = Query(default="analyst_zhang"),
    actor_name: str = Query(default="张工（高级行业分析师）"),
    db: Session = Depends(get_db),
) -> DeleteDocumentResponse:
    document = db.get(Document, doc_id)
    if document is None:
        raise HTTPException(status_code=404, detail="文档不存在")

    active_chunks = (
        db.query(Chunk)
        .filter(Chunk.document_id == doc_id, Chunk.is_active.is_(True))
        .all()
    )
    for chunk in active_chunks:
        chunk.is_active = False
    before_chunk_count = document.chunk_count
    document.chunk_count = 0
    document.status = "deleted"
    db.commit()

    removed_from_index = get_hybrid_index().remove_document_chunks(db, doc_id)

    log_audit(
        db,
        entity_type="DOCUMENT",
        entity_id=document.id,
        action="DOC_DELETED",
        detail=(
            f"软删除文档《{document.filename}》：{len(active_chunks)} 个切片已置为失效，"
            f"混合索引同步移除 {removed_from_index} 条向量。"
        ),
        actor_id=actor_id,
        actor_name=actor_name,
        actor_role="ANALYST",
        before_state={
            "chunk_count": before_chunk_count,
            "is_active": True,
            "status": "indexed",
        },
        after_state={"chunk_count": 0, "is_active": False, "status": "deleted"},
    )
    return DeleteDocumentResponse(
        doc_id=document.id,
        filename=document.filename,
        deleted_chunk_count=len(active_chunks),
    )


__all__ = ["router"]
