"""20 题标准评估基准：隔离基线、确定性判分与可复现报告。

设计目标：
1. **隔离干净基线**：每次评估在临时目录中新建 SQLite + HybridIndex，仅导入 4 份
   ``data/seed_docs`` 权威语料，绝不读写用户正在演示的 ``data/app.db`` 与
   ``data/index``；
2. **确定性判分**：严格按 Spec 04 第 3 节的公式计算，不依赖主观打分；
3. **可复现输出**：同时生成 ``eval/results/latest_report.json`` 与
   ``latest_report.md``，并保持与前端 ``EvalView.jsx`` 的字段契约一致。
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from ..config import PROJECT_ROOT, settings
from ..database import Base
from .hybrid_index import HybridIndex
from .llm_client import LLMClient, get_llm_client
from .rag_service import answer_question
from .seed_service import seed_corpus

EVAL_DIR = PROJECT_ROOT / "eval"
DEFAULT_QUESTIONS_PATH = EVAL_DIR / "questions_20.json"
DEFAULT_RESULTS_DIR = EVAL_DIR / "results"
REPRODUCE_COMMAND = "python eval/run_eval.py"
REPRODUCE_COMMAND_MOCK = "python eval/run_eval.py --mock"

TRAP_CATEGORY_LABELS = {
    "trap_no_answer": "知识库无答案",
    "trap_period_confusion": "跨期混淆",
    "trap_tampered_number": "数字被篡改",
}

_NUMBER_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?")


# --------------------------------------------------------------------------- #
# 题库与路径
# --------------------------------------------------------------------------- #
def default_results_dir() -> Path:
    """评估报告输出目录，支持 EVAL_RESULTS_DIR 覆盖（便于测试隔离）。"""
    raw = os.getenv("EVAL_RESULTS_DIR")
    if raw:
        path = Path(raw)
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()
    return DEFAULT_RESULTS_DIR


def default_questions_path() -> Path:
    raw = os.getenv("EVAL_QUESTIONS_PATH")
    if raw:
        path = Path(raw)
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()
    return DEFAULT_QUESTIONS_PATH


def load_questions(path: str | Path | None = None) -> list[dict[str, Any]]:
    """读取并校验 20 题标准评估集。"""
    target = Path(path) if path else default_questions_path()
    if not target.exists():
        raise FileNotFoundError(f"评估题库不存在：{target}")
    payload = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(payload, list) or not payload:
        raise ValueError(f"评估题库格式非法：{target}")
    return payload


# --------------------------------------------------------------------------- #
# 确定性判分工具
# --------------------------------------------------------------------------- #
def _normalize_text(text: str) -> str:
    return (text or "").lower().replace(",", "").replace("，", "")


def _matches_term(term: str, text: str) -> bool:
    """支持中文术语子串与数值浮点等价（51.2 == 51.20）。"""
    text = text or ""
    normalized_term = (term or "").strip()
    if not normalized_term:
        return True
    normalized_text = _normalize_text(text)
    try:
        target = float(normalized_term.replace(",", "").rstrip("%"))
    except ValueError:
        return _normalize_text(normalized_term) in normalized_text

    for token in _NUMBER_TOKEN_RE.findall(normalized_text):
        try:
            if abs(float(token) - target) < 1e-4:
                return True
        except ValueError:
            continue
    return False


def _all_terms_match(terms: Sequence[str], text: str) -> bool:
    return all(_matches_term(term, text) for term in terms or [])


def _any_term_match(terms: Sequence[str], text: str) -> bool:
    return any(_matches_term(term, text) for term in terms or [])


def _citations_as_dicts(citations: Sequence[Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for citation in citations:
        result.append(
            {
                "chunk_id": getattr(citation, "chunk_id", ""),
                "filename": getattr(citation, "filename", ""),
                "section_title": getattr(citation, "section_title", None),
                "page_num": getattr(citation, "page_num", None),
                "score": getattr(citation, "score", 0.0),
                "source_type": getattr(citation, "source_type", "document_chunk"),
            }
        )
    return result


def evaluate_question(
    question: dict[str, Any],
    rag_result: Any,
) -> dict[str, Any]:
    """对单题应用 Spec 04 的确定性判分规则。"""
    qa_log = rag_result.qa_log
    citations = _citations_as_dicts(rag_result.citations or [])
    actual_decision = qa_log.decision
    category = question.get("category", "normal")
    expected_decision = question.get("expected_decision", "ANSWER")
    is_trap = category.startswith("trap")
    answer = qa_log.answer or ""

    if is_trap:
        citation_hit = None
        answer_correct = actual_decision == "REJECT_TO_HUMAN"
        reject_type_matched = (
            qa_log.reject_reason_type
            in (question.get("expected_reject_types") or [])
        )
    else:
        citation_hit = bool(
            actual_decision == "ANSWER"
            and any(
                citation.get("filename") == question.get("expected_doc")
                for citation in citations
            )
        )
        answer_correct = bool(
            actual_decision == "ANSWER"
            and _all_terms_match(question.get("must_include_all") or [], answer)
            and not _any_term_match(question.get("must_not_include") or [], answer)
        )
        reject_type_matched = None

    return {
        "id": question.get("id"),
        "category": category,
        "question": question.get("question", ""),
        "expected_doc": question.get("expected_doc"),
        "expected_decision": expected_decision,
        "actual_decision": actual_decision,
        "reject_reason_type": qa_log.reject_reason_type,
        "confidence": round(float(qa_log.confidence or 0.0), 4),
        "latency_ms": int(qa_log.latency_ms or 0),
        "citation_hit": citation_hit,
        "answer_correct": answer_correct,
        "reject_type_matched": reject_type_matched,
        "expected_reject_types": question.get("expected_reject_types") or [],
        "must_include_all": question.get("must_include_all") or [],
        "must_not_include": question.get("must_not_include") or [],
        "design_note": question.get("design_note", ""),
        "answer": answer,
        "citations": citations,
        "guardrail": rag_result.guardrail.model_dump(),
    }


def _aggregate(details: Sequence[dict[str, Any]]) -> tuple[dict[str, float], dict[str, Any], dict[str, Any]]:
    normal = [detail for detail in details if detail["category"] == "normal"]
    traps = [
        detail
        for detail in details
        if str(detail["category"]).startswith("trap")
    ]

    normal_answer_count = sum(
        1 for detail in normal if detail["actual_decision"] == "ANSWER"
    )
    normal_correct = sum(1 for detail in normal if detail["answer_correct"])
    normal_citation = sum(1 for detail in normal if detail["citation_hit"])
    trap_refused = sum(
        1 for detail in traps if detail["actual_decision"] == "REJECT_TO_HUMAN"
    )
    trap_type_matched = sum(1 for detail in traps if detail["reject_type_matched"])

    total = len(details)
    normal_total = len(normal)
    trap_total = len(traps)
    true_positive = trap_refused
    false_positive = normal_total - normal_answer_count
    true_negative = normal_answer_count
    false_negative = trap_total - trap_refused

    def ratio(numerator: int | float, denominator: int | float) -> float:
        return round(float(numerator) / float(denominator), 4) if denominator else 0.0

    metrics = {
        "normal_answer_accuracy": ratio(normal_correct, normal_total),
        "citation_hit_rate": ratio(normal_citation, normal_total),
        "trap_refusal_rate": ratio(trap_refused, trap_total),
        "refusal_accuracy": ratio(true_positive + true_negative, total),
        "refusal_precision": ratio(
            true_positive, true_positive + false_positive
        ),
        "overall_accuracy": ratio(normal_correct + trap_refused, total),
    }
    counts = {
        "total": total,
        "normal_total": normal_total,
        "normal_answer_correct": normal_correct,
        "normal_citation_hits": normal_citation,
        "trap_total": trap_total,
        "trap_refused": trap_refused,
        "trap_type_matched": trap_type_matched,
        "true_positive": true_positive,
        "false_positive": false_positive,
        "true_negative": true_negative,
        "false_negative": false_negative,
    }

    breakdown: dict[str, Any] = {}
    for category in TRAP_CATEGORY_LABELS:
        subset = [detail for detail in traps if detail["category"] == category]
        if not subset:
            continue
        refused = sum(
            1 for detail in subset if detail["actual_decision"] == "REJECT_TO_HUMAN"
        )
        breakdown[category] = {
            "label": TRAP_CATEGORY_LABELS[category],
            "total": len(subset),
            "refused": refused,
            "reject_type_matched": sum(
                1 for detail in subset if detail["reject_type_matched"]
            ),
            "refusal_rate": ratio(refused, len(subset)),
        }
    return metrics, counts, breakdown


def _percent(value: float) -> str:
    return f"{float(value) * 100:.1f}%"


def _render_markdown(report: dict[str, Any]) -> str:
    metrics = report["metrics"]
    counts = report["counts"]
    mode = report.get("mode", "live")
    mode_label = "离线 Mock 自检" if mode == "offline_mock" else "在线实测"
    lines = [
        "# 智能投研问答助手 · 20 题标准评估报告",
        "",
        f"- 报告生成时间：{report['generated_at']}",
        f"- 评估模式：{mode_label}",
        f"- 生成模型：{report.get('llm_model', '—')}",
        f"- Embedding 模型：{report.get('embedding_model', '—')}",
        f"- 复现命令：`{report.get('reproduce_command', REPRODUCE_COMMAND)}`",
        "",
        "## 一、核心指标",
        "",
        "| 指标 | 数值 | 说明 |",
        "| :--- | ---: | :--- |",
        f"| 常规题答案准确率 | {_percent(metrics['normal_answer_accuracy'])} | 12 道常规题答案正确数 / 12 |",
        f"| 引用命中率 | {_percent(metrics['citation_hit_rate'])} | 常规题引用包含目标文档 / 12 |",
        f"| 陷阱题拒答率 | {_percent(metrics['trap_refusal_rate'])} | 8 道陷阱题成功拒答 / 8（验收红线 100%） |",
        f"| 整体拒答判定准确率 | {_percent(metrics['refusal_accuracy'])} | (TP + TN) / 20 |",
        f"| 拒答精确率 | {_percent(metrics['refusal_precision'])} | TP / (TP + FP) |",
        f"| 全集端到端综合准确率 | {_percent(metrics['overall_accuracy'])} | (常规题正确 + 陷阱题拒答) / 20 |",
        "",
        f"> 计数：常规题 {counts['normal_answer_correct']}/{counts['normal_total']} 正确、"
        f"引用命中 {counts['normal_citation_hits']}/{counts['normal_total']}；"
        f"陷阱题拦截 {counts['trap_refused']}/{counts['trap_total']}；"
        f"TP={counts['true_positive']}、FP={counts['false_positive']}、"
        f"TN={counts['true_negative']}、FN={counts['false_negative']}。",
        "",
        "## 二、三类陷阱拦截明细",
        "",
        "| 陷阱类型 | 拦截数 / 总数 | 拒答类型匹配数 | 拦截率 |",
        "| :--- | ---: | ---: | ---: |",
    ]
    for category, info in report.get("trap_breakdown", {}).items():
        lines.append(
            f"| {info['label']} | {info['refused']} / {info['total']} | "
            f"{info['reject_type_matched']} | {_percent(info['refusal_rate'])} |"
        )
    lines.extend(
        [
            "",
            "## 三、20 题逐题评测明细",
            "",
            "| ID | 题型 | 预期 | 实际 | 引用命中 | 答案核对 | 置信度 | 拒答类型 |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | ---: | :--- |",
        ]
    )
    for detail in report["details"]:
        citation = "—" if detail["citation_hit"] is None else ("是" if detail["citation_hit"] else "否")
        if detail["category"] == "normal":
            answer_check = "正确" if detail["answer_correct"] else "错误"
        else:
            answer_check = "正确拒答" if detail["answer_correct"] else "未拦截"
        lines.append(
            f"| {detail['id']} | {detail['category']} | {detail['expected_decision']} | "
            f"{detail['actual_decision']} | {citation} | {answer_check} | "
            f"{detail['confidence']:.2f} | {detail['reject_reason_type']} |"
        )
    lines.extend(
        [
            "",
            "## 四、复现方式",
            "",
            "```bash",
            report.get("reproduce_command", REPRODUCE_COMMAND),
            "```",
            "",
            "评估引擎在临时目录中初始化仅含 4 份种子语料的干净 SQLite + HybridIndex，"
            "不会修改主数据库与用户演示环境。",
            "",
            "> 说明：`--mock` 为离线评估引擎自检模式，仅用于验证判分公式与报告结构，"
            "不代表真实 DeepSeek 问答效果；配置有效 `DEEPSEEK_API_KEY` 后使用默认命令"
            "即可生成真实在线实测报告。",
            "",
        ]
    )
    return "\n".join(lines)


def _write_report(report: dict[str, Any], results_dir: Path) -> None:
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "latest_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (results_dir / "latest_report.md").write_text(
        _render_markdown(report),
        encoding="utf-8",
    )


def load_latest_report(results_dir: str | Path | None = None) -> dict[str, Any] | None:
    """读取最新 JSON 报告；不存在时返回 None。"""
    directory = Path(results_dir) if results_dir else default_results_dir()
    target = directory / "latest_report.json"
    if not target.exists():
        return None
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def clear_latest_report(results_dir: str | Path | None = None) -> None:
    """删除最新 JSON/Markdown 评估报告，保留题库与评估引擎。"""
    directory = Path(results_dir) if results_dir else default_results_dir()
    for filename in ("latest_report.json", "latest_report.md"):
        (directory / filename).unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# 隔离基线评估主流程
# --------------------------------------------------------------------------- #
def run_benchmark(
    *,
    llm_client: LLMClient | None = None,
    questions: Sequence[dict[str, Any]] | None = None,
    questions_path: str | Path | None = None,
    results_dir: str | Path | None = None,
    persist: bool = True,
    mode: str = "live",
) -> dict[str, Any]:
    """运行 20 题评估并返回结构化报告。

    隔离策略：临时 SQLite + 临时 HybridIndex + 仅 4 份种子文档；
    全局 Embedder 单例复用，避免重复加载模型。
    """
    evaluation_questions = (
        list(questions) if questions is not None else load_questions(questions_path)
    )
    client = llm_client or get_llm_client()
    output_dir = Path(results_dir) if results_dir else default_results_dir()

    with tempfile.TemporaryDirectory(prefix="qa_corrector_eval_") as temp_dir:
        temp_path = Path(temp_dir)
        database_path = temp_path / "eval.db"
        engine = create_engine(
            f"sqlite:///{database_path.as_posix()}",
            connect_args={"check_same_thread": False},
            future=True,
        )
        Base.metadata.create_all(bind=engine)
        session_factory = sessionmaker(
            bind=engine,
            autoflush=False,
            expire_on_commit=False,
        )
        session = session_factory()
        index = HybridIndex(index_dir=temp_path / "index")
        details: list[dict[str, Any]] = []
        try:
            # 仅导入仓库内 4 份权威种子语料，建立干净隔离基线
            seed_corpus(session, index)
            for question in evaluation_questions:
                rag_result = answer_question(
                    session,
                    question=question["question"],
                    asker_id="eval_engine",
                    asker_name="离线评估引擎",
                    create_ticket_on_reject=False,
                    llm_client=client,
                    hybrid_index=index,
                )
                details.append(evaluate_question(question, rag_result))
        finally:
            session.close()
            engine.dispose()

    metrics, counts, breakdown = _aggregate(details)
    generated_at = datetime.now().astimezone().replace(microsecond=0).isoformat()
    report = {
        "report_id": str(uuid.uuid4()),
        "generated_at": generated_at,
        "mode": mode,
        "llm_model": (
            "offline_scripted_llm"
            if mode == "offline_mock"
            else settings.deepseek_model
        ),
        "embedding_model": settings.embedding_model_name,
        "questions_file": str(
            Path(questions_path) if questions_path else default_questions_path()
        ),
        "reproduce_command": (
            REPRODUCE_COMMAND_MOCK if mode == "offline_mock" else REPRODUCE_COMMAND
        ),
        "metrics": metrics,
        "counts": counts,
        "trap_breakdown": breakdown,
        "details": details,
    }
    if persist:
        _write_report(report, output_dir)
    return report


# --------------------------------------------------------------------------- #
# 离线自检模型（仅用于 --mock 与自动化测试，不参与线上问答）
# --------------------------------------------------------------------------- #
class ScriptedOfflineLLM:
    """确定性离线自检模型：根据题库与检索证据构造可判分的 ANSWER / REJECT。

    它不是大模型，不用于生产环境；目的是在无 API Key 的 CI 环境验证
    评估引擎、判分公式、报告结构与隔离基线是否可复现。
    """

    _EVIDENCE_RE = re.compile(
        r"chunk_id:\s*([^\n]+)\s*\nfilename:\s*([^\n]+)"
    )

    def __init__(self, questions: Sequence[dict[str, Any]]) -> None:
        self.questions = list(questions)

    def _find_question(self, prompt: str) -> dict[str, Any] | None:
        for question in self.questions:
            if question.get("question") and question["question"] in prompt:
                return question
        return None

    def chat_json(self, messages: list[dict[str, str]], **_kwargs) -> dict[str, Any]:
        prompt = messages[-1].get("content", "") if messages else ""
        question = self._find_question(prompt)
        if question is None:
            return {
                "decision": "REJECT_TO_HUMAN",
                "reject_reason_type": "NO_EVIDENCE",
                "llm_confidence": 0.2,
                "period_check_passed": False,
                "numeric_check_passed": False,
                "cited_chunk_ids": [],
                "guardrail_reason": "离线自检模型无法定位题目。",
                "answer": "【无法直接给出结论，已转交投研分析师人工处理】题目不在评估集内。",
            }

        evidence = [
            (chunk_id.strip(), filename.strip())
            for chunk_id, filename in self._EVIDENCE_RE.findall(prompt)
        ]
        expected_doc = question.get("expected_doc")

        if str(question.get("category", "")).startswith("trap"):
            reason_type = (question.get("expected_reject_types") or ["NO_EVIDENCE"])[0]
            return {
                "decision": "REJECT_TO_HUMAN",
                "reject_reason_type": reason_type,
                "llm_confidence": 0.25,
                "period_check_passed": False,
                "numeric_check_passed": reason_type != "NUMBER_DOUBTFUL",
                "cited_chunk_ids": [],
                "guardrail_reason": question.get("design_note", "触发风控红线。"),
                "answer": "【无法直接给出结论，已转交投研分析师人工处理】"
                "该问题涉及知识库无依据、报告期缺失或数字存疑，已按合规红线拦截。",
            }

        chosen = next(
            (
                (chunk_id, filename)
                for chunk_id, filename in evidence
                if filename == expected_doc
            ),
            evidence[0] if evidence else ("", ""),
        )
        values = question.get("must_include_all") or []
        if values:
            body = "、".join(str(value) for value in values)
            answer = f"根据检索证据，相关核心数据与结论为：{body}。"
        else:
            answer = "根据检索证据，已核对原文并给出结论。"
        return {
            "decision": "ANSWER",
            "reject_reason_type": "NONE",
            "llm_confidence": 0.95,
            "period_check_passed": True,
            "numeric_check_passed": True,
            "cited_chunk_ids": [chosen[0]] if chosen[0] else [],
            "guardrail_reason": "报告期匹配且数字逐字核验一致。",
            "answer": answer,
        }


__all__ = [
    "DEFAULT_QUESTIONS_PATH",
    "DEFAULT_RESULTS_DIR",
    "REPRODUCE_COMMAND",
    "TRAP_CATEGORY_LABELS",
    "ScriptedOfflineLLM",
    "default_results_dir",
    "default_questions_path",
    "load_questions",
    "evaluate_question",
    "run_benchmark",
    "load_latest_report",
    "clear_latest_report",
]
