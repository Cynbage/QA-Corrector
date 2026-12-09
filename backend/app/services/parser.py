"""多格式文档解析（TXT / MD / PDF）与金融语义切片器。

严格对齐 Spec 02 第 1 节：
- PDF 优先 ``PyMuPDF (fitz)`` 按页提取并记录从 1 开始的真实页码，异常时回退 ``pypdf``；
- Markdown 按 ``# / ## / ###`` 标题层级识别章节；
- TXT 识别 ``一、``、``（一）``、``第X节`` 等中文财报章节头；
- 未显式传入主体/报告期时，从「文件名 + 正文前 500 字」自动识别；
- 章节长度 ``<= 480`` 字符时整段保留，超长章节按段落/句子边界聚合切分为
  350~480 字的切片，相邻切片保留 60~80 字重叠；
- ``content`` 保存干净原文，``embedding_text`` 前置文档/主体/报告期/章节元数据头。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# 切片规格（Spec 02 1.3）
MAX_CHUNK_CHARS = 480
MIN_CHUNK_CHARS = 350
OVERLAP_MIN_CHARS = 60
OVERLAP_MAX_CHARS = 80

SUPPORTED_FILE_TYPES: tuple[str, ...] = ("txt", "md", "pdf")
SUPPORTED_EXTENSIONS: tuple[str, ...] = tuple(f".{ext}" for ext in SUPPORTED_FILE_TYPES)

# --------------------------------------------------------------------------- #
# 数据结构
# --------------------------------------------------------------------------- #


@dataclass(slots=True)
class ParsedSection:
    """文档中的一个逻辑章节（PDF 中一页对应一个章节）。"""

    section_title: str | None
    page_num: int
    text: str


@dataclass(slots=True)
class ParsedDocument:
    """解析后的文档元数据与章节集合。"""

    filename: str
    file_type: str
    raw_text: str
    company: str | None
    report_period: str | None
    doc_type: str
    sections: list[ParsedSection] = field(default_factory=list)

    @property
    def char_count(self) -> int:
        return len(self.raw_text.strip())


@dataclass(slots=True)
class ChunkDraft:
    """待落库的切片草稿（尚未分配 ID 与文档内序号）。"""

    content: str
    embedding_text: str
    section_title: str | None
    page_num: int


# --------------------------------------------------------------------------- #
# 通用文本清洗
# --------------------------------------------------------------------------- #


def detect_file_type(filename: str) -> str:
    """根据扩展名返回 txt / md / pdf，非法扩展名抛 ValueError。"""
    suffix = Path(filename).suffix.lower().lstrip(".")
    if suffix not in SUPPORTED_FILE_TYPES:
        raise ValueError(f"不支持的文件类型：{suffix or '无扩展名'}（仅支持 txt / md / pdf）")
    return suffix


def normalize_text(text: str) -> str:
    """统一换行符、清理行尾空白、压缩过多连续空行（保留表格行内换行）。"""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _read_text_file(path: Path) -> str:
    """按 utf-8-sig / utf-8 / gb18030 依次尝试解码纯文本文件。"""
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return path.read_text(encoding=encoding)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return path.read_text(encoding="utf-8", errors="ignore")


# --------------------------------------------------------------------------- #
# 元数据自动识别（Spec 02 1.2）
# --------------------------------------------------------------------------- #

_STRATEGY_RE = re.compile(r"(20\d{2})\s*年度\s*(?:投资)?策略")
_INDUSTRY_REPORT_RE = re.compile(r"(20\d{2})\s*年(?:行业)?研报")
_Q3_RE = re.compile(
    r"(20\d{2})\s*(?:年\s*(?:第三季度|三季度|三季报|前三季度)|Q3)", re.IGNORECASE
)
_H1_RE = re.compile(
    r"(20\d{2})\s*(?:年\s*(?:半年度|上半年|中报|半年报)|H1)", re.IGNORECASE
)
_Q1_RE = re.compile(
    r"(20\d{2})\s*(?:年\s*(?:第一季度|一季度|一季报)|Q1)", re.IGNORECASE
)
_FY_RE = re.compile(
    r"(20\d{2})\s*(?:年\s*(?:年度报告|年度|年报)|FY)", re.IGNORECASE
)
_GENERIC_PERIOD_RE = re.compile(
    r"(20\d{2})\s*年\s*(年度|半年度|第一季度|第三季度|上半年|前三季度)"
)
_GENERIC_PERIOD_MAP = {
    "年度": "FY",
    "半年度": "H1",
    "上半年": "H1",
    "第一季度": "Q1",
    "第三季度": "Q3",
    "前三季度": "Q3",
}


def extract_report_period(text: str) -> str | None:
    """从任意文本中提取并标准化报告期（如 2024Q3 / 2024H1 / 2023FY / 2024年度策略）。"""
    if not text:
        return None
    match = _STRATEGY_RE.search(text)
    if match:
        return f"{match.group(1)}年度策略"
    match = _INDUSTRY_REPORT_RE.search(text)
    if match:
        return f"{match.group(1)}年度策略"
    for pattern, suffix in (
        (_Q3_RE, "Q3"),
        (_H1_RE, "H1"),
        (_Q1_RE, "Q1"),
        (_FY_RE, "FY"),
    ):
        match = pattern.search(text)
        if match:
            return f"{match.group(1)}{suffix}"
    match = _GENERIC_PERIOD_RE.search(text)
    if match:
        return f"{match.group(1)}{_GENERIC_PERIOD_MAP.get(match.group(2), '')}"
    return None


def detect_report_period(filename: str, text_head: str = "") -> str | None:
    """从文件名 + 正文前 500 字识别报告期。"""
    return extract_report_period(f"{filename}\n{(text_head or '')[:500]}")


# 内置种子语料主体，便于内容侧兜底识别
_KNOWN_COMPANIES: tuple[str, ...] = (
    "星海科技",
    "华曜新能源",
    "宏远消费行业",
    "锦川乳业",
)
_COMPANY_PREFIX_RE = re.compile(
    r"^([\u4e00-\u9fa5]{2,12}?)(?=20\d{2}\s*(?:年|年度|FY|Q[1-4]|H1))"
)
_COMPANY_SUFFIX_RE = re.compile(
    r"([\u4e00-\u9fa5]{2,10}?(?:科技|新能源|半导体|银行|证券|乳业|医药|电子|消费|汽车|能源|材料|装备|集团|股份))"
)


def _clean_company(name: str | None) -> str | None:
    if not name:
        return None
    cleaned = name.strip()
    for suffix in ("股份有限公司", "有限公司", "股份"):
        if cleaned.endswith(suffix) and len(cleaned) > len(suffix) + 1:
            cleaned = cleaned[: -len(suffix)]
    return cleaned or None


def detect_company(filename: str, text_head: str = "") -> str | None:
    """从文件名（优先）或正文前 500 字识别主体简称。"""
    stem = Path(filename or "").stem
    match = _COMPANY_PREFIX_RE.match(stem)
    if match:
        return _clean_company(match.group(1))
    for known in _KNOWN_COMPANIES:
        if known in stem:
            return known
    head = (text_head or "")[:500]
    for known in _KNOWN_COMPANIES:
        if known in head:
            return known
    match = _COMPANY_SUFFIX_RE.search(stem) or _COMPANY_SUFFIX_RE.search(head)
    if match:
        return _clean_company(match.group(1))
    return None


def detect_doc_type(filename: str, text_head: str = "") -> str:
    """识别文档类型：financial_report / research_report / announcement。"""
    name = filename or ""
    head = (text_head or "")[:300]
    if any(keyword in name for keyword in ("研报", "策略", "研究")):
        return "research_report"
    if "公告" in name:
        return "announcement"
    if any(
        keyword in name
        for keyword in ("年度报告", "季度报告", "季报", "半年度报告", "半年报", "年报")
    ):
        return "financial_report"
    if any(keyword in head for keyword in ("投资策略", "研报", "研究报告")):
        return "research_report"
    if "公告" in head:
        return "announcement"
    return "financial_report"


# --------------------------------------------------------------------------- #
# 章节级文本提取
# --------------------------------------------------------------------------- #

_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_SECTION_HEADER_RE = re.compile(
    r"^\s*(?:第[一二三四五六七八九十百零〇]+[章节篇]"
    r"|[一二三四五六七八九十]+、"
    r"|（[一二三四五六七八九十]+）"
    r"|[0-9]{1,2}[、.．])\s*\S"
)
_PDF_CHAPTER_RE = re.compile(
    r"^\s*(?:第[一二三四五六七八九十百零〇]+[章节篇]"
    r"|[一二三四五六七八九十]+、"
    r"|（[一二三四五六七八九十]+）)"
)


def _truncate_title(title: str | None) -> str | None:
    if not title:
        return None
    stripped = title.strip()
    return stripped[:255] if stripped else None


def _extract_pdf_pages(path: Path) -> list[tuple[int, str]]:
    """优先 PyMuPDF 按页提取，返回 [(page_num, text)]；异常时回退 pypdf。"""
    pages: list[tuple[int, str]] = []
    try:
        try:  # PyMuPDF >= 1.24 推荐的新模块名；旧版本回退 fitz
            import pymupdf as fitz
        except ImportError:  # pragma: no cover
            import fitz  # type: ignore[no-redef]

        with fitz.open(str(path)) as pdf_doc:
            pages = [
                (index + 1, page.get_text("text") or "")
                for index, page in enumerate(pdf_doc)
            ]
    except Exception:  # noqa: BLE001 - 解析器需要兼容各种损坏 PDF
        pages = []

    if any(text.strip() for _num, text in pages):
        return pages

    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return [
            (index + 1, page.extract_text() or "")
            for index, page in enumerate(reader.pages)
        ]
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"PDF 解析失败：{path.name}") from exc


def _sections_from_markdown(text: str) -> list[ParsedSection]:
    sections: list[ParsedSection] = []
    current_title: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        body = "\n".join(buffer).strip()
        if body:
            sections.append(
                ParsedSection(_truncate_title(current_title), 1, body)
            )
        buffer = []

    for line in text.split("\n"):
        match = _MD_HEADING_RE.match(line)
        if match:
            flush()
            current_title = match.group(2).strip() or None
        else:
            buffer.append(line)
    flush()
    return sections


def _sections_from_plain_text(text: str) -> list[ParsedSection]:
    sections: list[ParsedSection] = []
    current_title: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        body = "\n".join(buffer).strip()
        if body:
            sections.append(
                ParsedSection(_truncate_title(current_title), 1, body)
            )
        buffer = []

    for line in text.split("\n"):
        if _SECTION_HEADER_RE.match(line):
            flush()
            current_title = line.strip()
        else:
            buffer.append(line)
    flush()
    return sections


def _sections_from_pdf_pages(pages: list[tuple[int, str]]) -> tuple[str, list[ParsedSection]]:
    sections: list[ParsedSection] = []
    normalized_pages: list[str] = []
    for page_num, page_text in pages:
        text = normalize_text(page_text)
        normalized_pages.append(text)
        if not text:
            continue
        title: str | None = None
        for line in text.split("\n"):
            stripped = line.strip()
            if stripped and _PDF_CHAPTER_RE.match(stripped):
                title = stripped
                break
        if title is None:
            first_line = next(
                (line.strip() for line in text.split("\n") if line.strip()), ""
            )
            title = first_line or None
        sections.append(ParsedSection(_truncate_title(title), page_num, text))
    return "\n\n".join(normalized_pages), sections


# --------------------------------------------------------------------------- #
# 长章节切分（350~480 字，60~80 字重叠）
# --------------------------------------------------------------------------- #

_STRONG_BOUNDARIES = "。！？；\n"
_WEAK_BOUNDARIES = "，、："


def _find_split_end(text: str, lower: int, upper: int) -> int:
    """在 [lower, upper] 内自后向前寻找段落/句子边界，找不到则硬切至 upper。"""
    for index in range(upper, lower - 1, -1):
        if index - 1 >= 0 and text[index - 1] in _STRONG_BOUNDARIES:
            return index
    for index in range(upper, lower - 1, -1):
        if index - 1 >= 0 and text[index - 1] in _WEAK_BOUNDARIES:
            return index
    return upper


def _find_overlap_start(
    text: str,
    end: int,
    overlap_min: int = OVERLAP_MIN_CHARS,
    overlap_max: int = OVERLAP_MAX_CHARS,
) -> int:
    """确定下一块的起点，使相邻块重叠长度落在 60~80 字之间。"""
    lower = max(0, end - overlap_max)
    upper = max(lower, end - overlap_min)
    for index in range(lower, min(upper, end - 1) + 1):
        if index == 0:
            return 0
        if text[index].isspace():
            continue
        if text[index - 1] in _STRONG_BOUNDARIES or text[index - 1] in _WEAK_BOUNDARIES:
            return index
    return max(0, end - (overlap_min + overlap_max) // 2)


def split_long_text(
    text: str,
    max_chars: int = MAX_CHUNK_CHARS,
    min_chars: int = MIN_CHUNK_CHARS,
    overlap_min: int = OVERLAP_MIN_CHARS,
    overlap_max: int = OVERLAP_MAX_CHARS,
) -> list[str]:
    """按段落/句子边界聚合切分超长章节，单块 350~480 字、重叠 60~80 字。"""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    start = 0
    length = len(text)
    while start < length:
        if length - start <= max_chars:
            tail = text[start:].strip()
            if tail:
                chunks.append(tail)
            break
        upper = start + max_chars
        end = _find_split_end(text, start + min_chars, upper)
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= length:
            break
        next_start = _find_overlap_start(text, end, overlap_min, overlap_max)
        if next_start <= start:
            next_start = start + 1
        if next_start >= end:
            next_start = max(start + 1, end - overlap_min)
        start = next_start
    return chunks


# --------------------------------------------------------------------------- #
# 切片构建
# --------------------------------------------------------------------------- #


def build_embedding_text(
    filename: str,
    company: str | None,
    report_period: str | None,
    section_title: str | None,
    content: str,
) -> str:
    """构造 Spec 02 1.3 规定的向量化上下文头 + 干净正文。"""
    header = (
        f"【文档：{filename} | 主体：{company or '综合'} | "
        f"报告期：{report_period or '未标注'} | 章节：{section_title or '正文'}】"
    )
    return f"{header}\n{content}"


def build_chunks(parsed: ParsedDocument) -> list[ChunkDraft]:
    """将解析后的章节切分为切片草稿列表（保持章节与页码元数据）。"""
    drafts: list[ChunkDraft] = []
    for section in parsed.sections:
        body = section.text.strip()
        if not body:
            continue
        pieces = split_long_text(body)
        for piece in pieces:
            content = piece.strip()
            if not content:
                continue
            drafts.append(
                ChunkDraft(
                    content=content,
                    embedding_text=build_embedding_text(
                        parsed.filename,
                        parsed.company,
                        parsed.report_period,
                        section.section_title,
                        content,
                    ),
                    section_title=section.section_title,
                    page_num=section.page_num,
                )
            )
    return drafts


# --------------------------------------------------------------------------- #
# 对外统一入口
# --------------------------------------------------------------------------- #


def parse_document(
    path: str | Path,
    *,
    filename: str | None = None,
    file_type: str | None = None,
    company: str | None = None,
    report_period: str | None = None,
    doc_type: str | None = None,
) -> ParsedDocument:
    """解析单个文档，返回原文、章节与元数据。"""
    path = Path(path)
    filename = filename or path.name
    file_type = (file_type or detect_file_type(filename)).lower()
    if file_type not in SUPPORTED_FILE_TYPES:
        raise ValueError(f"不支持的文件类型：{file_type}")

    if file_type == "pdf":
        pages = _extract_pdf_pages(path)
        raw_text, sections = _sections_from_pdf_pages(pages)
    else:
        raw_text = normalize_text(_read_text_file(path))
        if not raw_text:
            raise ValueError(f"文档内容为空：{filename}")
        if file_type == "md":
            sections = _sections_from_markdown(raw_text)
        else:
            sections = _sections_from_plain_text(raw_text)
        if not sections:
            sections = [ParsedSection(None, 1, raw_text)]

    if not raw_text.strip():
        raise ValueError(f"文档内容为空或无法解析：{filename}")

    text_head = raw_text[:500]
    resolved_company = (company or "").strip() or detect_company(filename, text_head)
    resolved_period = (report_period or "").strip() or detect_report_period(
        filename, text_head
    )
    resolved_doc_type = (doc_type or "").strip() or detect_doc_type(filename, text_head)

    return ParsedDocument(
        filename=filename,
        file_type=file_type,
        raw_text=raw_text,
        company=resolved_company,
        report_period=resolved_period,
        doc_type=resolved_doc_type,
        sections=sections,
    )


def parse_and_chunk(
    path: str | Path,
    *,
    filename: str | None = None,
    file_type: str | None = None,
    company: str | None = None,
    report_period: str | None = None,
    doc_type: str | None = None,
) -> tuple[ParsedDocument, list[ChunkDraft]]:
    """解析文档并直接生成切片草稿。"""
    parsed = parse_document(
        path,
        filename=filename,
        file_type=file_type,
        company=company,
        report_period=report_period,
        doc_type=doc_type,
    )
    return parsed, build_chunks(parsed)


__all__ = [
    "MAX_CHUNK_CHARS",
    "MIN_CHUNK_CHARS",
    "OVERLAP_MIN_CHARS",
    "OVERLAP_MAX_CHARS",
    "SUPPORTED_FILE_TYPES",
    "SUPPORTED_EXTENSIONS",
    "ParsedDocument",
    "ParsedSection",
    "ChunkDraft",
    "detect_file_type",
    "normalize_text",
    "extract_report_period",
    "detect_report_period",
    "detect_company",
    "detect_doc_type",
    "split_long_text",
    "build_embedding_text",
    "build_chunks",
    "parse_document",
    "parse_and_chunk",
]
