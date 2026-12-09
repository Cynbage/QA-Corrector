"""预置投研语料库初始化服务（Spec 04 第 1 节）。

4 份种子文档：
1. ``星海科技2023年年度报告.md``
2. ``星海科技2024年第三季度报告.md``
3. ``华曜新能源2024年半年度业绩公告.txt``
4. ``宏远消费行业2024年度投资策略研报.pdf``（由本服务使用 PyMuPDF 自动生成标准 3 页中文 PDF）

PDF 生成优先使用 Windows 系统字体 ``C:/Windows/Fonts/msyh.ttc``，回退
``C:/Windows/Fonts/simhei.ttf``，最终回退 PyMuPDF 内置简体中文字体 ``china-ss``；
生成后立即用 PyMuPDF 重新提取文本进行锚点校验，确保页码与中文数字 100% 可还原。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

try:  # PyMuPDF >= 1.24 推荐的新模块名；旧版本回退 fitz
    import pymupdf as fitz
except ImportError:  # pragma: no cover - 兼容旧版 PyMuPDF
    import fitz  # type: ignore[no-redef]

from ..config import SEED_DOCS_DIR
from ..models import AuditLog, Chunk, CorrectionTicket, Document, QaLog
from .audit_service import log_audit
from .hybrid_index import HybridIndex
from .parser import parse_and_chunk


@dataclass(frozen=True)
class SeedDocumentSpec:
    """一份预置种子文档的权威元数据（Spec 04 1）。"""

    filename: str
    file_type: str
    doc_type: str
    company: str
    report_period: str


SEED_DOCUMENTS: tuple[SeedDocumentSpec, ...] = (
    SeedDocumentSpec(
        filename="星海科技2023年年度报告.md",
        file_type="md",
        doc_type="financial_report",
        company="星海科技",
        report_period="2023FY",
    ),
    SeedDocumentSpec(
        filename="星海科技2024年第三季度报告.md",
        file_type="md",
        doc_type="financial_report",
        company="星海科技",
        report_period="2024Q3",
    ),
    SeedDocumentSpec(
        filename="华曜新能源2024年半年度业绩公告.txt",
        file_type="txt",
        doc_type="announcement",
        company="华曜新能源",
        report_period="2024H1",
    ),
    SeedDocumentSpec(
        filename="宏远消费行业2024年度投资策略研报.pdf",
        file_type="pdf",
        doc_type="research_report",
        company="宏远消费行业",
        report_period="2024年度策略",
    ),
)

RESEARCH_PDF_FILENAME = "宏远消费行业2024年度投资策略研报.pdf"

# --------------------------------------------------------------------------- #
# PDF 三页内容（严格覆盖 Spec 04 文档 4 的全部锚点事实）
# --------------------------------------------------------------------------- #
PDF_PAGE_LINES: tuple[tuple[str, ...], ...] = (
    (
        "宏远证券研究所 · 消费行业深度研究",
        "宏远消费行业2024年度投资策略研报",
        "——食品饮料与必选消费：龙头确定性回归",
        "",
        "一、核心投资观点与行业评级",
        "",
        "我们维持食品饮料与必选消费行业“超配”评级。",
        "在居民消费意愿温和修复、龙头渠道效率持续提升的背景下，",
        "预计2024年大众消费品龙头板块整体营业收入增速中枢为8.50%，",
        "归母净利润增速中枢为12.00%。",
        "建议优先配置具备强品牌力、高现金流与稳定分红能力的细分龙头。",
    ),
    (
        "二、核心推荐标的：锦川乳业（600998.SH）盈利预测",
        "",
        "我们重点推荐区域乳制品龙头锦川乳业（600998.SH）。",
        "预测锦川乳业2024年全年实现营业收入315.00亿元，",
        "预测2024年归母净利润34.20亿元，",
        "给予2024年目标市盈率（PE）估值区间20-22倍。",
        "核心推荐逻辑：低温鲜奶产品全国化扩张，",
        "2023年低温鲜奶收入占比已达26.50%，",
        "产品结构升级与规模效应有望带动盈利持续改善。",
    ),
    (
        "三、行业主要风险提示",
        "",
        "1）原奶、白糖及包材等大宗原材料价格大幅波动风险；",
        "2）终端餐饮及礼赠消费需求复苏斜率不及预期风险；",
        "3）行业渠道促销费用投放加剧导致净利率承压风险。",
        "",
        "本报告仅供内部投研交流使用，不构成任何投资建议。",
    ),
)

# 生成后必须能被 PyMuPDF 精确提取的锚点（含页码）
PDF_PAGE_ANCHORS: dict[int, tuple[str, ...]] = {
    1: ("核心投资观点与行业评级", "超配", "8.50%", "12.00%"),
    2: ("锦川乳业", "600998.SH", "315.00亿元", "34.20亿元", "20-22倍", "26.50%"),
    3: ("行业主要风险提示", "原材料", "复苏", "净利率"),
}

_FONT_CANDIDATES: tuple[tuple[str, str], ...] = (
    ("msyh", "C:/Windows/Fonts/msyh.ttc"),
    ("simhei", "C:/Windows/Fonts/simhei.ttf"),
)


def _font_candidates() -> list[tuple[str, str | None]]:
    candidates: list[tuple[str, str | None]] = [
        (name, path) for name, path in _FONT_CANDIDATES if Path(path).exists()
    ]
    # PyMuPDF 内置简体中文字体（无需字体文件），确保跨机器可用
    candidates.append(("china-ss", None))
    return candidates


def _render_pdf(path: Path, fontname: str, fontfile: str | None) -> None:
    document = fitz.open()
    try:
        for page_lines in PDF_PAGE_LINES:
            page = document.new_page(width=595, height=842)  # A4
            # 页眉分隔线，提升研报观感
            page.draw_line(
                (56, 64),
                (539, 64),
                color=(0.55, 0.55, 0.55),
                width=1.0,
            )
            y = 105.0
            for index, line in enumerate(page_lines):
                if not line.strip():
                    y += 16.0
                    continue
                if index == 0:
                    font_size, color = 9.5, (0.45, 0.45, 0.45)
                elif index == 1:
                    font_size, color = 18.0, (0, 0, 0)
                elif line.startswith("——"):
                    font_size, color = 12.0, (0.30, 0.30, 0.30)
                elif line.startswith(("一、", "二、", "三、")):
                    font_size, color = 14.0, (0, 0, 0)
                else:
                    font_size, color = 12.0, (0, 0, 0)
                page.insert_text(
                    (56, y),
                    line,
                    fontname=fontname,
                    fontfile=fontfile,
                    fontsize=font_size,
                    color=color,
                )
                y += font_size * 2.0
        # 中文字体文件（尤其 msyh.ttc）体积较大，保存前做字体子集化，避免 PDF 臃肿
        try:
            document.subset_fonts()
        except Exception:  # noqa: BLE001 - 老版本 PyMuPDF 无此 API 时退回完整嵌入
            pass
        document.save(str(path), garbage=4, deflate=True)
    finally:
        document.close()


def pdf_matches_spec(path: str | Path) -> bool:
    """校验 PDF 为 3 页且每页锚点中文数字可被 PyMuPDF 精确提取。"""
    path = Path(path)
    if not path.exists():
        return False
    try:
        with fitz.open(str(path)) as document:
            if document.page_count != 3:
                return False
            page_texts = [page.get_text("text") for page in document]
    except Exception:  # noqa: BLE001
        return False
    for page_num, anchors in PDF_PAGE_ANCHORS.items():
        text = page_texts[page_num - 1]
        if not all(anchor in text for anchor in anchors):
            return False
    return True


def ensure_seed_pdf(path: str | Path | None = None, force: bool = False) -> Path:
    """确保 3 页标准中文 PDF 存在且内容可精确提取；必要时自动生成。"""
    target = Path(path) if path else SEED_DOCS_DIR / RESEARCH_PDF_FILENAME
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and not force and pdf_matches_spec(target):
        return target

    temporary = target.with_name(f"{target.stem}.tmp.pdf")
    errors: list[str] = []
    for fontname, fontfile in _font_candidates():
        try:
            _render_pdf(temporary, fontname, fontfile)
            if pdf_matches_spec(temporary):
                os.replace(temporary, target)
                return target
            errors.append(f"{fontname}: 文本提取锚点校验未通过")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{fontname}: {type(exc).__name__}: {exc}")
        finally:
            temporary.unlink(missing_ok=True)
    raise RuntimeError(
        "生成 3 页中文 PDF 失败，已尝试全部字体：" + "; ".join(errors)
    )


def ensure_seed_documents(force_pdf: bool = False) -> list[tuple[SeedDocumentSpec, Path]]:
    """校验 md/txt 种子文档存在，并确保 PDF 生成完毕。"""
    missing = [
        spec.filename
        for spec in SEED_DOCUMENTS
        if spec.file_type in {"md", "txt"}
        and not (SEED_DOCS_DIR / spec.filename).exists()
    ]
    if missing:
        raise FileNotFoundError(
            f"data/seed_docs 缺少预置语料文件：{', '.join(missing)}"
        )
    ensure_seed_pdf(force=force_pdf)
    return [
        (spec, SEED_DOCS_DIR / spec.filename) for spec in SEED_DOCUMENTS
    ]


def _reset_all(db, hybrid_index: HybridIndex) -> None:  # noqa: ANN001
    """清空全部文档、切片、工单、问答历史与审计日志，并清空索引。"""
    db.query(Chunk).delete(synchronize_session=False)
    db.query(CorrectionTicket).delete(synchronize_session=False)
    db.query(QaLog).delete(synchronize_session=False)
    db.query(AuditLog).delete(synchronize_session=False)
    db.query(Document).delete(synchronize_session=False)
    db.commit()
    hybrid_index.clear()


def _restore_deleted_seed_document(db, document: Document) -> bool:  # noqa: ANN001
    """恢复被软删除的种子文档：优先重新激活既有切片，无切片则返回 False 供重新导入。"""
    chunks = db.query(Chunk).filter(Chunk.document_id == document.id).all()
    if not chunks:
        db.delete(document)
        db.commit()
        return False
    for chunk in chunks:
        chunk.is_active = True
    document.status = "indexed"
    document.chunk_count = len(chunks)
    db.commit()
    return True


def seed_corpus(
    db,
    hybrid_index: HybridIndex,
    reset_all: bool = False,
) -> dict:
    """幂等导入 4 份预置语料并重建混合索引，写入 ``CORPUS_SEEDED`` 审计日志。"""
    if reset_all:
        _reset_all(db, hybrid_index)

    seeded_documents = ensure_seed_documents()
    created_count = 0
    for spec, path in seeded_documents:
        existing = (
            db.query(Document).filter(Document.filename == spec.filename).first()
        )
        if existing is not None:
            if existing.status != "deleted":
                continue
            # 软删除的种子文档允许通过 /api/documents/seed 恢复激活
            if _restore_deleted_seed_document(db, existing):
                created_count += 1
                continue
            # 切片已不存在：先前已删除文档记录，继续走下方重新导入流程

        parsed, drafts = parse_and_chunk(
            path,
            filename=spec.filename,
            file_type=spec.file_type,
            company=spec.company,
            report_period=spec.report_period,
            doc_type=spec.doc_type,
        )
        if not drafts:
            raise ValueError(f"预置文档未解析出有效切片：{spec.filename}")

        document = Document(
            filename=spec.filename,
            file_type=spec.file_type,
            company=parsed.company,
            report_period=parsed.report_period,
            doc_type=spec.doc_type,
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
        document.chunk_count = len(chunk_rows)
        db.commit()
        created_count += 1

    total_chunks = hybrid_index.rebuild_from_db(db)

    documents = (
        db.query(Document)
        .filter(Document.filename.in_([spec.filename for spec in SEED_DOCUMENTS]))
        .order_by(Document.created_at.asc())
        .all()
    )
    log_audit(
        db,
        entity_type="KNOWLEDGE_BASE",
        entity_id="seed_corpus",
        action="CORPUS_SEEDED",
        detail=(
            f"预置投研语料库初始化完成：本次新增 {created_count} 份文档，"
            f"当前预置文档 {len(documents)} 份，活跃切片 {total_chunks} 条。"
        ),
        after_state={
            "seeded_count": created_count,
            "total_chunks": total_chunks,
            "documents": [spec.filename for spec in SEED_DOCUMENTS],
        },
    )
    return {
        "seeded_count": created_count,
        "total_chunks": total_chunks,
        "documents": documents,
    }


__all__ = [
    "SeedDocumentSpec",
    "SEED_DOCUMENTS",
    "RESEARCH_PDF_FILENAME",
    "PDF_PAGE_ANCHORS",
    "pdf_matches_spec",
    "ensure_seed_pdf",
    "ensure_seed_documents",
    "seed_corpus",
]
