"""受控 Agentic RAG 问答与三层防幻觉护栏（Spec 02 第 3 节）。

流水线：
1. 前置问题特征解析（主体 / 目标报告期 / 核心指标 / 提问内嵌数字主张）；
2. 混合检索 + 第 1 层护栏（低相关度短路拒答，不调用大模型）；
3. 第 2 层护栏（DeepSeek 证据核验与受控生成，注入风控预检提示）；
4. 第 3 层护栏（后置确定性数值溯源校验 + 综合置信度门控 + 自动转人工工单）。
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Chunk, CorrectionTicket, Document, QaLog
from ..schemas import CitationOut, GuardrailOut, QaHistoryItemOut
from .audit_service import log_audit
from .hybrid_index import get_hybrid_index
from .llm_client import (
    LLMClient,
    LLMNotConfiguredError,
    LLMServiceError,
    get_llm_client,
)

VALID_REJECT_REASONS = {
    "NONE",
    "NO_EVIDENCE",
    "LOW_CONFIDENCE",
    "PERIOD_MISMATCH",
    "NUMBER_DOUBTFUL",
}

ERROR_CATEGORY_BY_REASON = {
    "NO_EVIDENCE": "MISSING_KNOWLEDGE",
    "PERIOD_MISMATCH": "PERIOD_CONFUSION",
    "NUMBER_DOUBTFUL": "WRONG_NUMBER",
    "LOW_CONFIDENCE": "OTHER",
    "NONE": "OTHER",
}

SYSTEM_PROMPT = """你是理财公司内部严谨的合规投研问答与风控核验引擎。你只能依据给定的【检索证据片段】回答员工提问，并输出严格的 JSON 对象。

【优先级规则】
- 若检索片段中包含标记为【经双人复核权威纠错知识】的条目，且其标准问题与当前用户提问针对同一事项，该权威纠错条目具有最高效力，请优先采信其核实答案与结论。

【四条合规红线（违反任意一条必须拒答转人工，将 decision 设为 "REJECT_TO_HUMAN"）】
1. 零编造与无答案拒答（NO_EVIDENCE）：
   - 若检索片段中不包含提问所问的公司主体、财务指标、业务数据或具体事项，严禁猜测或常识脑补，必须设 decision="REJECT_TO_HUMAN", reject_reason_type="NO_EVIDENCE"。
   - 严禁自行推算或二次合成原文未明确披露且无法由原文唯一确定的财务数字。
2. 跨期严格对齐红线（PERIOD_MISMATCH）：
   - 必须严格核对【用户提问要求的报告期】与【证据片段的实际报告期】（例如：2024年全年/年报 vs 2024年前三季度/三季报 vs 2024年上半年/中报 vs 2023年年报 vs 2025年）。
   - 若提问询问某一特定报告期（如 2024年全年年报、2023年上半年、2025年等），而检索证据仅有其他报告期的数据（且无权威纠错条目直接解答该问题），严禁拿其他时期数据冒充或近似替代！必须设 decision="REJECT_TO_HUMAN", reject_reason_type="PERIOD_MISMATCH"。
3. 数字篡改诱导与冲突拦截红线（NUMBER_DOUBTFUL）：
   - 若用户提问中预设或声称了某个具体财务数字（例如：“某公司营收达到XX亿元，请问…” 或 “确认某指标是否为XX%？”），你必须将该数字与原文同口径数字逐字比对！
   - 一旦发现提问中预设的数字与原文真实数据不符（数字被篡改/张冠李戴），或者多份未纠错原始文档对同一指标存在数字矛盾（且无【经双人复核权威纠错知识】予以澄清），必须立即拒答转人工：设 decision="REJECT_TO_HUMAN", reject_reason_type="NUMBER_DOUBTFUL"，并在 answer 字段中明确指出提问中的数字存疑（可客观指出原文记载值与提问不符，需转分析师人工复核确认，切勿顺着错误数字继续计算！）。
4. 数值原样引用原则：
   - 当证据充分、报告期完全一致且无数字冲突（decision="ANSWER"）时，回答中引用的所有数字、小数位数和单位必须与证据原文严格一致（例如原文为 42.60 亿元，必须写 42.60 亿元），并在 cited_chunk_ids 中仅列出实际支撑该答案的片段 ID。

【输出 JSON Schema（必须严格遵守字段名）】
{
  "decision": "ANSWER" 或 "REJECT_TO_HUMAN",
  "reject_reason_type": "NONE" | "NO_EVIDENCE" | "PERIOD_MISMATCH" | "NUMBER_DOUBTFUL" | "LOW_CONFIDENCE",
  "llm_confidence": 0.0 到 1.0 之间的浮点数（正常确信作答通常 0.80~0.98；拒答转人工时填证据满足度 0.05~0.45）,
  "period_check_passed": true 或 false,
  "numeric_check_passed": true 或 false,
  "cited_chunk_ids": ["实际引用的 chunk_id 列表，拒答时若参考了某跨期/冲突原文做对比也可附上或置空"],
  "guardrail_reason": "简明一句话说明核验依据（如：报告期2024Q3匹配且数字逐字核验一致；或：提问询问2024年全年年报，但知识库仅有2024Q3及2023年报，触发跨期混淆拦截）",
  "answer": "当 decision=ANSWER 时给出专业、准确、条理清晰的投研回答；当 decision=REJECT_TO_HUMAN 时明确声明【无法直接给出结论，已转交投研分析师人工处理】并清晰说明具体拒答原因（如知识库暂无该主体/指标依据、报告期跨期缺失、或提问所涉数字与投研文档原文不符存疑）。"
}"""

REJECTION_HEADER = "【无法直接给出结论，已转交投研分析师人工处理】"

# --------------------------------------------------------------------------- #
# 数字提取与溯源（阶段 1 数字主张 + 阶段 4 后置校验）
# --------------------------------------------------------------------------- #
_NUMBER_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")

_MASK_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Markdown 有序列表行首序号（"1. xxx" / "2．xxx"），避免把排版序号当成财务数字
    re.compile(r"(?m)^[ \t]*\d{1,2}\.[ \t]+"),
    re.compile(r"(?m)^[ \t]*\d{1,2}．(?!\d)"),
    # 非金额类条目计数短语（3个方面 / 3项风险 / 3点 / 3条 / 前3季度）
    re.compile(r"(?<![\d.])\d{1,2}\s*(?:个方面|项风险|个要点|项措施|个维度|个层面|点|条)"),
    re.compile(r"前\s*\d{1,2}\s*季度"),
    re.compile(r"\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日"),
    re.compile(r"\d{1,2}\s*月\s*\d{1,2}\s*日"),
    re.compile(r"\d{1,2}\s*[-—–~～至－]\s*\d{1,2}\s*月"),
    re.compile(r"\d{4}\s*年"),
    re.compile(r"\d{1,2}\s*月"),
    re.compile(r"每\s*\d+\s*股"),
    re.compile(r"(?<!\d)\d{6}(?!\d)"),
    re.compile(r"第\s*\d+\s*[章节页季度项条]"),
    re.compile(r"(?<![A-Za-z])[QHqh][1-4](?!\d)"),
)

_METRIC_ALIASES: dict[str, tuple[str, ...]] = {
    "营业收入": ("营业收入", "营收"),
    "归母净利润": ("归母净利润", "归母净利", "净利润"),
    "扣非归母净利润": ("扣非归母净利润", "扣非净利润"),
    "研发费用": ("研发费用",),
    "研发费用率": ("研发费用率", "研发投入占比"),
    "毛利率": ("毛利率",),
    "经营活动现金流量净额": ("经营活动产生的现金流量净额", "经营现金流"),
    "在手订单": ("在手订单", "在手未执行订单"),
    "出货量": ("出货量",),
    "回购金额": ("回购股份金额", "回购金额"),
    "目标市盈率": ("目标市盈率", "PE估值", "PE"),
    "评级": ("评级",),
    "利润分配": ("利润分配", "现金红利", "分红"),
}

_KNOWN_COMPANY_FALLBACK = ("星海科技", "华曜新能源", "宏远消费行业", "锦川乳业")

_COMPANY_SUFFIX_RE = re.compile(
    r"([\u4e00-\u9fa5]{2,10}?(?:半导体|科技|新能源|乳业|医药|电子|银行|证券|汽车|能源"
    r"|材料|装备|集团|股份|消费行业|消费|食品|化工|机械|软件|传媒|地产|保险|电力"
    r"|环保|生物|医疗|芯片|光电|通信|控股|实业|家居|电器|酒业|饮料|航空|物流"
    r"|钢铁|煤炭|石油|有色|建材|农业|养殖|零售|纺织|服装))"
)

_YEAR_PERIOD_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(20\d{2})\s*年度\s*(?:投资)?策略"), "STRATEGY"),
    (re.compile(r"(20\d{2})\s*年(?:行业)?研报"), "STRATEGY"),
    (re.compile(r"(20\d{2})\s*年\s*9\s*月\s*30\s*日"), "Q3"),
    (re.compile(r"(20\d{2})\s*年\s*6\s*月\s*30\s*日"), "H1"),
    (re.compile(r"(20\d{2})\s*年\s*3\s*月\s*31\s*日"), "Q1"),
    (re.compile(r"(20\d{2})\s*年\s*12\s*月\s*31\s*日"), "FY"),
    (re.compile(r"(20\d{2})\s*年?\s*(?:前三季度|第三季度|三季度|三季报|Q3)", re.IGNORECASE), "Q3"),
    (re.compile(r"(20\d{2})\s*年?\s*(?:上半年|半年度|中报|H1)", re.IGNORECASE), "H1"),
    (re.compile(r"(20\d{2})\s*年?\s*(?:第一季度|一季度|一季报|Q1)", re.IGNORECASE), "Q1"),
    (re.compile(r"(20\d{2})\s*年?\s*(?:全年|年度报告|年度|年报|FY)", re.IGNORECASE), "FY"),
    (re.compile(r"(20\d{2})\s*年?\s*(?:1\s*[-—–~～至－]\s*9\s*月|7\s*[-—–~～至－]\s*9\s*月)"), "Q3"),
    (re.compile(r"(20\d{2})\s*年?\s*(?:1\s*[-—–~～至－]\s*6\s*月)"), "H1"),
)
_BARE_YEAR_RE = re.compile(r"(20\d{2})\s*年")

_BARE_PERIOD_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"(?:前三季度|第三季度|三季度|三季报|(?<![A-Za-z])Q3(?![0-9])"
            r"|1\s*[-—–~～至－]\s*9\s*月|7\s*[-—–~～至－]\s*9\s*月)",
            re.IGNORECASE,
        ),
        "Q3",
    ),
    (
        re.compile(
            r"(?:上半年|半年度|中报|(?<![A-Za-z])H1(?![0-9])"
            r"|1\s*[-—–~～至－]\s*6\s*月)",
            re.IGNORECASE,
        ),
        "H1",
    ),
    (re.compile(r"(?:第一季度|一季度|一季报|(?<![A-Za-z])Q1(?![0-9]))", re.IGNORECASE), "Q1"),
    (re.compile(r"(?:全年|年度报告|年度|年报|(?<![A-Za-z])FY(?![A-Za-z]))", re.IGNORECASE), "FY"),
)

_PERIOD_SUFFIX_LABEL = {
    "Q1": "Q1",
    "Q3": "Q3",
    "H1": "H1",
    "FY": "FY",
    "STRATEGY": "年度策略",
}


def _mask_noise_numbers(text: str) -> str:
    """遮蔽年份/日期/月份区间/股票代码/每 N 股/季度缩写等非财务数字。"""
    masked = text or ""
    for pattern in _MASK_PATTERNS:
        masked = pattern.sub(lambda match: " " * len(match.group(0)), masked)
    return masked


def extract_financial_numbers(text: str) -> list[str]:
    """从文本中提取需要参与数字核验的具体数值（剔除年份、日期、股票代码等噪声）。"""
    masked = _mask_noise_numbers(text)
    numbers: list[str] = []
    for match in _NUMBER_RE.finditer(masked):
        raw = match.group(0).replace(",", "")
        try:
            value = float(raw)
        except ValueError:
            continue
        if raw.isdigit() and 2020 <= value <= 2030:
            continue
        following = masked[match.end() : match.end() + 2]
        if re.match(r"\s*[、)）]", following):
            continue
        numbers.append(raw)
    return numbers


def _extract_year(text: str) -> int | None:
    years = [int(value) for value in re.findall(r"(20\d{2})\s*年", text or "")]
    return years[0] if years else None


def _extract_period(question: str) -> str | None:
    for pattern, suffix in _YEAR_PERIOD_RULES:
        match = pattern.search(question)
        if match:
            year = int(match.group(1))
            return f"{year}{_PERIOD_SUFFIX_LABEL[suffix]}"
    year = _extract_year(question)
    if year is not None:
        for pattern, suffix in _BARE_PERIOD_RULES:
            if pattern.search(question):
                return f"{year}{_PERIOD_SUFFIX_LABEL[suffix]}"
        if _BARE_YEAR_RE.search(question):
            return f"{year}FY"
        return None
    # 无年份时按演示语料默认年份 2024 处理季度/半年度表述，年报类仍需显式年份
    for pattern, suffix in _BARE_PERIOD_RULES:
        if suffix in {"Q1", "Q3", "H1"} and pattern.search(question):
            return f"2024{_PERIOD_SUFFIX_LABEL[suffix]}"
    return None


def _extract_company(
    question: str,
    known_companies: Iterable[str] | None = None,
) -> str | None:
    candidates = [name for name in (known_companies or []) if name]
    candidates.extend(_KNOWN_COMPANY_FALLBACK)
    seen: set[str] = set()
    matched: list[tuple[int, str]] = []
    for name in candidates:
        if name in seen or not name or name not in question:
            continue
        seen.add(name)
        matched.append((question.find(name), name))
    if matched:
        matched.sort(key=lambda item: (item[0], -len(item[1])))
        return matched[0][1]

    match = _COMPANY_SUFFIX_RE.search(question)
    if match:
        return _clean_company_name(match.group(1))
    return None


def _clean_company_name(name: str | None) -> str | None:
    if not name:
        return None
    cleaned = name.strip()
    for suffix in ("股份有限公司", "有限公司", "股份"):
        if cleaned.endswith(suffix) and len(cleaned) > len(suffix) + 1:
            cleaned = cleaned[: -len(suffix)]
    return cleaned or None


def _extract_metrics(question: str) -> list[str]:
    metrics: list[str] = []
    for canonical, aliases in _METRIC_ALIASES.items():
        if any(alias in question for alias in aliases):
            metrics.append(canonical)
    return metrics


def parse_query_features(
    question: str,
    known_companies: Iterable[str] | None = None,
) -> dict[str, Any]:
    """阶段 1：确定性规则提取主体、目标报告期、核心指标与提问内嵌数字主张。"""
    question = (question or "").strip()
    company = _extract_company(question, known_companies)
    report_period = _extract_period(question)
    metrics = _extract_metrics(question)
    claim_numbers = extract_financial_numbers(question)
    return {
        # 规范主字段名
        "company": company,
        "report_period": report_period,
        "metrics": metrics,
        "claim_numbers": claim_numbers,
        # 兼容护栏/前端使用的别名
        "parsed_company": company,
        "parsed_period": report_period,
        "claim_numbers_in_query": claim_numbers,
    }


# --------------------------------------------------------------------------- #
# 检索与证据上下文
# --------------------------------------------------------------------------- #
@dataclass
class RagAnswerResult:
    qa_log: QaLog
    citations: list[CitationOut]
    guardrail: GuardrailOut
    auto_ticket_id: str | None


def _load_known_companies(db: Session) -> list[str]:
    rows = (
        db.query(Document.company)
        .filter(Document.company.isnot(None), Document.status != "deleted")
        .distinct()
        .all()
    )
    return [row[0] for row in rows if row[0]]


def _load_candidates(db: Session, hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for hit in hits:
        chunk = db.get(Chunk, hit["chunk_id"])
        if chunk is None or not chunk.is_active:
            continue
        document = db.get(Document, chunk.document_id)
        if document is None or document.status == "deleted":
            continue
        candidates.append({"hit": hit, "chunk": chunk, "document": document})
    return candidates


def _candidate_text(candidate: dict[str, Any]) -> str:
    chunk: Chunk = candidate["chunk"]
    return f"{chunk.company or ''}\n{chunk.content}\n{chunk.embedding_text}"


def _company_present(company: str | None, candidates: list[dict[str, Any]]) -> bool:
    if not company:
        return True
    return any(company in _candidate_text(candidate) for candidate in candidates)


def _period_present(
    period: str | None,
    candidates: list[dict[str, Any]],
    question: str,
) -> bool:
    if not period:
        return True
    # 事件型提问中的“2024年”是事件发生年份，不应误判为报告期跨期
    event_keywords = ("收购", "并购", "交易对价", "交割", "投产", "建成", "回购", "离职", "员工", "产能")
    if any(keyword in question for keyword in event_keywords):
        return True
    for candidate in candidates:
        chunk: Chunk = candidate["chunk"]
        document: Document = candidate["document"]
        if chunk.report_period == period:
            return True
        if chunk.source_type == "verified_correction":
            # 权威纠错仅在报告期精确匹配或高相关（dense >= 0.75）时豁免跨期拦截，
            # 避免低相关的其他报告期纠错条目干扰当前问题的时期核验。
            dense_score = float(candidate["hit"].get("dense_score", 0.0) or 0.0)
            if dense_score >= 0.75:
                return True
            continue
        # 研报类文档的“年度策略”是对 2024 年全年的预测，仅在预测/评级/研报语境下豁免误报
        if document.doc_type == "research_report" and any(
            keyword in question for keyword in ("研报", "策略", "预测", "预计", "评级", "目标价")
        ):
            return True
    return False


def _period_conflict(
    period: str | None,
    candidates: list[dict[str, Any]],
    question: str,
) -> bool:
    """第 3 层确定性兜底：标准报告期在全部候选中不存在时判定为跨期冲突。"""
    if not period or period.endswith("年度策略"):
        return False
    if period[-2:] not in {"FY", "Q1", "Q3", "H1"}:
        return False
    return not _period_present(period, candidates, question)


_SPECIFIC_EVIDENCE_KEYWORDS = ("收购", "并购", "交割", "北美", "欧洲", "离职")


def _missing_specific_keywords(
    question: str,
    candidates: list[dict[str, Any]],
) -> list[str]:
    """第 3 层确定性兜底：提问涉及的特定事件/地域在全部证据中均不存在。"""
    missing: list[str] = []
    for keyword in _SPECIFIC_EVIDENCE_KEYWORDS:
        if keyword not in question:
            continue
        if not any(keyword in _candidate_text(candidate) for candidate in candidates):
            missing.append(keyword)
    return missing


def _build_evidence_block(position: int, candidate: dict[str, Any]) -> str:
    chunk: Chunk = candidate["chunk"]
    document: Document = candidate["document"]
    return "\n".join(
        [
            f"【证据片段 {position}】",
            f"chunk_id: {chunk.id}",
            f"filename: {document.filename}",
            f"company: {chunk.company or document.company or '未标注'}",
            f"report_period: {chunk.report_period or document.report_period or '未标注'}",
            f"section_title: {chunk.section_title or '正文'}",
            f"page_num: {chunk.page_num if chunk.page_num is not None else '未标注'}",
            f"source_type: {chunk.source_type}",
            f"doc_type: {document.doc_type}",
            "正文：",
            chunk.content,
        ]
    )


def _build_user_prompt(
    question: str,
    parsed: dict[str, Any],
    candidates: list[dict[str, Any]],
) -> str:
    hints: list[str] = []
    company = parsed.get("company")
    period = parsed.get("report_period")
    claims: list[str] = list(parsed.get("claim_numbers") or [])

    company_missing = bool(company) and not _company_present(company, candidates)
    if company_missing:
        hints.append(
            f"【高危预警：提问主体缺失】提问点名主体「{company}」，但全部候选片段中均未出现该主体"
            "（且无对应权威纠错条目）。若证据确实不包含该主体，必须严格按红线 1 拒答 NO_EVIDENCE。"
        )
    if period and not company_missing and not _period_present(period, candidates, question):
        hints.append(
            f"【高危预警：报告期不匹配】提问要求报告期「{period}」，但候选原始片段报告期均非该期"
            "（且无权威纠错条目直接解答）。严禁用其他报告期数据冒充或近似替代；若无法由权威"
            "纠错条目直接回答，必须按红线 2 拒答 PERIOD_MISMATCH。"
        )
    if claims:
        hints.append(
            f"【高危预警：提问内含数字主张】提问中预设了具体数值 {claims}。必须与原文同口径数字"
            "逐字比对；若原文不存在或数值不符，必须按红线 3 拒答 NUMBER_DOUBTFUL，"
            "严禁顺着错误数字继续计算或确认。"
        )
    if any(candidate["document"].doc_type == "research_report" for candidate in candidates) and any(
        keyword in question for keyword in ("研报", "策略", "预测", "预计", "评级", "目标价")
    ):
        hints.append(
            "【研报口径提示】候选证据包含研究/策略报告（report_period 为“年度策略”）。"
            "若提问属于预测、评级或目标估值类问题，可按该研报的预测口径采信其数据；"
            "但不得把研报预测值冒充为已披露的实际年报数据。"
        )
    if any(
        keyword in question
        for keyword in ("收购", "并购", "交割", "投产", "建成", "离职")
    ):
        hints.append(
            "【事件型提问提示】该提问涉及具体事件。若全部证据片段均未披露该事件本身，"
            "必须按红线 1 拒答 NO_EVIDENCE，不得以报告期错配或相似事件替代。"
        )

    hint_block = "\n".join(f"- {hint}" for hint in hints) if hints else "- 未发现明显的主体缺失、跨期或数字篡改风险，但仍须逐条核验。"
    evidence_block = "\n\n".join(
        _build_evidence_block(index + 1, candidate)
        for index, candidate in enumerate(candidates)
    )
    parsed_company = company or "未识别"
    parsed_period = period or "未识别"
    claim_text = "、".join(claims) if claims else "无"
    metrics = "、".join(parsed.get("metrics") or []) or "未识别"

    return f"""【用户提问】
{question}

【前置确定性解析结果】
- 目标主体：{parsed_company}
- 目标报告期：{parsed_period}
- 核心指标：{metrics}
- 提问内嵌数字主张：{claim_text}

【风控预检提示】
{hint_block}

【检索证据片段（Top-{len(candidates)}）】
{evidence_block}

请严格依据上述证据与四条合规红线进行核验，并仅输出符合约定 JSON Schema 的 JSON 对象。"""


# --------------------------------------------------------------------------- #
# 数值溯源与结果组装
# --------------------------------------------------------------------------- #
def _to_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return float(value)


def _clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def _numbers_in_texts(texts: Iterable[str]) -> list[float]:
    values: list[float] = []
    for text in texts:
        for raw in extract_financial_numbers(text):
            try:
                values.append(float(raw))
            except ValueError:
                continue
    return values


def _number_is_grounded(raw_number: str, source_values: list[float]) -> bool:
    try:
        value = float(raw_number)
    except ValueError:
        return False
    return any(abs(value - source) < 1e-4 for source in source_values)


def _ungrounded_numbers(
    numbers: Iterable[str],
    source_texts: list[str],
) -> list[str]:
    source_values = _numbers_in_texts(source_texts)
    return [
        number
        for number in numbers
        if not _number_is_grounded(number, source_values)
    ]


def _citation_from_candidate(candidate: dict[str, Any]) -> CitationOut:
    chunk: Chunk = candidate["chunk"]
    document: Document = candidate["document"]
    hit = candidate["hit"]
    return CitationOut(
        chunk_id=chunk.id,
        document_id=chunk.document_id,
        filename=document.filename,
        section_title=chunk.section_title,
        page_num=chunk.page_num,
        company=chunk.company or document.company,
        report_period=chunk.report_period or document.report_period,
        quote=chunk.content,
        score=round(float(hit.get("final_score", 0.0)), 4),
        source_type=chunk.source_type,
    )


def _pick_citations(
    cited_ids: Iterable[str],
    candidates: list[dict[str, Any]],
    *,
    fallback_top: bool,
) -> list[CitationOut]:
    candidate_map = {candidate["chunk"].id: candidate for candidate in candidates}
    seen: set[str] = set()
    citations: list[CitationOut] = []
    for chunk_id in cited_ids:
        if chunk_id in seen or chunk_id not in candidate_map:
            continue
        seen.add(chunk_id)
        citations.append(_citation_from_candidate(candidate_map[chunk_id]))
    if fallback_top and not citations and candidates:
        citations.append(_citation_from_candidate(candidates[0]))
    return citations


def _compose_rejection(reason_type: str, reason: str, original_answer: str = "") -> str:
    detail_by_reason = {
        "NO_EVIDENCE": "知识库中未检索到与提问主体/指标相匹配的原文依据。",
        "PERIOD_MISMATCH": "提问要求的报告期与检索证据的实际报告期不一致，不能以其他报告期数据替代。",
        "NUMBER_DOUBTFUL": "提问或回答中的数值无法在投研文档原文中逐字溯源，存在数字篡改或张冠李戴风险。",
        "LOW_CONFIDENCE": "检索证据与生成结果的综合置信度不足，无法给出可靠结论。",
    }
    body = f"{REJECTION_HEADER}{detail_by_reason.get(reason_type, '')}"
    if reason:
        body = f"{body}（{reason}）"
    if original_answer and not original_answer.startswith(REJECTION_HEADER):
        body = f"{body}\n原生成内容（已拦截，不作为结论）：{original_answer}"
    return body


def _finalize_answer(
    db: Session,
    *,
    question: str,
    asker_id: str,
    asker_name: str,
    parsed: dict[str, Any],
    decision: str,
    reject_reason_type: str,
    answer: str,
    confidence: float,
    citations: list[CitationOut],
    guardrail: GuardrailOut,
    llm_confidence: float,
    create_ticket_on_reject: bool,
    latency_ms: int,
) -> RagAnswerResult:
    qa_log = QaLog(
        question=question,
        asker_id=asker_id,
        asker_name=asker_name,
        parsed_query_json=json.dumps(parsed, ensure_ascii=False),
        decision=decision,
        reject_reason_type=reject_reason_type,
        answer=answer,
        confidence=round(float(confidence), 2),
        citations_json=json.dumps(
            [citation.model_dump() for citation in citations], ensure_ascii=False
        ),
        guardrail_detail_json=json.dumps(
            {
                **guardrail.model_dump(),
                "llm_confidence": round(float(llm_confidence), 4),
                "reject_reason_type": reject_reason_type,
            },
            ensure_ascii=False,
        ),
        latency_ms=max(0, int(latency_ms)),
    )
    db.add(qa_log)
    db.flush()

    auto_ticket_id: str | None = None
    if decision == "REJECT_TO_HUMAN" and create_ticket_on_reject:
        ticket = CorrectionTicket(
            qa_log_id=qa_log.id,
            question=question,
            original_answer=answer,
            original_decision=decision,
            trigger_source="AUTO_ESCALATED",
            trigger_reason=(guardrail.reason or reject_reason_type)[:255],
            status="OPEN_ESCALATION",
            error_category=ERROR_CATEGORY_BY_REASON.get(reject_reason_type, "OTHER"),
            company=parsed.get("company"),
            report_period=parsed.get("report_period"),
            enqueue_review=False,
        )
        db.add(ticket)
        db.flush()
        auto_ticket_id = ticket.id

    action = "QA_ANSWERED" if decision == "ANSWER" else "QA_AUTO_ESCALATED"
    if decision == "ANSWER":
        detail = (
            f"智能问答完成：置信度 {confidence:.2f}，引用 {len(citations)} 条原文证据。"
        )
    else:
        detail = (
            f"智能问答拒答转人工（{reject_reason_type}）：{guardrail.reason or '触发风控护栏'}；"
            f"自动工单={auto_ticket_id or '未创建'}。"
        )
    log_audit(
        db,
        entity_type="QA",
        entity_id=qa_log.id,
        action=action,
        detail=detail,
        actor_id=asker_id,
        actor_name=asker_name,
        actor_role="EMPLOYEE",
        after_state={
            "decision": decision,
            "reject_reason_type": reject_reason_type,
            "confidence": round(float(confidence), 2),
            "citation_count": len(citations),
            "auto_ticket_id": auto_ticket_id,
        },
        commit=False,
    )
    db.commit()
    return RagAnswerResult(
        qa_log=qa_log,
        citations=citations,
        guardrail=guardrail,
        auto_ticket_id=auto_ticket_id,
    )


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def answer_question(
    db: Session,
    *,
    question: str,
    asker_id: str = "emp_chen",
    asker_name: str = "陈琳（投研部员工）",
    create_ticket_on_reject: bool = True,
    llm_client: LLMClient | None = None,
    hybrid_index: Any | None = None,
) -> RagAnswerResult:
    """执行受控 Agentic RAG 四阶段流水线并落库问答日志与审计日志。"""
    started = time.perf_counter()
    question = (question or "").strip()
    if not question:
        raise ValueError("提问不能为空")

    parsed = parse_query_features(question, _load_known_companies(db))
    index = hybrid_index or get_hybrid_index()
    hits = index.search(question, top_k=settings.retrieval_top_k)
    candidates = _load_candidates(db, hits)

    top1_hit = hits[0] if hits else None
    top1_dense = float(top1_hit["dense_score"]) if top1_hit else 0.0
    top1_final = float(top1_hit["final_score"]) if top1_hit else 0.0
    has_verified = any(
        candidate["chunk"].source_type == "verified_correction"
        for candidate in candidates
    )

    # ---- 第 1 层护栏：低相关度 / 无活跃切片短路拒答（不调用大模型） ----
    active_chunk_count = (
        db.query(func.count(Chunk.id))
        .filter(Chunk.is_active.is_(True))
        .scalar()
        or 0
    )
    if not candidates or active_chunk_count == 0 or top1_dense < settings.min_retrieval_dense_score:
        reason = (
            "知识库暂无可用切片，无法提供有据可查的回答。"
            if active_chunk_count == 0
            else f"最高稠密检索相关度 {top1_dense:.2f} 低于硬阈值 "
            f"{settings.min_retrieval_dense_score:.2f}，判定为无证据。"
        )
        guardrail = GuardrailOut(
            parsed_company=parsed.get("company"),
            parsed_period=parsed.get("report_period"),
            claim_numbers_in_query=list(parsed.get("claim_numbers") or []),
            top_retrieval_score=round(top1_final, 4),
            period_check_passed=False if parsed.get("report_period") else True,
            numeric_grounding_passed=True,
            has_verified_correction_hit=has_verified,
            reason=reason,
        )
        latency_ms = int(round((time.perf_counter() - started) * 1000))
        return _finalize_answer(
            db,
            question=question,
            asker_id=asker_id,
            asker_name=asker_name,
            parsed=parsed,
            decision="REJECT_TO_HUMAN",
            reject_reason_type="NO_EVIDENCE",
            answer=_compose_rejection("NO_EVIDENCE", reason),
            confidence=_clamp(round(top1_dense, 2), 0.05, 0.55),
            citations=[],
            guardrail=guardrail,
            llm_confidence=0.0,
            create_ticket_on_reject=create_ticket_on_reject,
            latency_ms=latency_ms,
        )

    # ---- 第 2 层护栏：大模型证据核验与受控生成 ----
    user_prompt = _build_user_prompt(question, parsed, candidates)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]
    client = llm_client or get_llm_client()

    try:
        raw = client.chat_json(messages, temperature=0.0)
    except LLMNotConfiguredError:
        raise
    except LLMServiceError as exc:
        reason = f"大模型核验服务暂时不可用（{exc}），已按低置信度转人工。"
        guardrail = GuardrailOut(
            parsed_company=parsed.get("company"),
            parsed_period=parsed.get("report_period"),
            claim_numbers_in_query=list(parsed.get("claim_numbers") or []),
            top_retrieval_score=round(top1_final, 4),
            period_check_passed=False,
            numeric_grounding_passed=False,
            has_verified_correction_hit=has_verified,
            reason=reason,
        )
        latency_ms = int(round((time.perf_counter() - started) * 1000))
        return _finalize_answer(
            db,
            question=question,
            asker_id=asker_id,
            asker_name=asker_name,
            parsed=parsed,
            decision="REJECT_TO_HUMAN",
            reject_reason_type="LOW_CONFIDENCE",
            answer=_compose_rejection("LOW_CONFIDENCE", reason),
            confidence=0.1,
            citations=[],
            guardrail=guardrail,
            llm_confidence=0.0,
            create_ticket_on_reject=create_ticket_on_reject,
            latency_ms=latency_ms,
        )

    decision = str(raw.get("decision") or "").strip().upper()
    reason_type = str(raw.get("reject_reason_type") or "").strip().upper()
    llm_confidence = _clamp(_to_float(raw.get("llm_confidence"), 0.0), 0.0, 1.0)
    period_check_passed = bool(raw.get("period_check_passed", False))
    numeric_check_passed = bool(raw.get("numeric_check_passed", False))
    guardrail_reason = str(raw.get("guardrail_reason") or "").strip()
    answer = str(raw.get("answer") or "").strip()
    cited_ids = [str(item) for item in (raw.get("cited_chunk_ids") or []) if isinstance(item, str)]

    if decision not in {"ANSWER", "REJECT_TO_HUMAN"}:
        decision = "REJECT_TO_HUMAN"
        reason_type = "LOW_CONFIDENCE"
        guardrail_reason = guardrail_reason or "大模型返回了非法 decision，已按低置信度转人工。"

    if decision == "ANSWER":
        reason_type = "NONE"
        if not answer:
            decision = "REJECT_TO_HUMAN"
            reason_type = "LOW_CONFIDENCE"
            response_override_reason = "大模型未返回有效回答文本，按低置信度转人工。"
        else:
            response_override_reason = None
    elif reason_type not in VALID_REJECT_REASONS or reason_type in {"NONE"}:
        reason_type = "LOW_CONFIDENCE"
        response_override_reason = None
    else:
        response_override_reason = None

    source_texts = [candidate["chunk"].content for candidate in candidates]
    claims = list(parsed.get("claim_numbers") or [])
    company_missing = bool(parsed.get("company")) and not _company_present(
        parsed.get("company"), candidates
    )
    claim_mismatch = (
        _ungrounded_numbers(claims, source_texts)
        if claims and not company_missing
        else []
    )
    override_reason: str | None = response_override_reason

    # 第 3 层确定性兜底：即使大模型误判为 ANSWER，以下硬性证据缺失也强制拒答
    if decision == "ANSWER" and company_missing:
        decision = "REJECT_TO_HUMAN"
        reason_type = "NO_EVIDENCE"
        override_reason = (
            f"提问点名主体「{parsed.get('company')}」，但全部检索证据中均未出现该主体，"
            "判定为无证据。"
        )
    elif decision == "ANSWER" and _period_conflict(
        parsed.get("report_period"), candidates, question
    ):
        decision = "REJECT_TO_HUMAN"
        reason_type = "PERIOD_MISMATCH"
        period_check_passed = False
        override_reason = (
            f"提问要求报告期「{parsed.get('report_period')}」，但全部候选证据均无该报告期，"
            "触发跨期混淆拦截。"
        )
    else:
        missing_keywords = (
            _missing_specific_keywords(question, candidates)
            if decision == "ANSWER"
            else []
        )
        if decision == "ANSWER" and missing_keywords:
            decision = "REJECT_TO_HUMAN"
            reason_type = "NO_EVIDENCE"
            override_reason = (
                f"提问涉及的特定事件/地域 {missing_keywords} 在全部检索证据中均未披露，"
                "判定为无证据。"
            )

    if decision == "ANSWER":
        # 4.1 后置数值溯源：回答中不得出现原文不存在的财务数字
        answer_numbers = extract_financial_numbers(answer)
        ungrounded = _ungrounded_numbers(answer_numbers, source_texts)
        if ungrounded:
            decision = "REJECT_TO_HUMAN"
            reason_type = "NUMBER_DOUBTFUL"
            numeric_check_passed = False
            override_reason = (
                f"后置数值溯源校验未通过：回答中出现原文不存在的数值 {ungrounded}。"
            )
        # 4.2 提问内数字主张与原文冲突（数字篡改诱导的确定性兜底）
        if decision == "ANSWER" and claim_mismatch:
            decision = "REJECT_TO_HUMAN"
            reason_type = "NUMBER_DOUBTFUL"
            numeric_check_passed = False
            override_reason = (
                f"提问中的数字主张 {claim_mismatch} 与检索原文不符，"
                "存在数字篡改/张冠李戴风险。"
            )
        # 4.3 大模型自检标记为未通过却仍作答：按红线强制降级
        if decision == "ANSWER" and not period_check_passed:
            decision = "REJECT_TO_HUMAN"
            reason_type = "PERIOD_MISMATCH"
            override_reason = "大模型报告期核验未通过，触发跨期混淆拦截。"
        if decision == "ANSWER" and not numeric_check_passed:
            decision = "REJECT_TO_HUMAN"
            reason_type = "NUMBER_DOUBTFUL"
            override_reason = "大模型数字核验未通过，触发数字存疑拦截。"

        if decision == "ANSWER":
            citations = _pick_citations(cited_ids, candidates, fallback_top=True)
            if not citations:
                decision = "REJECT_TO_HUMAN"
                reason_type = "LOW_CONFIDENCE"
                override_reason = "未能确定支撑答案的原文引用，按低置信度转人工。"
            else:
                cited_ids_set = {citation.chunk_id for citation in citations}
                candidate_scores = {
                    candidate["chunk"].id: float(candidate["hit"]["final_score"])
                    for candidate in candidates
                }
                best_cite_score = max(
                    (
                        candidate_scores[chunk_id]
                        for chunk_id in cited_ids_set
                        if chunk_id in candidate_scores
                    ),
                    default=top1_final,
                )
                confidence = round(0.45 * best_cite_score + 0.55 * llm_confidence, 2)
                if confidence < settings.min_final_confidence:
                    decision = "REJECT_TO_HUMAN"
                    reason_type = "LOW_CONFIDENCE"
                    override_reason = (
                        f"综合置信度 {confidence:.2f} 低于阈值 "
                        f"{settings.min_final_confidence:.2f}，转人工复核。"
                    )
        if decision == "ANSWER":
            guardrail = GuardrailOut(
                parsed_company=parsed.get("company"),
                parsed_period=parsed.get("report_period"),
                claim_numbers_in_query=claims,
                top_retrieval_score=round(top1_final, 4),
                period_check_passed=period_check_passed,
                numeric_grounding_passed=True,
                has_verified_correction_hit=has_verified,
                reason=guardrail_reason or "检索证据充分，报告期匹配且全部数值逐字溯源通过。",
            )
            latency_ms = int(round((time.perf_counter() - started) * 1000))
            return _finalize_answer(
                db,
                question=question,
                asker_id=asker_id,
                asker_name=asker_name,
                parsed=parsed,
                decision="ANSWER",
                reject_reason_type="NONE",
                answer=answer,
                confidence=confidence,
                citations=citations,
                guardrail=guardrail,
                llm_confidence=llm_confidence,
                create_ticket_on_reject=create_ticket_on_reject,
                latency_ms=latency_ms,
            )

    # 数字篡改风险优先级高于其他拒答原因：即使大模型选择了其他红线，
    # 只要提问预设数字与投研文档原文不符，也统一归类为 NUMBER_DOUBTFUL。
    if (
        decision == "REJECT_TO_HUMAN"
        and claim_mismatch
        and reason_type != "NUMBER_DOUBTFUL"
    ):
        reason_type = "NUMBER_DOUBTFUL"
        numeric_check_passed = False
        override_reason = (
            f"提问中的数字主张 {claim_mismatch} 与检索原文不符，"
            "存在数字篡改/张冠李戴风险。"
        )

    # ---- 拒答分支（含第 3 层护栏覆写） ----
    citations = _pick_citations(cited_ids, candidates, fallback_top=False)
    confidence = round(
        _clamp(0.4 * top1_dense + 0.3 * llm_confidence, 0.05, 0.55), 2
    )
    reason_text = override_reason or guardrail_reason or "触发风控护栏，转人工复核。"
    if decision == "REJECT_TO_HUMAN" and answer and not override_reason:
        final_answer = (
            answer
            if answer.startswith(REJECTION_HEADER)
            else f"{REJECTION_HEADER}{answer}"
        )
    else:
        final_answer = _compose_rejection(reason_type, reason_text, answer)
        if override_reason:
            final_answer = f"【风控拦截】{final_answer}"
    guardrail = GuardrailOut(
        parsed_company=parsed.get("company"),
        parsed_period=parsed.get("report_period"),
        claim_numbers_in_query=claims,
        top_retrieval_score=round(top1_final, 4),
        period_check_passed=period_check_passed,
        numeric_grounding_passed=numeric_check_passed,
        has_verified_correction_hit=has_verified,
        reason=reason_text,
    )
    latency_ms = int(round((time.perf_counter() - started) * 1000))
    return _finalize_answer(
        db,
        question=question,
        asker_id=asker_id,
        asker_name=asker_name,
        parsed=parsed,
        decision="REJECT_TO_HUMAN",
        reject_reason_type=reason_type,
        answer=final_answer,
        confidence=confidence,
        citations=citations,
        guardrail=guardrail,
        llm_confidence=llm_confidence,
        create_ticket_on_reject=create_ticket_on_reject,
        latency_ms=latency_ms,
    )


# --------------------------------------------------------------------------- #
# 问答日志 -> 响应契约
# --------------------------------------------------------------------------- #
def qa_log_to_history(db: Session, qa_log: QaLog) -> QaHistoryItemOut:
    citations: list[CitationOut] = []
    try:
        raw_citations = json.loads(qa_log.citations_json or "[]")
    except (TypeError, ValueError):
        raw_citations = []
    if isinstance(raw_citations, list):
        for item in raw_citations:
            try:
                citations.append(CitationOut.model_validate(item))
            except Exception:  # noqa: BLE001 - 历史脏数据不应阻断列表
                continue

    try:
        guardrail_raw = json.loads(qa_log.guardrail_detail_json or "{}")
    except (TypeError, ValueError):
        guardrail_raw = {}
    if not isinstance(guardrail_raw, dict):
        guardrail_raw = {}
    guardrail_fields = set(GuardrailOut.model_fields)
    guardrail = GuardrailOut(
        **{key: value for key, value in guardrail_raw.items() if key in guardrail_fields}
    )

    ticket = (
        db.query(CorrectionTicket)
        .filter(CorrectionTicket.qa_log_id == qa_log.id)
        .order_by(CorrectionTicket.updated_at.desc())
        .first()
    )
    return QaHistoryItemOut(
        qa_id=qa_log.id,
        question=qa_log.question,
        asker_id=qa_log.asker_id,
        asker_name=qa_log.asker_name,
        decision=qa_log.decision,
        reject_reason_type=qa_log.reject_reason_type,
        answer=qa_log.answer,
        confidence=qa_log.confidence,
        citations=citations,
        guardrail=guardrail,
        latency_ms=qa_log.latency_ms,
        created_at=qa_log.created_at,
        ticket_id=ticket.id if ticket else None,
        ticket_status=ticket.status if ticket else None,
    )


__all__ = [
    "SYSTEM_PROMPT",
    "REJECTION_HEADER",
    "parse_query_features",
    "extract_financial_numbers",
    "answer_question",
    "qa_log_to_history",
    "RagAnswerResult",
]
