"""模块 1 验收测试：多格式解析切片、本地混合检索、种子语料与文档管理接口。

覆盖范围：
1. 4 份种子语料（.md / .txt / 3 页 .pdf）解析、切片、建库与 PDF 真实页码；
2. 金融语义切片长度（350~480）与重叠（60~80）；
3. 金融增强分词、BM25 与混合检索 Top-1 精准度（3 个必测查询）；
4. ``verified_correction`` 权威纠错切片增量索引与 +0.15 加成；
5. FastAPI ``/api/health`` 与文档上传 / 列表 / 切片 / 软删除全链路及审计留痕。
"""

from __future__ import annotations

import json
from collections import defaultdict

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import SEED_DOCS_DIR, settings
from app.database import SessionLocal
from app.main import app
from app.models import AuditLog, Chunk, CorrectionTicket, Document, QaLog
from app.services.embedder import get_embedder
from app.services.hybrid_index import (
    BM25_WEIGHT,
    DENSE_WEIGHT,
    VERIFIED_BOOST,
    VERIFIED_DENSE_THRESHOLD,
    get_hybrid_index,
    tokenize_financial_zh,
)
from app.services.parser import (
    MAX_CHUNK_CHARS,
    MIN_CHUNK_CHARS,
    ParsedDocument,
    ParsedSection,
    build_chunks,
    build_embedding_text,
    parse_and_chunk,
    split_long_text,
)
from app.services.seed_service import (
    RESEARCH_PDF_FILENAME,
    SEED_DOCUMENTS,
    ensure_seed_documents,
    pdf_matches_spec,
)

SEED_FILENAMES = {spec.filename for spec in SEED_DOCUMENTS}
SEED_SPECS = {spec.filename: spec for spec in SEED_DOCUMENTS}


# --------------------------------------------------------------------------- #
# fixtures / helpers
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="session")
def client() -> TestClient:
    """启动 FastAPI 应用（lifespan 内自动建表并初始化预置语料与索引）。"""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def _active_chunks(db) -> list[Chunk]:
    return db.query(Chunk).filter(Chunk.is_active.is_(True)).all()


def _upload(
    client: TestClient,
    filename: str,
    content: bytes,
    content_type: str,
    **form: str,
):
    data = {
        "company": "",
        "report_period": "",
        "doc_type": "financial_report",
    }
    data.update(form)
    return client.post(
        "/api/documents/upload",
        files={"file": (filename, content, content_type)},
        data=data,
    )


# --------------------------------------------------------------------------- #
# 1. 种子语料解析、切片与建库
# --------------------------------------------------------------------------- #
def test_seed_corpus_parses_four_formats_and_pdf_pages(client, db):
    # 1.1 直接调用解析器：四份文档元数据与切片完全符合 Spec 04
    expected_total_chunks = 0
    for spec, path in ensure_seed_documents():
        parsed, drafts = parse_and_chunk(
            path,
            filename=spec.filename,
            file_type=spec.file_type,
            company=spec.company,
            report_period=spec.report_period,
            doc_type=spec.doc_type,
        )
        assert parsed.company == spec.company
        assert parsed.report_period == spec.report_period
        assert parsed.doc_type == spec.doc_type
        assert parsed.file_type == spec.file_type
        assert parsed.char_count > 100
        assert drafts, f"{spec.filename} 未解析出切片"
        expected_total_chunks += len(drafts)
        for draft in drafts:
            assert draft.content.strip()
            assert len(draft.content) <= MAX_CHUNK_CHARS
            assert draft.embedding_text == build_embedding_text(
                spec.filename,
                parsed.company,
                parsed.report_period,
                draft.section_title,
                draft.content,
            )
            assert draft.embedding_text.startswith(
                f"【文档：{spec.filename} | 主体：{spec.company} | "
                f"报告期：{spec.report_period} | 章节："
            )

    # 1.2 PDF 必须是真实可解析的 3 页中文 PDF，且 1/2/3 页锚点数字精确可提取
    pdf_path = SEED_DOCS_DIR / RESEARCH_PDF_FILENAME
    assert pdf_path.exists()
    assert pdf_path.read_bytes()[:5] == b"%PDF-"
    assert pdf_matches_spec(pdf_path)

    import pymupdf

    with pymupdf.open(str(pdf_path)) as pdf_document:
        assert pdf_document.page_count == 3
        page_texts = [page.get_text("text") for page in pdf_document]
    assert "超配" in page_texts[0]
    assert "8.50%" in page_texts[0] and "12.00%" in page_texts[0]
    assert "315.00亿元" in page_texts[1]
    assert "34.20亿元" in page_texts[1]
    assert "20-22倍" in page_texts[1]
    assert "26.50%" in page_texts[1]
    assert "原材料" in page_texts[2]
    assert "复苏" in page_texts[2]
    assert "净利率" in page_texts[2]

    _, pdf_drafts = parse_and_chunk(
        pdf_path,
        filename=RESEARCH_PDF_FILENAME,
        company="宏远消费行业",
        report_period="2024年度策略",
        doc_type="research_report",
    )
    assert {draft.page_num for draft in pdf_drafts} == {1, 2, 3}
    text_by_page: dict[int, str] = defaultdict(str)
    for draft in pdf_drafts:
        text_by_page[draft.page_num] += draft.content
    assert "8.50%" in text_by_page[1] and "12.00%" in text_by_page[1]
    assert "315.00亿元" in text_by_page[2]
    assert "20-22倍" in text_by_page[2]
    assert "净利率" in text_by_page[3]

    # 1.3 数据库中四份文档与切片齐备、元数据一致
    db.expire_all()
    documents = db.query(Document).order_by(Document.created_at.asc()).all()
    assert {document.filename for document in documents} == SEED_FILENAMES
    assert len(documents) == 4

    database_chunk_total = 0
    for document in documents:
        spec = SEED_SPECS[document.filename]
        assert document.file_type == spec.file_type
        assert document.doc_type == spec.doc_type
        assert document.company == spec.company
        assert document.report_period == spec.report_period
        assert document.status == "indexed"
        assert document.char_count > 100
        chunks = (
            db.query(Chunk)
            .filter(Chunk.document_id == document.id, Chunk.is_active.is_(True))
            .order_by(Chunk.chunk_index.asc())
            .all()
        )
        assert len(chunks) == document.chunk_count > 0
        assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
        for chunk in chunks:
            assert chunk.embedding_text.endswith(chunk.content)
            assert chunk.company == spec.company
            assert chunk.report_period == spec.report_period
            assert chunk.source_type == "document_chunk"
        database_chunk_total += len(chunks)

    assert database_chunk_total == expected_total_chunks

    # 1.4 索引文件与数据库活跃切片一致，稠密向量已 L2 归一化
    index = get_hybrid_index()
    active_chunks = _active_chunks(db)
    assert index.size == len(active_chunks) == database_chunk_total
    embeddings = np.load(settings.index_dir / "embeddings.npy")
    assert embeddings.dtype == np.float32
    assert embeddings.shape == (database_chunk_total, 512)
    assert np.allclose(np.linalg.norm(embeddings, axis=1), 1.0, atol=1e-4)
    chunk_ids = json.loads(
        (settings.index_dir / "chunk_ids.json").read_text(encoding="utf-8")
    )
    assert len(chunk_ids) == database_chunk_total
    assert set(chunk_ids) == {chunk.id for chunk in active_chunks}

    # 1.5 预置语料初始化审计日志
    audit = (
        db.query(AuditLog)
        .filter(AuditLog.action == "CORPUS_SEEDED")
        .order_by(AuditLog.created_at.desc())
        .first()
    )
    assert audit is not None
    assert audit.entity_type == "KNOWLEDGE_BASE"
    assert audit.entity_id == "seed_corpus"
    assert audit.actor_id == "system"


# --------------------------------------------------------------------------- #
# 2. 金融语义切片规则
# --------------------------------------------------------------------------- #
def test_financial_semantic_chunking_rules():
    paragraphs = [
        f"第{index}项：星海科技2024年前三季度实现营业收入42.60亿元，"
        "同比增长18.50%，归母净利润6.15亿元，研发费用4.82亿元。"
        for index in range(1, 19)
    ]
    long_text = "".join(paragraphs)
    assert len(long_text) > 1000

    pieces = split_long_text(long_text)
    assert len(pieces) >= 3
    for piece in pieces[:-1]:
        assert MIN_CHUNK_CHARS <= len(piece) <= MAX_CHUNK_CHARS
    assert len(pieces[-1]) <= MAX_CHUNK_CHARS

    # 相邻切片重叠必须落在 60~80 字
    for previous, current in zip(pieces, pieces[1:]):
        overlaps = [k for k in range(60, 81) if current.startswith(previous[-k:])]
        assert overlaps, "相邻切片缺少 60~80 字重叠"

    # 单章节 <= 480 字必须完整保留、不被腰斩
    short_text = "2023年全年营业收入为51.20亿元，同比增长16.40%。"
    parsed = ParsedDocument(
        filename="测试文档.md",
        file_type="md",
        raw_text=short_text,
        company="星海科技",
        report_period="2023FY",
        doc_type="financial_report",
        sections=[ParsedSection("一、主要财务数据", 1, short_text)],
    )
    drafts = build_chunks(parsed)
    assert len(drafts) == 1
    assert drafts[0].content == short_text
    assert drafts[0].section_title == "一、主要财务数据"
    assert drafts[0].page_num == 1
    assert drafts[0].embedding_text.startswith(
        "【文档：测试文档.md | 主体：星海科技 | 报告期：2023FY | 章节：一、主要财务数据】\n"
    )

    # 超长章节切分后仍保留章节标题与真实页码
    long_parsed = ParsedDocument(
        filename="测试长文档.pdf",
        file_type="pdf",
        raw_text=long_text,
        company="星海科技",
        report_period="2024Q3",
        doc_type="financial_report",
        sections=[ParsedSection("二、长章节", 3, long_text)],
    )
    long_drafts = build_chunks(long_parsed)
    assert len(long_drafts) == len(pieces)
    assert all(draft.page_num == 3 for draft in long_drafts)
    assert all(draft.section_title == "二、长章节" for draft in long_drafts)


def test_financial_tokenizer_keeps_numbers_and_bigrams():
    tokens = tokenize_financial_zh(
        "星海科技2024年前三季度营业收入42.60亿元，同比增长18.50%"
    )
    assert "2024" in tokens
    assert "42.60" in tokens
    assert "18.50%" in tokens
    assert "营业" in tokens and "业收" in tokens and "收入" in tokens
    assert "q3" in tokenize_financial_zh("2024Q3")
    assert "h1" in tokenize_financial_zh("2024H1")

    bigrams = tokenize_financial_zh("归母净利润")
    for expected_token in ("归", "母", "净", "利润", "归母", "母净", "净利", "利润"):
        assert expected_token in bigrams


# --------------------------------------------------------------------------- #
# 3. 混合检索 Top-1 精准度（三个必测查询）
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("question", "expected_filename", "expected_period", "expected_page", "expected_content"),
    [
        (
            "星海科技2024年前三季度营业收入和归母净利润",
            "星海科技2024年第三季度报告.md",
            "2024Q3",
            1,
            "42.60亿元",
        ),
        (
            "星海科技2023年全年营业收入",
            "星海科技2023年年度报告.md",
            "2023FY",
            1,
            "51.20亿元",
        ),
        (
            "锦川乳业2024年预测归母净利润",
            RESEARCH_PDF_FILENAME,
            "2024年度策略",
            2,
            "34.20亿元",
        ),
    ],
)
def test_hybrid_retrieval_top1(
    client,
    db,
    question,
    expected_filename,
    expected_period,
    expected_page,
    expected_content,
):
    hits = get_hybrid_index().search(question, top_k=5)
    assert hits, f"查询无召回：{question}"

    top = hits[0]
    chunk = db.get(Chunk, top["chunk_id"])
    assert chunk is not None
    document = db.get(Document, chunk.document_id)
    assert document is not None

    assert document.filename == expected_filename, (
        f" query={question!r} 命中 {document.filename}，期望 {expected_filename}"
    )
    assert chunk.report_period == expected_period
    assert chunk.page_num == expected_page
    assert expected_content in chunk.content

    # Top-1 稠密相似度必须高于第 1 层护栏硬阈值，确保可被正常作答
    assert top["dense_score"] >= settings.min_retrieval_dense_score
    assert top["source_type"] == "document_chunk"
    assert top["verified_boost"] is False

    # 融合打分公式：0.65 * dense + 0.35 * norm_bm25
    expected_hybrid = (
        DENSE_WEIGHT * top["dense_score"] + BM25_WEIGHT * top["norm_bm25"]
    )
    assert top["hybrid_score"] == pytest.approx(expected_hybrid, abs=1e-9)
    assert top["final_score"] == top["hybrid_score"]


# --------------------------------------------------------------------------- #
# 4. 权威纠错切片增量索引与 +0.15 加成
# --------------------------------------------------------------------------- #
def test_verified_correction_gets_authority_boost(client, db):
    index = get_hybrid_index()
    baseline_size = index.size

    correction_document = db.get(Document, "doc_verified_corrections")
    created_document = correction_document is None
    if created_document:
        correction_document = Document(
            id="doc_verified_corrections",
            filename="经审核人工纠错权威知识库",
            file_type="correction",
            company=None,
            report_period=None,
            doc_type="verified_qa",
            char_count=0,
            chunk_count=0,
            status="indexed",
        )
        db.add(correction_document)
        db.commit()

    content = (
        "【经双人复核权威纠错知识】\n"
        "标准问题：星海科技2024年前三季度研发费用占营业收入比例是多少？\n"
        "权威核实答案：星海科技2024年前三季度研发费用为4.82亿元，研发费用率为11.31%。\n"
        "依据与口径说明：依据《星海科技2024年第三季度报告》第二章研发投入披露。\n"
        "纠错人：张工（高级行业分析师） | 复核确认人：李总（投研风控主管）"
    )
    correction_chunk = Chunk(
        document_id=correction_document.id,
        chunk_index=0,
        content=content,
        embedding_text=build_embedding_text(
            correction_document.filename,
            "星海科技",
            "2024Q3",
            "人工纠错权威条目",
            content,
        ),
        section_title="人工纠错权威条目",
        page_num=None,
        company="星海科技",
        report_period="2024Q3",
        source_type="verified_correction",
        is_active=True,
    )
    db.add(correction_chunk)
    db.commit()

    try:
        vectors = get_embedder().encode_passages([correction_chunk.embedding_text])
        added = index.add_chunks([correction_chunk], vectors)
        assert added == 1
        assert index.size == baseline_size + 1
        chunk_ids = json.loads(
            (settings.index_dir / "chunk_ids.json").read_text(encoding="utf-8")
        )
        assert correction_chunk.id in chunk_ids

        hits = index.search(
            "星海科技2024年前三季度研发费用占营业收入比例是多少？", top_k=5
        )
        assert hits
        top = hits[0]
        assert top["chunk_id"] == correction_chunk.id
        assert top["source_type"] == "verified_correction"
        assert top["dense_score"] >= VERIFIED_DENSE_THRESHOLD
        assert top["verified_boost"] is True
        assert top["final_score"] == pytest.approx(
            min(1.0, top["hybrid_score"] + VERIFIED_BOOST), abs=1e-9
        )

        # 普通文档切片不得享受加成
        competitors = [hit for hit in hits[1:] if hit["chunk_id"] != correction_chunk.id]
        assert competitors
        for hit in competitors:
            assert hit["verified_boost"] is False
            assert hit["final_score"] == pytest.approx(hit["hybrid_score"], abs=1e-9)
        assert top["final_score"] > max(hit["final_score"] for hit in competitors)
    finally:
        index.remove_document_chunks(db, correction_document.id)
        db.delete(correction_chunk)
        db.commit()
        if created_document:
            db.delete(correction_document)
            db.commit()

    assert index.size == baseline_size


# --------------------------------------------------------------------------- #
# 5. 健康检查与文档管理 API
# --------------------------------------------------------------------------- #
def test_health_endpoint_contract(client, db):
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()

    assert payload["status"] == "ok"
    assert payload["embedding_model"] == "BAAI/bge-small-zh-v1.5"
    assert payload["llm_model"] == "deepseek-chat"
    assert isinstance(payload["llm_configured"], bool)

    stats = payload["stats"]
    assert set(stats) == {
        "document_count",
        "active_chunk_count",
        "verified_correction_count",
        "pending_review_count",
        "open_escalation_count",
    }
    db.expire_all()
    assert stats["document_count"] == db.query(Document).count() == 4
    assert stats["active_chunk_count"] == len(_active_chunks(db))
    assert stats["active_chunk_count"] == get_hybrid_index().size
    assert stats["verified_correction_count"] == 0
    assert stats["pending_review_count"] == 0
    assert stats["open_escalation_count"] == 0


def test_document_upload_list_chunks_and_soft_delete(client, db):
    baseline_chunks = get_hybrid_index().size

    markdown_content = (
        "# 澜海医药股份有限公司2024年半年度报告\n\n"
        "## 一、主要财务数据\n\n"
        "澜海医药2024年上半年实现营业收入12.30亿元，同比增长9.80%；"
        "归母净利润1.45亿元，同比增长11.20%。\n"
    ).encode("utf-8")
    text_content = (
        "云帆电子股份有限公司\n"
        "2024年第三季度业绩公告\n"
        "股票代码：688001.SH\n\n"
        "一、主要财务数据\n\n"
        "2024年前三季度，公司实现营业收入8.60亿元，同比增长15.40%；"
        "归母净利润0.92亿元。\n"
    ).encode("utf-8")
    pdf_bytes = (SEED_DOCS_DIR / RESEARCH_PDF_FILENAME).read_bytes()

    uploads = [
        _upload(
            client,
            "澜海医药2024年半年度报告.md",
            markdown_content,
            "text/markdown",
        ),
        _upload(
            client,
            "云帆电子2024年第三季度业绩公告.txt",
            text_content,
            "text/plain",
            doc_type="announcement",
        ),
        _upload(
            client,
            "宏远消费行业2024年度投资策略研报（上传版）.pdf",
            pdf_bytes,
            "application/pdf",
        ),
    ]
    uploaded_documents = []
    for response in uploads:
        assert response.status_code == 200, response.text
        document = response.json()
        assert document["chunk_count"] >= 1
        assert document["char_count"] > 0
        assert document["status"] == "indexed"
        uploaded_documents.append(document)

    md_document, txt_document, pdf_document = uploaded_documents
    assert md_document["company"] == "澜海医药"
    assert md_document["report_period"] == "2024H1"
    assert md_document["file_type"] == "md"

    assert txt_document["company"] == "云帆电子"
    assert txt_document["report_period"] == "2024Q3"
    assert txt_document["doc_type"] == "announcement"

    assert pdf_document["company"] == "宏远消费行业"
    assert pdf_document["report_period"] == "2024年度策略"
    assert pdf_document["file_type"] == "pdf"
    assert pdf_document["chunk_count"] == 3

    # 上传文件已落盘到 data/uploads
    stored_files = list(settings.uploads_dir.glob("*"))
    assert len(stored_files) >= 3

    db.expire_all()
    assert len(_active_chunks(db)) == baseline_chunks + sum(
        document["chunk_count"] for document in uploaded_documents
    )
    assert get_hybrid_index().size == len(_active_chunks(db))

    # 文档列表（按创建时间倒序，包含新上传文档）
    list_response = client.get("/api/documents")
    assert list_response.status_code == 200
    listed = list_response.json()
    listed_ids = {document["id"] for document in listed}
    assert {document["id"] for document in uploaded_documents} <= listed_ids
    created_times = [document["created_at"] for document in listed]
    assert created_times == sorted(created_times, reverse=True)

    # 切片预览
    chunks_response = client.get(f"/api/documents/{md_document['id']}/chunks")
    assert chunks_response.status_code == 200
    chunks = chunks_response.json()
    assert len(chunks) == md_document["chunk_count"]
    first_chunk = chunks[0]
    assert first_chunk["document_id"] == md_document["id"]
    assert first_chunk["content"] and "12.30亿元" in "".join(
        chunk["content"] for chunk in chunks
    )
    assert first_chunk["embedding_text"].startswith(
        "【文档：澜海医药2024年半年度报告.md | 主体：澜海医药 | 报告期：2024H1 | 章节："
    )

    # 上传的 PDF 同样保留 1/2/3 真实页码（PyMuPDF 解析）
    pdf_chunks_response = client.get(f"/api/documents/{pdf_document['id']}/chunks")
    assert pdf_chunks_response.status_code == 200
    pdf_chunks = pdf_chunks_response.json()
    assert {chunk["page_num"] for chunk in pdf_chunks} == {1, 2, 3}
    pdf_page_2_text = "".join(
        chunk["content"] for chunk in pdf_chunks if chunk["page_num"] == 2
    )
    assert "315.00亿元" in pdf_page_2_text
    assert "20-22倍" in pdf_page_2_text
    assert all(chunk["source_type"] == "document_chunk" for chunk in pdf_chunks)

    # 软删除并同步刷新混合索引
    for document in uploaded_documents:
        delete_response = client.delete(f"/api/documents/{document['id']}")
        assert delete_response.status_code == 200
        deleted = delete_response.json()
        assert deleted["doc_id"] == document["id"]
        assert deleted["deleted_chunk_count"] == document["chunk_count"]
        assert deleted["status"] == "deleted"

        after_chunks = client.get(f"/api/documents/{document['id']}/chunks")
        assert after_chunks.status_code == 200
        assert after_chunks.json() == []

    db.expire_all()
    assert len(_active_chunks(db)) == baseline_chunks
    assert get_hybrid_index().size == baseline_chunks
    assert (
        db.query(Chunk)
        .filter(Chunk.document_id == md_document["id"], Chunk.is_active.is_(True))
        .count()
        == 0
    )

    # 上传与删除均写入审计日志
    db.expire_all()
    for document in uploaded_documents:
        actions = {
            log.action
            for log in db.query(AuditLog)
            .filter(
                AuditLog.entity_type == "DOCUMENT",
                AuditLog.entity_id == document["id"],
            )
            .all()
        }
        assert {"DOC_UPLOADED", "DOC_DELETED"} <= actions


def test_upload_rejects_unsupported_and_empty_files(client):
    unsupported = _upload(
        client,
        "违规文档.docx",
        b"not a real document",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert unsupported.status_code == 400

    empty = _upload(client, "空文档.txt", b"", "text/plain")
    assert empty.status_code == 400

    missing = client.delete("/api/documents/not-a-real-document-id")
    assert missing.status_code == 404


def test_seed_endpoint_is_idempotent_and_supports_reset(client, db):
    db.expire_all()
    baseline_chunks = len(_active_chunks(db))

    first = client.post("/api/documents/seed", json={"reset_all": False})
    assert first.status_code == 200, first.text
    first_payload = first.json()
    assert first_payload["seeded_count"] == 0  # 启动时已完成预置，幂等跳过
    assert first_payload["total_chunks"] == baseline_chunks
    assert {document["filename"] for document in first_payload["documents"]} == SEED_FILENAMES

    # 允许不传请求体（默认 reset_all=false）
    second = client.post("/api/documents/seed")
    assert second.status_code == 200
    assert second.json()["seeded_count"] == 0

    # reset_all=true 清空全部文档/工单/历史并重新初始化演示环境
    reset = client.post("/api/documents/seed", json={"reset_all": True})
    assert reset.status_code == 200, reset.text
    reset_payload = reset.json()
    assert reset_payload["seeded_count"] == 4
    assert reset_payload["total_chunks"] == baseline_chunks
    assert {document["filename"] for document in reset_payload["documents"]} == SEED_FILENAMES

    db.expire_all()
    assert db.query(Document).count() == 4
    assert len(_active_chunks(db)) == baseline_chunks
    assert get_hybrid_index().size == baseline_chunks
    assert db.query(QaLog).count() == 0
    assert db.query(CorrectionTicket).count() == 0

    # 重置后审计日志只保留一条新的 CORPUS_SEEDED
    seed_audits = (
        db.query(AuditLog).filter(AuditLog.action == "CORPUS_SEEDED").all()
    )
    assert len(seed_audits) == 1
    assert seed_audits[0].detail

    health = client.get("/api/health").json()
    assert health["stats"]["document_count"] == 4
    assert health["stats"]["active_chunk_count"] == baseline_chunks
