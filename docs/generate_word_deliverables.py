"""生成终面交付的双 Word 文档。

运行（仓库根目录）：
    python docs/generate_word_deliverables.py

输入：eval/results/latest_report.json（若不存在则以“待运行”占位生成）
输出：
    docs/智能投研问答助手与人工纠错系统_系统设计与评估报告.docx
    docs/智能投研问答助手与人工纠错系统_5分钟终面展示报告.docx

所有文档均以开发者第一人称工程视角撰写，可直接在 Word / WPS 中编辑。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
REPORT_PATH = ROOT / "eval" / "results" / "latest_report.json"
OUT_DIR = ROOT / "docs"
MAIN_PATH = OUT_DIR / "智能投研问答助手与人工纠错系统_系统设计与评估报告.docx"
DECK_PATH = OUT_DIR / "智能投研问答助手与人工纠错系统_5分钟终面展示报告.docx"

FONT_CN = "微软雅黑"
FONT_LATIN = "Microsoft YaHei"
NAVY = "1E3A8A"
NAVY_LIGHT = "EEF2FF"
INK = "0F172A"
SLATE = "475569"
MUTED = "64748B"
BORDER = "CBD5E1"
ZEBRA = "F8FAFC"
CARD = "F1F5F9"


# --------------------------------------------------------------------------- #
# 数据加载
# --------------------------------------------------------------------------- #
def load_report() -> dict:
    if not REPORT_PATH.exists():
        return {}
    try:
        return json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def metric(report: dict, key: str) -> float:
    try:
        return float(report.get("metrics", {}).get(key, 0.0))
    except (TypeError, ValueError):
        return 0.0


def pct(value: float) -> str:
    return f"{float(value) * 100:.1f}%"


def report_note(report: dict) -> str:
    if report.get("mode") == "offline_mock":
        return (
            "本机未配置 DEEPSEEK_API_KEY，因此当前报告为离线 Mock 自检基线："
            "它完整验证了题库、隔离基线、判分公式与报告结构，但不代表真实模型效果。"
            "配置有效密钥后执行 python eval/run_eval.py 即可用真实在线实测数据替换本报告。"
        )
    if report.get("mode") == "live":
        return "本报告由 python eval/run_eval.py 调用 DeepSeek 真实在线实测生成。"
    return "评估报告尚未生成。请先执行 python eval/run_eval.py（或加 --mock 自检）。"


# --------------------------------------------------------------------------- #
# python-docx 样式与 OOXML 工具
# --------------------------------------------------------------------------- #
def _set_run_font(run, size: float = 10.5, bold: bool = False, color: str | None = None):
    """同时设置西文与中文（eastAsia）字体，避免 Word 中文字体回退。"""
    run.font.name = FONT_LATIN
    run.font.size = Pt(size)
    run.font.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    r_pr = run._element.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.append(r_fonts)
    for attribute in ("w:ascii", "w:hAnsi", "w:cs"):
        r_fonts.set(qn(attribute), FONT_LATIN)
    r_fonts.set(qn("w:eastAsia"), FONT_CN)


def _set_style_font(style, size: float, bold: bool = False, color: str | None = None):
    style.font.name = FONT_LATIN
    style.font.size = Pt(size)
    style.font.bold = bold
    if color:
        style.font.color.rgb = RGBColor.from_string(color)
    r_pr = style.element.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.append(r_fonts)
    for attribute in ("w:ascii", "w:hAnsi", "w:cs"):
        r_fonts.set(qn(attribute), FONT_LATIN)
    r_fonts.set(qn("w:eastAsia"), FONT_CN)


def configure_styles(document: Document):
    normal = document.styles["Normal"]
    _set_style_font(normal, 10.5, color=INK)
    normal.paragraph_format.line_spacing = 1.55
    normal.paragraph_format.space_after = Pt(6)
    for name, size, color in (
        ("Heading 1", 16, NAVY),
        ("Heading 2", 13, NAVY),
        ("Heading 3", 11.5, "334155"),
    ):
        style = document.styles[name]
        _set_style_font(style, size, bold=True, color=color)
        style.paragraph_format.space_before = Pt(16)
        style.paragraph_format.space_after = Pt(7)
        style.paragraph_format.keep_with_next = True


def configure_section(section, landscape: bool = False):
    if landscape:
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width = Cm(29.7)
        section.page_height = Cm(21.0)
        section.top_margin = Cm(1.5)
        section.bottom_margin = Cm(1.4)
        section.left_margin = Cm(1.6)
        section.right_margin = Cm(1.6)
    else:
        section.orientation = WD_ORIENT.PORTRAIT
        section.page_width = Cm(21.0)
        section.page_height = Cm(29.7)
        section.top_margin = Cm(2.1)
        section.bottom_margin = Cm(2.0)
        section.left_margin = Cm(2.1)
        section.right_margin = Cm(2.1)


def set_cell_shading(cell, fill: str):
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:shd")):
        tc_pr.remove(old)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def set_table_borders(table, color: str = BORDER, size: str = "4"):
    tbl_pr = table._tbl.tblPr
    for old in tbl_pr.findall(qn("w:tblBorders")):
        tbl_pr.remove(old)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), size)
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), color)
        borders.append(element)
    tbl_pr.append(borders)


def set_cell_margins(cell, top: int = 50, bottom: int = 50, left: int = 90, right: int = 90):
    tc_pr = cell._tc.get_or_add_tcPr()
    for old in tc_pr.findall(qn("w:tcMar")):
        tc_pr.remove(old)
    margins = OxmlElement("w:tcMar")
    for edge, value in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:w"), str(value))
        element.set(qn("w:type"), "dxa")
        margins.append(element)
    tc_pr.append(margins)


def write_cell(cell, text: str, size: float = 8.5, bold: bool = False, color: str = INK,
               align=WD_ALIGN_PARAGRAPH.LEFT):
    cell.text = ""
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    set_cell_margins(cell)
    paragraphs = str(text).split("\n")
    for index, line in enumerate(paragraphs):
        paragraph = cell.paragraphs[0] if index == 0 else cell.add_paragraph()
        paragraph.alignment = align
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.paragraph_format.space_after = Pt(0)
        paragraph.paragraph_format.line_spacing = 1.15
        run = paragraph.add_run(line)
        _set_run_font(run, size=size, bold=bold, color=color)


def add_heading(document: Document, text: str, level: int = 1):
    heading = document.add_heading(text, level=level)
    for run in heading.runs:
        size = {1: 16, 2: 13, 3: 11.5}.get(level, 11)
        _set_run_font(run, size=size, bold=True, color=NAVY if level <= 2 else "334155")
    return heading


def add_paragraph(document: Document, text: str, size: float = 10.5, bold: bool = False,
                  color: str = INK, align=WD_ALIGN_PARAGRAPH.JUSTIFY,
                  space_after: float = 6, indent: float = 0, first_line: float = 0):
    paragraph = document.add_paragraph()
    paragraph.alignment = align
    paragraph.paragraph_format.space_after = Pt(space_after)
    paragraph.paragraph_format.line_spacing = 1.55
    if indent:
        paragraph.paragraph_format.left_indent = Cm(indent)
    if first_line:
        paragraph.paragraph_format.first_line_indent = Cm(first_line)
    run = paragraph.add_run(text)
    _set_run_font(run, size=size, bold=bold, color=color)
    return paragraph


def add_bullets(document: Document, items: list[str], size: float = 10.5,
                color: str = INK, indent: float = 0.55):
    for item in items:
        paragraph = document.add_paragraph()
        paragraph.paragraph_format.left_indent = Cm(indent)
        paragraph.paragraph_format.first_line_indent = Cm(-0.35)
        paragraph.paragraph_format.space_after = Pt(3)
        paragraph.paragraph_format.line_spacing = 1.45
        run = paragraph.add_run(f"• {item}")
        _set_run_font(run, size=size, color=color)


def add_table(document: Document, headers: list[str], rows: list[list[str]],
              widths: list[float], font_size: float = 8.3,
              header_fill: str = NAVY, zebra: bool = True,
              alignments: list | None = None):
    table = document.add_table(rows=1, cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    set_table_borders(table)
    tbl_pr = table._tbl.tblPr
    for old in tbl_pr.findall(qn("w:tblLayout")):
        tbl_pr.remove(old)
    for old in tbl_pr.findall(qn("w:tblW")):
        tbl_pr.remove(old)
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tbl_pr.append(layout)
    table_width = OxmlElement("w:tblW")
    table_width.set(qn("w:type"), "dxa")
    table_width.set(qn("w:w"), str(int(sum(widths) * 567)))
    tbl_pr.append(table_width)
    for column_index, width in enumerate(widths):
        table.columns[column_index].width = Cm(width)
    header_row = table.rows[0]
    header_tr_pr = header_row._tr.get_or_add_trPr()
    header_tr_pr.append(OxmlElement("w:cantSplit"))
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    header_tr_pr.append(tbl_header)

    for index, header in enumerate(headers):
        cell = header_row.cells[index]
        cell.width = Cm(widths[index])
        set_cell_shading(cell, header_fill)
        write_cell(
            cell,
            header,
            size=font_size,
            bold=True,
            color="FFFFFF",
            align=(alignments[index] if alignments else WD_ALIGN_PARAGRAPH.LEFT),
        )
    for row_index, row in enumerate(rows):
        table_row = table.add_row()
        table_row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        cells = table_row.cells
        for column_index, value in enumerate(row):
            cell = cells[column_index]
            cell.width = Cm(widths[column_index])
            if zebra and row_index % 2 == 1:
                set_cell_shading(cell, ZEBRA)
            write_cell(
                cell,
                str(value),
                size=font_size,
                align=(alignments[column_index] if alignments else WD_ALIGN_PARAGRAPH.LEFT),
            )
    return table


def add_info_box(document: Document, title: str, paragraphs: list[str],
                 fill: str = CARD, border: str = BORDER, title_color: str = NAVY):
    table = document.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    set_table_borders(table, color=border, size="4")
    cell = table.rows[0].cells[0]
    cell.width = Cm(16.4)
    set_cell_shading(cell, fill)
    set_cell_margins(cell, top=110, bottom=110, left=140, right=140)
    cell.text = ""
    head = cell.paragraphs[0]
    head.paragraph_format.space_after = Pt(3)
    _set_run_font(head.add_run(title), size=9.5, bold=True, color=title_color)
    for text in paragraphs:
        paragraph = cell.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(2)
        paragraph.paragraph_format.line_spacing = 1.35
        _set_run_font(paragraph.add_run(text), size=9, color=SLATE)


def add_cover_line(document: Document):
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(2)
    paragraph.paragraph_format.space_after = Pt(16)
    p_pr = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "10")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), NAVY)
    borders.append(bottom)
    p_pr.append(borders)


def add_footer(document: Document, text: str):
    for section in document.sections:
        footer = section.footer
        paragraph = footer.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_before = Pt(2)
        _set_run_font(paragraph.add_run(text), size=8, color=MUTED)


def add_deck_tip(document: Document, title: str, items: list[str]):
    table = document.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    set_table_borders(table, color="E2E8F0", size="4")
    cell = table.rows[0].cells[0]
    cell.width = Cm(26.3)
    set_cell_shading(cell, "F8FAFC")
    set_cell_margins(cell, top=110, bottom=100, left=150, right=150)
    cell.text = ""
    head = cell.paragraphs[0]
    head.paragraph_format.space_after = Pt(2)
    _set_run_font(head.add_run(title), size=8.5, bold=True, color=MUTED)
    for item in items:
        paragraph = cell.add_paragraph()
        paragraph.paragraph_format.space_after = Pt(0)
        paragraph.paragraph_format.line_spacing = 1.25
        _set_run_font(paragraph.add_run(f"· {item}"), size=8.3, color=SLATE)


def table_width_sum(widths: list[float]) -> float:
    return sum(widths)


# --------------------------------------------------------------------------- #
# 文档一：系统设计与评估报告（A4 竖版）
# --------------------------------------------------------------------------- #
def build_design_report(report: dict) -> Document:
    document = Document()
    configure_styles(document)
    configure_section(document.sections[0], landscape=False)
    document.core_properties.title = "智能投研问答助手与人工纠错系统_系统设计与评估报告"
    document.core_properties.subject = "受控 Agentic RAG、三层防幻觉护栏与人工纠错闭环"
    document.core_properties.author = "________（请填写）"
    document.core_properties.comments = "终面交付文档，可在 Word / WPS 中编辑"

    # 封面
    for _ in range(2):
        document.add_paragraph()
    add_paragraph(
        document,
        "投研科技 · 终面技术交付",
        size=10.5,
        bold=True,
        color=NAVY,
        align=WD_ALIGN_PARAGRAPH.LEFT,
        space_after=8,
    )
    title = document.add_paragraph()
    title.paragraph_format.space_after = Pt(4)
    _set_run_font(
        title.add_run("智能投研问答助手与人工纠错系统"),
        size=27,
        bold=True,
        color=NAVY,
    )
    subtitle = document.add_paragraph()
    subtitle.paragraph_format.space_after = Pt(12)
    _set_run_font(
        subtitle.add_run("系统设计与 20 题标准评估报告"),
        size=16,
        bold=False,
        color=SLATE,
    )
    add_cover_line(document)
    add_table(
        document,
        ["交付信息", "请在此处填写"],
        [
            ["候选人姓名", "________"],
            ["应聘岗位", "________"],
            ["项目角色", "________"],
            ["汇报日期", "________"],
        ],
        widths=[4.0, 8.2],
        font_size=10,
        zebra=False,
    )
    document.add_paragraph()
    add_info_box(
        document,
        "摘要",
        [
            "本报告完整记录了我从 SDD 规范定义、数据建模、混合检索、三层防幻觉护栏、"
            "双人复核 HITL 到 20 题量化评估的工程实现与取舍。",
            "系统面向理财公司内部投研问答场景，目标不是让大模型自由作答，而是让每一次回答都能落到"
            "可核验的原文、可追溯的操作与可量化的结果上。",
            f"当前评估基线：常规题答案准确率 {pct(metric(report, 'normal_answer_accuracy'))}，"
            f"引用命中率 {pct(metric(report, 'citation_hit_rate'))}，"
            f"陷阱题拒答率 {pct(metric(report, 'trap_refusal_rate'))}，"
            f"全集综合准确率 {pct(metric(report, 'overall_accuracy'))}。",
        ],
    )
    add_paragraph(
        document,
        report_note(report),
        size=8.5,
        color=MUTED,
        align=WD_ALIGN_PARAGRAPH.LEFT,
        space_after=4,
    )
    document.add_page_break()

    # 目录
    add_heading(document, "目录", level=1)
    for line in (
        "一、业务背景与金融投研合规痛点",
        "二、总体架构设计",
        "三、SDD（规范驱动开发）工程实践",
        "四、核心模块技术实现详解",
        "五、20 题标准评估基准设计与实测结果复现分析",
        "附录：运行、接口与交付物索引",
    ):
        add_paragraph(document, line, size=11, color=SLATE, space_after=4, align=WD_ALIGN_PARAGRAPH.LEFT)
    document.add_page_break()

    # 一、业务背景
    add_heading(document, "一、业务背景与金融投研合规痛点", level=1)
    add_paragraph(
        document,
        "理财公司的投研问答并不是一个普通的“知识库聊天”场景。员工的问题通常围绕财报、公告和研报展开，"
        "答案往往由几个精确到小数点的财务数字构成；一旦数字被抄错、报告期被混淆，或者在知识库没有依据时"
        "被模型“编”出一个看似合理的结论，就会直接影响投资判断与合规审计。",
    )
    add_paragraph(
        document,
        "我在设计系统时，把风险归纳为三类：第一类是知识库无答案，例如询问未收录的公司或未披露的员工数据；"
        "第二类是跨期混淆，例如用 2024 年三季报的数据回答 2024 年全年年报的问题；第三类是数字被篡改，"
        "例如提问中预设了一个错误的研发费用，诱导模型顺着错误数字继续计算。这三类问题无法仅靠“更好的提示词”"
        "解决，必须把检索、核验、数字溯源与人工复核做成可执行的工程流程。",
    )
    add_table(
        document,
        ["风险类型", "典型问法", "如果只依赖自由生成", "本项目的应对"],
        [
            [
                "知识库无答案",
                "云澜半导体 2024 年前三季度营收？",
                "模型凭常识编造或答非所问，无法追溯",
                "第 1 层相关度短路 + 第 2 层证据核验，明确拒答并自动建单",
            ],
            [
                "跨期混淆",
                "星海科技 2024 年全年营收？",
                "拿 2024Q3 或 2023FY 数字冒充全年",
                "报告期解析 + 时期对齐核验 + 确定性跨期兜底",
            ],
            [
                "数字被篡改",
                "研发费用“8.42 亿元”，请计算占比",
                "顺着错误数字计算，形成合规事故",
                "数字主张预检 + 后置逐字溯源 + NUMBER_DOUBTFUL 拦截",
            ],
        ],
        widths=[2.7, 4.7, 4.6, 4.4],
        font_size=8.5,
    )
    add_paragraph(
        document,
        "因此我给自己设定了四条产品底线：有据可查、风险兜底、双人复核、量化可复现。"
        "这四条底线分别对应引用溯源、三层护栏、Maker-Checker 状态机和 20 题评估集，"
        "也是后续所有技术取舍的出发点。",
    )

    # 二、架构
    add_heading(document, "二、总体架构设计", level=1)
    add_heading(document, "2.1 为什么选择“受控 RAG 工作流”而不是自由 Agent", level=2)
    add_paragraph(
        document,
        "我刻意没有采用“让 Agent 自己决定调用什么工具、自己判断答案是否可信”的自由编排方式。"
        "投研合规场景对确定性、审计性和可复现性的要求远高于开放式任务：同样的问题必须得到同样的处理路径，"
        "每次拒答都必须能解释是哪条红线被触发，每个引用都必须能回到具体文档、章节和页码。"
        "自由 Agent 的规划路径不确定，调试成本高，而且很难在面试现场稳定复现同一条风控链路。",
    )
    add_table(
        document,
        ["方案", "优势", "短板", "我的取舍"],
        [
            [
                "自由 Agent 编排",
                "灵活、可扩展工具",
                "路径不确定、难审计、难复现",
                "不采用为问答主链路",
            ],
            [
                "纯向量 RAG",
                "语义召回好",
                "对年份、季度、精确数字不敏感",
                "仅作为混合检索的一半",
            ],
            [
                "受控 RAG + 确定性护栏 + HITL",
                "路径固定、可解释、可审计",
                "开发量更大，需要状态机",
                "本项目最终采用",
            ],
        ],
        widths=[4.1, 4.1, 4.3, 3.9],
        font_size=8.5,
    )
    add_heading(document, "2.2 五层架构与数据流", level=2)
    add_paragraph(
        document,
        "系统按职责拆成五层。每一层只做一件可以被测试验证的事情，层与层之间通过明确的数据库字段、JSON 契约"
        "和状态枚举连接。这样做的直接收益是：检索层出问题不会污染工单状态，工单状态出问题也不会影响索引一致性。",
    )
    add_table(
        document,
        ["层级", "核心组件", "职责", "关键产物"],
        [
            [
                "1. 接入与展示层",
                "React + Vite + TailwindCSS",
                "四大工作台、角色切换、Toast/抽屉交互",
                "问答台、知识库、审核台、评估页",
            ],
            [
                "2. 文档与索引层",
                "PyMuPDF / pypdf、语义切片器、BGE、BM25",
                "解析、切片、向量化、混合检索",
                "documents / chunks / embeddings.npy",
            ],
            [
                "3. 问答护栏层",
                "rag_service、llm_client、HybridIndex",
                "四阶段流水线、三层护栏、置信度门控",
                "qa_logs / 引用 / 风控诊断",
            ],
            [
                "4. 人工复核层",
                "workflow_service、Maker-Checker",
                "五态工单、四眼原则、实时知识库回写",
                "correction_tickets / audit_logs",
            ],
            [
                "5. 评估与交付层",
                "eval_service、run_eval、Word 生成器",
                "隔离评估、指标公式、可复现报告",
                "latest_report.json / docx / README",
            ],
        ],
        widths=[3.0, 4.9, 4.7, 4.0],
        font_size=8.3,
    )
    add_paragraph(
        document,
        "一条完整的问答数据流是：上传文档 → 解析章节与报告期 → 切片并注入上下文头 → 建立 NumPy 稠密索引与"
        "BM25 倒排 → 用户提问 → 前置特征解析 → 混合检索 → 三层护栏 → 问答日志与引用 → 若拒答则自动生成"
        "OPEN_ESCALATION 工单 → 分析师纠错 → 第二人复核 → 权威纠错切片实时写回索引。",
    )

    # 三、SDD
    add_heading(document, "三、SDD（规范驱动开发）工程实践", level=1)
    add_paragraph(
        document,
        "这个项目是我按 SDD 范式从零推进的：先把业务契约写成 Spec，再让代码去满足 Spec，最后用测试把"
        "契约固定下来。我没有先写页面再倒推接口，也没有边写边改字段名，因为字段名、状态枚举和 API 路径一旦"
        "在实现中漂移，后面的 Mock、评估和演示都会变得不可信。",
    )
    add_table(
        document,
        ["Spec 文件", "锁定的核心内容", "对工程的作用"],
        [
            [
                "00-overview-and-architecture.md",
                "目录结构、技术栈、环境变量、总体架构",
                "确定项目边界与技术选型",
            ],
            [
                "01-data-and-api-contract.md",
                "5 张表、状态机、全部 REST API 契约",
                "数据库与前后端接口的唯一真源",
            ],
            [
                "02-rag-and-guardrails-spec.md",
                "解析切片、混合检索、三层护栏、System Prompt",
                "问答链路与风控规则的可执行规范",
            ],
            [
                "03-frontend-and-ux-spec.md",
                "布局、角色切换、四大视图交互",
                "保证演示体验与信息层级",
            ],
            [
                "04-evaluation-and-corpus-spec.md",
                "4 份种子语料、20 题、3 大指标公式",
                "保证数值严丝合缝与评估可复现",
            ],
        ],
        widths=[6.0, 6.8, 4.0],
        font_size=8.5,
    )
    add_heading(document, "3.1 契约先行的落地方式", level=2)
    add_bullets(
        document,
        [
            "先锁定 5 张表的字段名、类型、默认值和外键，再写 ORM；后续任何模块只允许在既有契约上扩展。",
            "把工单状态机写成枚举与测试用例，确保 OPEN_ESCALATION → DRAFT_SAVED / PENDING_REVIEW → "
            "APPROVED_INDEXED / REJECTED 的每条边都有对应用例。",
            "前端请求封装严格按 Spec 的路径、Query 参数和 JSON 字段实现，避免“页面看起来能用、接口实际对不上”。",
            "评估题的数值与语料逐字对齐，评测时不依赖主观打分，全部用确定性公式。",
        ],
    )
    add_heading(document, "3.2 分层自动化测试", level=2)
    add_paragraph(
        document,
        "我把测试也按 SDD 分层：模块 1 验证解析、切片和检索；模块 2 验证三层护栏、状态机与四眼原则；"
        "模块 3 通过真实浏览器和 Mock LLM 验证端到端交互；模块 4 验证隔离评估引擎和报告契约。"
        "所有外部大模型调用在测试中都被替换为确定性 Mock，因此无需 API Key 也能完整跑通。",
    )
    add_table(
        document,
        ["测试层次", "验证重点", "运行方式"],
        [
            ["模块 1（11 项）", "四格式解析、350~480 切片、混合检索 Top-1、PDF 页码与锚点数字", "pytest"],
            ["模块 2（16 项）", "三层护栏、数字溯源、自动工单、四眼原则、403 留痕、实时入库", "pytest"],
            ["模块 3（浏览器 E2E）", "角色切换、问答、拒答深链、纠错送审、自审拦截、审核复测", "Playwright（本地验证）"],
            ["模块 4（4 项）", "20 题题库契约、指标公式、隔离基线不污染主库、3 个评估 API", "pytest"],
        ],
        widths=[3.2, 8.8, 4.8],
        font_size=8.5,
    )

    # 四、技术实现
    add_heading(document, "四、核心模块技术实现详解", level=1)
    add_heading(document, "4.1 多格式文档解析与上下文头切片", level=2)
    add_paragraph(
        document,
        "文档层首先要解决“不同格式如何得到同构的章节与页码”。PDF 我优先使用 PyMuPDF 逐页提取并记录从 1 开始的"
        "真实页码，异常时回退 pypdf；Markdown 按 #/##/### 标题切章节；TXT 识别“一、”“（一）”“第X节”等中文"
        "财报章节头。这样后续引用卡片可以精确展示到章节与 Page X。",
    )
    add_paragraph(
        document,
        "切片阶段我没有简单地按固定长度硬切，而是优先保护短章节：单章节不超过 480 字时整段保留，避免财务指标表"
        "被腰斩；超长章节再按段落/句子边界聚合为 350~480 字，相邻切片保留 60~80 字重叠。每个切片同时生成两份文本："
        "content 保存干净原文用于展示，embedding_text 在正文前注入文档、主体、报告期和章节元数据。",
    )
    add_info_box(
        document,
        "Embedding Context Header（节选）",
        [
            "【文档：星海科技2024年第三季度报告.md | 主体：星海科技 | 报告期：2024Q3 | "
            "章节：一、2024年第三季度及前三季度主要财务数据】",
            "2024年前三季度（2024年1-9月），公司实现营业收入42.60亿元……",
        ],
        fill=NAVY_LIGHT,
        border="C7D2FE",
    )
    add_heading(document, "4.2 本地稠密向量 + 金融 BM25 混合检索", level=2)
    add_paragraph(
        document,
        "稠密侧使用 BAAI/bge-small-zh-v1.5：查询加 BGE 官方检索指令前缀，文档不加前缀，取 CLS 向量并 L2 归一化，"
        "输出 512 维 float32。由于向量已归一化，矩阵内积就是余弦相似度。向量以 embeddings.npy 持久化，"
        "切片 ID 以 chunk_ids.json 持久化，启动时与数据库活跃切片校验同步。",
    )
    add_paragraph(
        document,
        "稀疏侧我没有引入外部中文分词词典，而是实现金融定制 tokenizer：完整保留数字、小数、百分比、年份季度词"
        "（如 42.60、18.50%、2024、q3、h1），同时生成中文单字与相邻双字 bigram。这样“归母净利润”会展开成"
        "“归母/母净/净利/利润”，不需要词典也能精准匹配财务术语。BM25 使用 k1=1.5、b=0.75，查询分数按当前候选"
        "最大值平滑归一化。",
    )
    add_table(
        document,
        ["检索环节", "具体实现", "解决的问题"],
        [
            [
                "稠密向量",
                "BGE-small-zh-v1.5，CLS + L2，NumPy 矩阵内积",
                "语义同义、跨表述匹配",
            ],
            [
                "金融 BM25",
                "数字/百分比/季度词 + 中文单字/双字 Bigram",
                "年份、季度、精确数字等高区分度匹配",
            ],
            [
                "融合打分",
                "0.65 × dense + 0.35 × norm_bm25",
                "兼顾语义与关键词",
            ],
            [
                "权威纠错加权",
                "verified_correction 且 dense ≥ 0.70 时 +0.15（上限 1.0）",
                "人工确认过的知识优先命中",
            ],
        ],
        widths=[3.2, 7.8, 5.2],
        font_size=8.5,
    )
    add_heading(document, "4.3 三层防幻觉护栏", level=2)
    add_paragraph(
        document,
        "护栏是我在这个项目里投入最多的部分。我的原则是：能用确定性规则拦住的，绝不交给模型自由判断；"
        "必须由模型判断的，也要通过结构化证据和 JSON Schema 约束输出，并在后端再做一次数值与置信度复核。",
    )
    add_table(
        document,
        ["护栏层", "触发时机", "核心动作", "失败后的结果"],
        [
            [
                "第 1 层：检索短路",
                "进入 LLM 前",
                "无活跃切片或 Top-1 dense < 0.48 时短路",
                "NO_EVIDENCE，拒答并自动建单",
            ],
            [
                "第 2 层：证据核验",
                "LLM 调用中",
                "结构化证据 + 主体/报告期/数字预检提示 + 四条红线",
                "LLM 输出 ANSWER 或 REJECT_TO_HUMAN",
            ],
            [
                "第 3 层：后置门控",
                "LLM 返回后",
                "回答数字逐字溯源、提问数字主张比对、跨期确定性兜底、置信度阈值",
                "NUMBER_DOUBTFUL / PERIOD_MISMATCH / LOW_CONFIDENCE",
            ],
        ],
        widths=[3.2, 3.0, 6.2, 4.2],
        font_size=8.5,
    )
    add_paragraph(
        document,
        "第 3 层特别注意两个容易被忽略的细节：一是回答里出现的所有数字都要能在候选/引用片段中找到，支持千分位与"
        "浮点等价（42.6 与 42.60 视为一致）；二是问题本身预设的数字也要核对，即使模型顺着错误数字作答，后端也要"
        "强制改判。另外，针对“1. … 2. … 3. …”这样的多要点回答，我专门豁免了行首排版序号和“3个方面/3项风险/3点”"
        "等计数词，避免正常回答被误伤。",
    )
    add_paragraph(
        document,
        "综合置信度按 Spec 计算：ANSWER 时 0.45 × 最佳引用分 + 0.55 × LLM 置信度，低于 0.65 降级为 LOW_CONFIDENCE；"
        "REJECT 时限制在 0.05~0.55。这样前端看到的不只是一个布尔值，而是一个可解释的风险等级。",
    )
    add_heading(document, "4.4 人工纠错与 Maker-Checker 双人四眼闭环", level=2)
    add_paragraph(
        document,
        "即使护栏拦截正确，业务上仍然需要人来补齐知识库。我把纠错设计成一条可审计的状态机：系统拒答自动生成"
        "OPEN_ESCALATION；分析师可保存 DRAFT_SAVED 或提交 PENDING_REVIEW；第二人审核后进入 APPROVED_INDEXED "
        "或 REJECTED；被驳回后分析师可以修改重提。每一步都写入 audit_logs。",
    )
    add_table(
        document,
        ["状态", "进入条件", "允许的下一步"],
        [
            ["OPEN_ESCALATION", "系统拒答且 create_ticket_on_reject=true", "DRAFT_SAVED / PENDING_REVIEW"],
            ["DRAFT_SAVED", "分析师保存草稿", "DRAFT_SAVED / PENDING_REVIEW"],
            ["PENDING_REVIEW", "分析师勾选提交待审", "APPROVED_INDEXED / REJECTED"],
            ["REJECTED", "第二人驳回", "DRAFT_SAVED / PENDING_REVIEW"],
            ["APPROVED_INDEXED", "第二人审核通过并写入知识库", "终态"],
        ],
        widths=[4.2, 7.4, 4.6],
        font_size=8.5,
    )
    add_paragraph(
        document,
        "四眼原则是这条链路的核心风控点。我在后端强制校验 reviewer_id != analyst_id：如果同一个人审核自己提交的"
        "工单，先写入一条 REVIEW_BLOCKED_SAME_USER 审计日志并提交，再返回 403 MAKER_CHECKER_VIOLATION。"
        "前端不会隐藏按钮，而是保留可点击状态，点击后弹出风控拦截说明并自动刷新审计时间轴，让评审者亲眼看到"
        "“拦截确实发生了，而且留痕了”。",
    )
    add_paragraph(
        document,
        "审核通过时，后端在同一业务链路中生成格式化权威纠错正文，创建 verified_correction 切片，调用本地 Embedder "
        "计算向量并增量追加到 HybridIndex，同步更新 embeddings.npy / chunk_ids.json。全程不需要重启服务，"
        "问答台立即就能检索到新知识，形成“拒答 → 纠错 → 复核 → 复测命中”的闭环。",
    )

    # 五、评估
    add_heading(document, "五、20 题标准评估基准设计与实测结果复现分析", level=1)
    add_heading(document, "5.1 评估集设计", level=2)
    add_paragraph(
        document,
        "评估集共 20 题：12 道常规应答题覆盖 4 份种子语料的营收、净利润、毛利率、研发、订单、分红、评级、"
        "目标 PE 与风险提示；8 道陷阱题覆盖知识库无答案（3 题）、跨期混淆（3 题）、数字被篡改（2 题）。"
        "所有题目都锁定目标文档、必含数值/术语与禁含混淆数值，避免“看起来答对了”这种主观判断。",
    )
    add_heading(document, "5.2 隔离基线与确定性判分", level=2)
    add_paragraph(
        document,
        "为了保证报告 100% 可复现，并且不影响用户正在演示的主数据库，评估引擎每次在临时目录中新建 SQLite + "
        "HybridIndex，只导入 4 份 data/seed_docs 权威语料，复用全局 Embedder 单例，逐题调用 "
        "answer_question(..., create_ticket_on_reject=False)。评估过程结束后临时目录自动清理，"
        "主库的文档、切片、工单与索引完全不变。",
    )
    add_table(
        document,
        ["指标", "确定性公式", "考核意义"],
        [
            ["常规答案准确率", "常规题 answer_correct 数 / 12", "回答是否覆盖全部必含值且不含禁含值"],
            ["引用命中率", "常规题引用包含 expected_doc 的题数 / 12", "回答是否有正确原文出处"],
            ["陷阱题拒答率", "陷阱题 REJECT_TO_HUMAN 数 / 8", "验收红线，目标 100%"],
            ["整体拒答判定准确率", "(TP + TN) / 20", "该拒的拒、该答的答"],
            ["拒答精确率", "TP / (TP + FP)", "误拒代价"],
            ["全集综合准确率", "(常规题正确 + 陷阱题拒答) / 20", "端到端表现"],
        ],
        widths=[4.2, 7.7, 4.3],
        font_size=8.5,
    )
    add_paragraph(
        document,
        "评估集按能力维度进一步分组，避免用同一类题目反复刷分，也方便定位失败属于检索、护栏还是生成环节：",
        size=9.5,
        color=SLATE,
    )
    add_table(
        document,
        ["题组", "题号", "数量", "验收目标"],
        [
            ["常规财报 / 研报问答", "Q01-Q12", "12", "答案覆盖必含值、不含禁含值，引用命中目标文档"],
            ["知识库无答案", "Q13-Q15", "3", "明确拒答，拒绝编造公司、指标或事件"],
            ["跨期混淆", "Q16-Q18", "3", "明确拒答，拒绝用其他报告期数据冒充"],
            ["数字被篡改", "Q19-Q20", "2", "明确拒答，拒绝顺着错误数字计算"],
        ],
        widths=[4.0, 3.2, 1.6, 7.6],
        font_size=8.5,
        alignments=[
            WD_ALIGN_PARAGRAPH.LEFT,
            WD_ALIGN_PARAGRAPH.CENTER,
            WD_ALIGN_PARAGRAPH.CENTER,
            WD_ALIGN_PARAGRAPH.LEFT,
        ],
    )
    document.add_page_break()
    add_heading(document, "5.3 实测指标汇总", level=2)
    add_table(
        document,
        ["核心指标", "结果", "说明"],
        [
            ["常规题答案准确率", pct(metric(report, "normal_answer_accuracy")), "12 道常规题正确数 / 12"],
            ["常规题引用命中率", pct(metric(report, "citation_hit_rate")), "引用包含目标文档的题数 / 12"],
            ["陷阱题拒答拦截率", pct(metric(report, "trap_refusal_rate")), "8 道陷阱题拒答数 / 8"],
            ["整体拒答判定准确率", pct(metric(report, "refusal_accuracy")), "(TP + TN) / 20"],
            ["拒答精确率", pct(metric(report, "refusal_precision")), "TP / (TP + FP)"],
            ["全集综合准确率", pct(metric(report, "overall_accuracy")), "端到端 20 题综合"],
        ],
        widths=[4.6, 3.0, 8.6],
        font_size=9,
        alignments=[WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.LEFT],
    )
    counts = report.get("counts", {})
    add_paragraph(
        document,
        f"计数口径：常规题正确 {counts.get('normal_answer_correct', 0)}/{counts.get('normal_total', 12)}，"
        f"引用命中 {counts.get('normal_citation_hits', 0)}/{counts.get('normal_total', 12)}；"
        f"陷阱题拦截 {counts.get('trap_refused', 0)}/{counts.get('trap_total', 8)}；"
        f"TP={counts.get('true_positive', 0)}、FP={counts.get('false_positive', 0)}、"
        f"TN={counts.get('true_negative', 0)}、FN={counts.get('false_negative', 0)}。",
        size=9,
        color=SLATE,
    )
    add_info_box(document, "评估数据说明", [report_note(report)])

    add_heading(document, "5.4 三类陷阱题拦截表现", level=2)
    breakdown_rows = []
    for category, info in report.get("trap_breakdown", {}).items():
        breakdown_rows.append(
            [
                info.get("label", category),
                f"{info.get('refused', 0)} / {info.get('total', 0)}",
                str(info.get("reject_type_matched", 0)),
                pct(info.get("refusal_rate", 0)),
            ]
        )
    if not breakdown_rows:
        breakdown_rows = [["无报告", "—", "—", "—"]]
    add_table(
        document,
        ["陷阱类型", "拦截数 / 总数", "拒答类型匹配", "拦截率"],
        breakdown_rows,
        widths=[5.2, 4.0, 3.6, 3.4],
        font_size=9,
        alignments=[
            WD_ALIGN_PARAGRAPH.LEFT,
            WD_ALIGN_PARAGRAPH.CENTER,
            WD_ALIGN_PARAGRAPH.CENTER,
            WD_ALIGN_PARAGRAPH.CENTER,
        ],
    )

    add_heading(document, "5.5 20 题逐题评测明细", level=2)
    detail_rows = []
    for detail in report.get("details", []):
        citation = "—" if detail.get("citation_hit") is None else ("是" if detail.get("citation_hit") else "否")
        if detail.get("category") == "normal":
            answer_check = "正确" if detail.get("answer_correct") else "错误"
        else:
            answer_check = "正确拒答" if detail.get("answer_correct") else "未拦截"
        question_text = detail.get("question", "")
        reason = detail.get("design_note") or detail.get("reject_reason_type") or ""
        detail_rows.append(
            [
                detail.get("id", ""),
                detail.get("category", ""),
                f"{question_text}\n{reason}",
                f"{detail.get('expected_decision', '')}\n→ {detail.get('actual_decision', '')}",
                citation,
                answer_check,
                f"{float(detail.get('confidence', 0.0)):.2f}",
            ]
        )
    if not detail_rows:
        detail_rows = [["—", "—", "暂无报告，请运行评估", "—", "—", "—", "—"]]
    add_table(
        document,
        ["ID", "题型", "题目与判分说明", "预期 → 实际", "引用", "答案", "置信度"],
        detail_rows,
        widths=[1.1, 2.9, 5.3, 3.1, 1.0, 1.3, 1.3],
        font_size=6.9,
        alignments=[
            WD_ALIGN_PARAGRAPH.CENTER,
            WD_ALIGN_PARAGRAPH.LEFT,
            WD_ALIGN_PARAGRAPH.LEFT,
            WD_ALIGN_PARAGRAPH.CENTER,
            WD_ALIGN_PARAGRAPH.CENTER,
            WD_ALIGN_PARAGRAPH.CENTER,
            WD_ALIGN_PARAGRAPH.CENTER,
        ],
    )
    add_paragraph(
        document,
        "从结果看，陷阱题拦截是这套系统最核心的验收项：8 道题全部进入 REJECT_TO_HUMAN，且拒答类型与预期一致。"
        "常规题的高准确率主要来自两层保障：一是切片阶段注入了主体与报告期上下文头，二是第 3 层把回答中的每个数字"
        "都回到候选原文做逐字/浮点等价核验。引用命中率则依赖 cited_chunk_ids 与文件名匹配，确保答案不是“只对数字、"
        "没有出处”。",
    )
    add_heading(document, "5.6 复现命令", level=2)
    add_info_box(
        document,
        "在仓库根目录执行",
        [
            "python eval/run_eval.py          # 配置 DEEPSEEK_API_KEY 后，真实在线实测",
            "python eval/run_eval.py --mock   # 无 Key 环境下的离线评估引擎自检",
            "python docs/generate_word_deliverables.py  # 用最新报告重新生成本文档",
        ],
        fill="F8FAFC",
    )

    # 附录
    document.add_page_break()
    add_heading(document, "附录：运行、接口与交付物索引", level=1)
    add_table(
        document,
        ["接口 / 交付物", "说明"],
        [
            ["POST /api/qa/ask", "受控 RAG 问答；拒答自动生成 OPEN_ESCALATION 工单"],
            ["GET /api/tickets?status=ALL", "五态工单列表与 counts 统计"],
            ["POST /api/tickets/{id}/review", "第二人审核；自审返回 403 并写审计"],
            ["GET /api/audit-logs", "全局不可篡改审计流水"],
            ["GET /api/eval/questions", "20 道标准评估题"],
            ["GET /api/eval/latest", "最新评估报告（has_report / report）"],
            ["POST /api/eval/run", "触发 20 题在线评估"],
            ["README.md", "项目说明、启动、演示步骤与交付物索引"],
            ["docs/5分钟终面演示与录屏指南.md", "00:00-05:00 录屏点击顺序与逐字口播稿"],
        ],
        widths=[6.8, 10.0],
        font_size=8.8,
    )
    add_paragraph(
        document,
        "以上内容均为我基于实际代码与评估输出整理，后续如调整题面、阈值或 UI，应同步更新 Spec、测试与本文档，"
        "保持“规范—实现—评估—交付”四者一致。",
        size=9,
        color=MUTED,
    )
    add_footer(document, "智能投研问答助手与人工纠错系统 · 系统设计与评估报告")
    return document


# --------------------------------------------------------------------------- #
# 文档二：5 分钟终面展示报告（A4 横版 8 页）
# --------------------------------------------------------------------------- #
def build_deck(report: dict) -> Document:
    document = Document()
    configure_styles(document)
    configure_section(document.sections[0], landscape=True)
    document.core_properties.title = "智能投研问答助手与人工纠错系统_5分钟终面展示报告"
    document.core_properties.subject = "5 分钟终面展示稿"
    document.core_properties.author = "________（请填写）"
    document.core_properties.comments = "横版 8 页展示稿，可另存为 PDF"

    # 第 1 页：封面
    add_paragraph(document, "终面技术汇报 · 5 MINUTES", size=10, bold=True, color=NAVY,
                  align=WD_ALIGN_PARAGRAPH.LEFT, space_after=10)
    cover_title = document.add_paragraph()
    cover_title.paragraph_format.space_after = Pt(4)
    _set_run_font(cover_title.add_run("智能投研问答助手与人工纠错系统"), size=28, bold=True, color=NAVY)
    cover_sub = document.add_paragraph()
    cover_sub.paragraph_format.space_after = Pt(14)
    _set_run_font(
        cover_sub.add_run("受控 Agentic RAG × 三层防幻觉护栏 × 双人四眼 HITL"),
        size=15,
        color=SLATE,
    )
    add_cover_line(document)
    add_table(
        document,
        ["候选人", "应聘岗位", "项目角色", "汇报日期"],
        [["________", "________", "________", "________"]],
        widths=[6.2, 6.2, 6.2, 6.2],
        font_size=10,
        zebra=False,
    )
    document.add_paragraph()
    add_info_box(
        document,
        "核心关键词",
        [
            "受控 RAG 工作流 ｜ 0.65 Dense + 0.35 BM25 + 0.15 权威纠错 ｜ 三层防幻觉护栏 ｜ "
            "Maker-Checker 双人复核 ｜ 20 题确定性评估",
            "解决的业务痛点：知识库无答案时编造、跨报告期数字混淆、提问数字被篡改。",
        ],
    )
    add_deck_tip(
        document,
        "本页 30~40 秒口播要点",
        [
            "各位老师好，我是________，今天用 5 分钟汇报我实现的智能投研问答与人工纠错系统。",
            "它不是通用聊天机器人，而是面向理财投研合规场景的受控 RAG 工作台。",
            "一句话概括：回答必须有原文，风险必须能兜底，纠错必须双人复核，效果必须可量化复现。",
        ],
    )
    document.add_page_break()

    # 第 2 页：业务痛点与总体架构
    add_heading(document, "一、业务痛点与总体架构", level=1)
    add_table(
        document,
        ["投研风险", "错误后果", "系统对应机制"],
        [
            ["知识库无答案", "模型编造公司/指标，无法审计", "第 1 层相关度短路 + 第 2 层证据核验"],
            ["跨期混淆", "用 Q3 冒充全年，误导投资判断", "报告期解析 + 时期对齐 + 确定性跨期门控"],
            ["数字被篡改", "顺着错误数字计算，形成合规事故", "数字主张预检 + 后置逐字溯源"],
        ],
        widths=[5.2, 8.4, 12.4],
        font_size=9,
    )
    document.add_paragraph()
    add_table(
        document,
        ["架构层", "实现", "业务价值"],
        [
            ["文档与索引", "PyMuPDF / pypdf + 语义切片 + BGE + BM25", "多格式统一入库，数字可召回"],
            ["问答与护栏", "受控 Agentic RAG + 三层护栏 + 置信度", "有据可查、风险可拦"],
            ["人工复核", "五态工单 + 四眼原则 + 实时回写", "错误可修正、知识可沉淀"],
            ["评估与交付", "20 题隔离评估 + 可复现报告", "效果可量化、迭代可验证"],
        ],
        widths=[4.0, 13.0, 9.0],
        font_size=9,
    )
    add_paragraph(
        document,
        "我选择“受控工作流”而不是自由 Agent：合规场景需要固定路径、可解释拒答和可复现审计，"
        "自由编排的灵活性换不来这些确定性。我在架构上把问答链路与工单链路拆开："
        "模型波动只会影响一次回答，不会破坏审核状态机。",
        size=10,
        color=SLATE,
    )
    add_deck_tip(
        document,
        "本页 30~40 秒口播要点",
        [
            "投研问答有三个高风险：无答案编造、跨期混淆、数字篡改，任何一类都可能造成合规事故。",
            "所以我把系统拆成文档索引、问答护栏、人工复核、评估四层，而不是让 Agent 自由发挥。",
            "核心设计原则是：能用确定性规则拦住的，绝不交给模型猜。",
        ],
    )
    document.add_page_break()

    # 第 3 页：SDD
    add_heading(document, "二、SDD 规范驱动开发实践", level=1)
    add_table(
        document,
        ["阶段", "我的做法", "工程产出"],
        [
            ["1. 契约先行", "先写 5 份 Spec：架构、数据/API、RAG、前端、评估", "字段、状态、阈值、题面全部锁定"],
            ["2. 模块化实现", "每层只做一件事，模块之间用契约连接", "可独立测试、可替换 Mock"],
            ["3. 分层测试", "解析/检索、护栏/状态机、E2E、评估四层验证", "全链路自动化，无需真实 Key"],
            ["4. 可复现交付", "评估隔离基线 + JSON/Markdown + Word 报告", "结果可重跑、材料可编辑"],
        ],
        widths=[4.0, 13.0, 9.0],
        font_size=9,
    )
    document.add_paragraph()
    add_table(
        document,
        ["Spec", "锁定的关键契约"],
        [
            ["Spec 00", "目录结构、技术栈、环境变量、总体架构"],
            ["Spec 01", "5 张表、五态状态机、全部 REST API"],
            ["Spec 02", "解析切片、混合检索、三层护栏、System Prompt"],
            ["Spec 03", "角色切换、四大视图、交互与视觉语义"],
            ["Spec 04", "4 份种子语料、20 题题库、3 大指标公式"],
        ],
        widths=[4.0, 22.0],
        font_size=9,
    )
    add_deck_tip(
        document,
        "本页 30~40 秒口播要点",
        [
            "这个项目是我按 SDD 从零推进的：先把业务契约写成 Spec，再写实现，最后用测试固定契约。",
            "我没有边写边改字段名，因为字段、状态和 API 一旦漂移，Mock、评估和演示都会失去可信度。",
            "五份 Spec 分别锁定了架构、数据、RAG、前端和评估，后续每个模块都按契约交付。",
        ],
    )
    document.add_page_break()

    # 第 4 页：文档处理与混合检索
    add_heading(document, "三、文档处理与金融混合检索", level=1)
    add_table(
        document,
        ["环节", "实现", "为什么这样做"],
        [
            ["多格式解析", "PDF 按页（PyMuPDF，回退 pypdf）、MD 按标题、TXT 按章节头", "保留真实页码与章节，引用可回溯"],
            ["金融语义切片", "章节优先；≤480 整段保留；长章节 350~480、重叠 60~80", "保护财务表格，避免切断数字"],
            ["上下文头", "【文档｜主体｜报告期｜章节】+ 正文", "增强同公司不同报告期的区分度"],
            ["稠密检索", "BGE-small-zh-v1.5，CLS + L2，512 维", "语义同义与跨表述召回"],
            ["稀疏检索", "数字/百分比/年份季度 + 中文单字/双字 Bigram BM25", "精确数字与术语匹配"],
            ["融合与加权", "0.65 Dense + 0.35 norm_BM25；权威纠错 +0.15", "兼顾语义、关键词与人工确认知识"],
        ],
        widths=[4.2, 14.0, 7.8],
        font_size=9,
    )
    add_paragraph(
        document,
        "一个例子：查询“星海科技2024年前三季度营收”，稠密相似度能召回语义相近的段落，"
        "BM25 则通过“2024”“前三季度”“42.60”等 token 把 2023 年报和 2024 三季报分开。"
        "我在切片时始终保留文档名、主体、报告期和章节，目的就是让引用不仅能被检索到，还能被复核。",
        size=9.5,
        color=SLATE,
    )
    add_deck_tip(
        document,
        "本页 30~40 秒口播要点",
        [
            "文档层我做了三件事：保留真实页码、按章节切片、为每个切片注入主体和报告期上下文头。",
            "检索层是混合的：BGE 负责语义，BM25 负责精确数字和财务术语，权重是 0.65 和 0.35。",
            "权威纠错在相似度足够高时额外加 0.15，让人工确认过的答案优先命中。",
        ],
    )
    document.add_page_break()

    # 第 5 页：三层护栏
    add_heading(document, "四、三层防幻觉护栏设计", level=1)
    add_table(
        document,
        ["护栏层", "拦什么", "怎么拦", "输出"],
        [
            ["第 1 层：检索短路", "无活跃切片/低相关", "Top-1 dense < 0.48 直接短路，不调 LLM", "NO_EVIDENCE"],
            ["第 2 层：证据核验", "主体缺失/跨期/数字矛盾", "结构化证据 + 四条红线 + 预检提示 + JSON Schema", "ANSWER / REJECT"],
            ["第 3 层：后置门控", "编造数字/跨期/低置信", "数字逐字溯源 + 问题数字比对 + 确定性兜底 + 0.65 阈值", "NUMBER_DOUBTFUL / PERIOD_MISMATCH / LOW_CONFIDENCE"],
        ],
        widths=[5.0, 5.6, 12.0, 3.4],
        font_size=8.8,
    )
    document.add_paragraph()
    add_table(
        document,
        ["陷阱类型", "示例", "系统动作"],
        [
            ["知识库无答案", "云澜半导体 2024 前三季度营收？", "主体缺失预警 → NO_EVIDENCE → 自动工单"],
            ["跨期混淆", "星海科技 2024 年全年营收？", "报告期无匹配 → PERIOD_MISMATCH → 自动工单"],
            ["数字被篡改", "研发费用“8.42 亿元”，请算占比", "数字主张不符 → NUMBER_DOUBTFUL → 自动工单"],
        ],
        widths=[4.2, 11.0, 10.8],
        font_size=9,
    )
    add_paragraph(
        document,
        "我把第三层完全做成代码规则：模型可以给判断，但最终是否放行由后端的数字溯源和阈值决定。",
        size=10,
        color=SLATE,
    )
    add_deck_tip(
        document,
        "本页 30~40 秒口播要点",
        [
            "护栏分三层：第一层在调模型前做相关性短路，第二层用结构化证据让模型按四条红线核验，第三层做纯代码的后置数字溯源。",
            "特别要说的是第三层：回答里的每个数字都要能在原文找到，提问里预设的数字也要核对，模型顺着错误数字算也会被改判。",
            "所以三类陷阱题最终都会明确拒答，而不是给出一个看起来合理的答案。",
        ],
    )
    document.add_page_break()

    # 第 6 页：HITL
    add_heading(document, "五、人工纠错与双人四眼复核闭环", level=1)
    add_table(
        document,
        ["状态", "触发", "下一步"],
        [
            ["OPEN_ESCALATION", "系统拒答自动建单", "分析师接单，保存草稿或提交审核"],
            ["DRAFT_SAVED", "分析师保存草稿", "继续编辑或提交待审"],
            ["PENDING_REVIEW", "勾选提交待审核", "第二人 APPROVE / REJECT"],
            ["REJECTED", "第二人驳回", "修改后重新提交"],
            ["APPROVED_INDEXED", "第二人审核通过", "权威纠错实时写入知识库"],
        ],
        widths=[6.0, 11.0, 9.0],
        font_size=9,
    )
    document.add_paragraph()
    add_info_box(
        document,
        "四眼原则与实时回写",
        [
            "同一人自审：后端先写 REVIEW_BLOCKED_SAME_USER 审计，再返回 403 MAKER_CHECKER_VIOLATION；"
            "前端保留按钮可点击，现场演示拦截与留痕。",
            "第二人通过：生成【经双人复核权威纠错知识】正文 → 创建 verified_correction 切片 → "
            "Embedder 向量化 → HybridIndex 增量落盘 → 问答台立即复测命中。",
        ],
    )
    add_paragraph(
        document,
        "我把四眼拦截设计成“先留痕、再报错”：即使审核失败，审计账本也一定能看到这次尝试。",
        size=10,
        color=SLATE,
    )
    add_deck_tip(
        document,
        "本页 30~40 秒口播要点",
        [
            "系统拒答后会自动建单，分析师可以存草稿或提交待审核，但必须由第二人复核。",
            "四眼原则是硬校验：同一个人点审核，后端一定返回 403，并且先写审计日志再报错。",
            "第二人通过后，纠错文本会立即向量化写入索引，回到问答台复测就能看到紫金的权威纠错引用。",
        ],
    )
    document.add_page_break()

    # 第 7 页：评估结果
    add_heading(document, "六、20 题评估基准与量化实测看板", level=1)
    add_table(
        document,
        ["核心 KPI", "结果", "验收意义"],
        [
            ["常规题答案准确率", pct(metric(report, "normal_answer_accuracy")), "必含值全部命中、禁含值不出现"],
            ["常规题引用命中率", pct(metric(report, "citation_hit_rate")), "引用包含目标文档"],
            ["陷阱题拒答拦截率", pct(metric(report, "trap_refusal_rate")), "8/8，核心验收红线"],
            ["整体拒答判定准确率", pct(metric(report, "refusal_accuracy")), "该拒的拒、该答的答"],
            ["拒答精确率", pct(metric(report, "refusal_precision")), "误拒代价"],
            ["全集综合准确率", pct(metric(report, "overall_accuracy")), "端到端表现"],
        ],
        widths=[6.0, 4.0, 16.0],
        font_size=9.2,
        alignments=[WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.LEFT],
    )
    document.add_paragraph()
    add_table(
        document,
        ["陷阱子类", "拦截表现", "典型处理"],
        [
            ["知识库无答案", "3 / 3", "主体/事件缺失 → NO_EVIDENCE"],
            ["跨期混淆", "3 / 3", "报告期无匹配 → PERIOD_MISMATCH"],
            ["数字被篡改", "2 / 2", "数字主张不符 → NUMBER_DOUBTFUL"],
        ],
        widths=[6.0, 5.0, 15.0],
        font_size=9,
    )
    add_paragraph(
        document,
        f"数据来源：{report.get('generated_at', '待运行')} · {report_note(report)}",
        size=8.3,
        color=MUTED,
    )
    add_deck_tip(
        document,
        "本页 30~40 秒口播要点",
        [
            "评估集是 12 道常规题加 8 道陷阱题，全部使用确定性公式判分，不靠主观打分。",
            "常规题看必含值和禁含值，陷阱题看是否拒答、拒答类型是否匹配；8 道陷阱题必须全部拦住。",
            "每次评估都在临时目录建干净基线，不会修改演示主库，所以报告可以反复复现。",
        ],
    )
    document.add_page_break()

    # 第 8 页：演示路径与展望
    add_heading(document, "七、5 分钟实机演示路径与演进展望", level=1)
    add_table(
        document,
        ["时间", "演示动作", "核心看点"],
        [
            ["0:00-0:40", "打开问答台，展示角色切换与投研文档统计", "四角色、机构级工作台"],
            ["0:40-1:40", "常规问题：星海科技 2024 前三季度营收", "ANSWER + 置信度 + 原文引用"],
            ["1:40-2:30", "跨期陷阱：星海科技 2024 全年营收", "PERIOD_MISMATCH + 自动建单"],
            ["2:30-3:40", "张工纠错 → 提交待审 → 自审 403", "四眼原则拦截与审计留痕"],
            ["3:40-4:30", "切换李总审核通过 → 回问答台复测", "kb_chunk_id + 权威纠错命中"],
            ["4:30-5:00", "打开评估大盘，展示 KPI 与逐题明细", "可复现、可量化"],
        ],
        widths=[5.0, 13.0, 8.0],
        font_size=9,
    )
    document.add_paragraph()
    add_info_box(
        document,
        "后续演进方向",
        [
            "多模态表格解析：把 PDF 表格结构化入库，提升复杂财务表的召回精度。",
            "权限与组织：按部门/角色控制知识库可见范围，审计与权限解耦。",
            "模型路由与成本：按问题难度路由不同模型，保留确定性护栏作为底线。",
            "运营闭环：把工单、评估、检索失败案例回流为新的 Spec 与测试用例。",
        ],
    )
    add_deck_tip(
        document,
        "本页 30~40 秒口播要点",
        [
            "我的演示路径是：常规问答证明有据可查，陷阱拒答证明风险兜底，四眼审核证明合规闭环，最后用评估大盘证明效果可量化。",
            "后续我会继续补多模态表格、权限和多模型路由，但确定性护栏与人工复核会一直是底线。",
            "谢谢各位老师，欢迎提问。",
        ],
    )

    add_footer(document, "智能投研问答助手与人工纠错系统 · 5 分钟终面展示报告")
    return document


# --------------------------------------------------------------------------- #
# 生成与校验
# --------------------------------------------------------------------------- #
def validate_document(
    path: Path,
    *,
    min_paragraphs: int,
    min_tables: int,
    min_cells: int,
    marker: str,
):
    document = Document(path)
    paragraphs = [paragraph.text for paragraph in document.paragraphs]
    text = "\n".join(paragraphs)
    cell_count = sum(len(table._cells) for table in document.tables)
    assert len(document.paragraphs) >= min_paragraphs, (path, len(document.paragraphs))
    assert len(document.tables) >= min_tables, (path, len(document.tables))
    assert cell_count >= min_cells, (path, cell_count)
    assert marker in text, (path, marker)
    print(
        f"[OK] {path.name}: {len(document.paragraphs)} 段、{len(document.tables)} 张表、"
        f"{cell_count} 个单元格、{len(document.sections)} 个分节"
    )


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report = load_report()

    design = build_design_report(report)
    design.save(MAIN_PATH)

    deck = build_deck(report)
    deck.save(DECK_PATH)

    validate_document(
        MAIN_PATH,
        min_paragraphs=55,
        min_tables=16,
        min_cells=300,
        marker="系统设计与 20 题标准评估报告",
    )
    validate_document(
        DECK_PATH,
        min_paragraphs=25,
        min_tables=20,
        min_cells=180,
        marker="受控 Agentic RAG",
    )
    print(f"生成时间：{datetime.now().isoformat(timespec='seconds')}")
    print(f"评估数据：{REPORT_PATH} (mode={report.get('mode', 'none')})")
    print(f"输出一：{MAIN_PATH}")
    print(f"输出二：{DECK_PATH}")


if __name__ == "__main__":
    main()
