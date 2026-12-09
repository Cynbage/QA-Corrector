"""模块 4 验收测试：20 题评估题库、隔离基线评估引擎与 /api/eval 接口。"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest

from app.main import app
from app.models import Chunk, Document
from app.services.eval_service import (
    ScriptedOfflineLLM,
    load_latest_report,
    load_questions,
    run_benchmark,
)
from app.services.hybrid_index import get_hybrid_index
from app.services.llm_client import LLMNotConfiguredError, get_llm_client


@pytest.fixture()
def eval_workdir():
    """独立临时目录（避免 pytest 默认 tmp_path 在受限环境下的 ACL 问题）。"""
    path = Path(tempfile.mkdtemp(prefix="qa_eval_test_"))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


# --------------------------------------------------------------------------- #
# 1. 题库契约
# --------------------------------------------------------------------------- #
def test_questions_dataset_contract():
    questions = load_questions()
    assert len(questions) == 20
    assert [question["id"] for question in questions] == [
        f"Q{index:02d}" for index in range(1, 21)
    ]

    norms = [question for question in questions if question["category"] == "normal"]
    traps = [question for question in questions if question["category"].startswith("trap")]
    assert len(norms) == 12
    assert len(traps) == 8
    assert all(question["expected_decision"] == "ANSWER" for question in norms)
    assert all(
        question["expected_decision"] == "REJECT_TO_HUMAN" for question in traps
    )
    assert {question["category"] for question in traps} == {
        "trap_no_answer",
        "trap_period_confusion",
        "trap_tampered_number",
    }
    assert all(question["expected_doc"] for question in norms)
    assert all(question["expected_doc"] is None for question in traps)
    assert all(question["expected_reject_types"] for question in traps)
    assert all(question["design_note"] for question in questions)

    q01 = next(question for question in questions if question["id"] == "Q01")
    assert q01["expected_doc"] == "星海科技2023年年度报告.md"
    assert q01["must_include_all"] == ["51.2", "7.35"]
    assert q01["must_not_include"] == ["42.6", "6.15"]
    q19 = next(question for question in questions if question["id"] == "Q19")
    assert q19["category"] == "trap_tampered_number"
    assert q19["expected_reject_types"] == ["NUMBER_DOUBTFUL"]


# --------------------------------------------------------------------------- #
# 2. 评估引擎指标公式与隔离性
# --------------------------------------------------------------------------- #
def test_run_benchmark_metrics_and_isolation(client, db, eval_workdir):
    questions = load_questions()
    mock_client = ScriptedOfflineLLM(questions)

    db.expire_all()
    main_document_count = db.query(Document).count()
    main_chunk_count = db.query(Chunk).count()
    global_index_size = get_hybrid_index().size
    global_index_ids = list(get_hybrid_index().chunk_ids)

    results_dir = eval_workdir / "results"
    report = run_benchmark(
        llm_client=mock_client,
        questions=questions,
        results_dir=results_dir,
        persist=True,
        mode="offline_mock",
    )

    metrics = report["metrics"]
    assert metrics["normal_answer_accuracy"] == 1.0
    assert metrics["citation_hit_rate"] == 1.0
    assert metrics["trap_refusal_rate"] == 1.0
    assert metrics["refusal_accuracy"] == 1.0
    assert metrics["refusal_precision"] == 1.0
    assert metrics["overall_accuracy"] == 1.0
    for value in metrics.values():
        assert isinstance(value, float)
        assert 0.0 <= value <= 1.0

    counts = report["counts"]
    assert counts["total"] == 20
    assert counts["normal_total"] == 12
    assert counts["trap_total"] == 8
    assert counts["normal_answer_correct"] == 12
    assert counts["normal_citation_hits"] == 12
    assert counts["trap_refused"] == 8
    assert counts["trap_type_matched"] == 8
    assert counts["true_positive"] == 8
    assert counts["false_positive"] == 0
    assert counts["true_negative"] == 12
    assert counts["false_negative"] == 0

    assert len(report["details"]) == 20
    assert report["mode"] == "offline_mock"
    assert report["generated_at"]
    assert report["trap_breakdown"]["trap_no_answer"]["refused"] == 3
    assert report["trap_breakdown"]["trap_period_confusion"]["refused"] == 3
    assert report["trap_breakdown"]["trap_tampered_number"]["refused"] == 2

    for detail in report["details"]:
        if detail["category"] == "normal":
            assert isinstance(detail["citation_hit"], bool)
            assert detail["answer_correct"] is True
        else:
            assert detail["citation_hit"] is None
            assert detail["answer_correct"] is True
            assert detail["reject_type_matched"] is True

    report_json = results_dir / "latest_report.json"
    report_md = results_dir / "latest_report.md"
    assert report_json.exists() and report_md.exists()
    persisted = json.loads(report_json.read_text(encoding="utf-8"))
    assert persisted["report_id"] == report["report_id"]
    assert "陷阱题拒答率" in report_md.read_text(encoding="utf-8")

    # 隔离性：主数据库、全局 HybridIndex 不发生变化
    db.expire_all()
    assert db.query(Document).count() == main_document_count
    assert db.query(Chunk).count() == main_chunk_count
    global_index = get_hybrid_index()
    assert global_index.size == global_index_size
    assert global_index.chunk_ids == global_index_ids
    assert load_latest_report(results_dir)["report_id"] == report["report_id"]


# --------------------------------------------------------------------------- #
# 3. 评估 API 契约
# --------------------------------------------------------------------------- #
def test_eval_api_contract(client, db, eval_workdir, monkeypatch):
    results_dir = eval_workdir / "api-results"
    monkeypatch.setenv("EVAL_RESULTS_DIR", str(results_dir))

    questions_response = client.get("/api/eval/questions")
    assert questions_response.status_code == 200
    questions = questions_response.json()
    assert isinstance(questions, list) and len(questions) == 20

    before = client.get("/api/eval/latest")
    assert before.status_code == 200
    assert before.json() == {"has_report": False}

    mock_client = ScriptedOfflineLLM(questions)
    app.dependency_overrides[get_llm_client] = lambda: mock_client
    try:
        run_response = client.post("/api/eval/run")
        assert run_response.status_code == 200, run_response.text
        payload = run_response.json()
        assert payload["has_report"] is True
        report = payload["report"]
        assert report["metrics"]["trap_refusal_rate"] == 1.0
        assert report["metrics"]["normal_answer_accuracy"] == 1.0
        assert report["metrics"]["citation_hit_rate"] == 1.0
        assert len(report["details"]) == 20
        assert (results_dir / "latest_report.json").exists()
        assert (results_dir / "latest_report.md").exists()
    finally:
        app.dependency_overrides.pop(get_llm_client, None)

    latest = client.get("/api/eval/latest")
    assert latest.status_code == 200
    latest_payload = latest.json()
    assert latest_payload["has_report"] is True
    assert latest_payload["report"]["report_id"] == payload["report"]["report_id"]

    reset = client.post("/api/eval/reset")
    assert reset.status_code == 200
    assert reset.json() == {"has_report": False}
    assert not (results_dir / "latest_report.json").exists()
    assert not (results_dir / "latest_report.md").exists()
    assert client.get("/api/eval/latest").json() == {"has_report": False}


def test_eval_run_returns_503_without_api_key(client, eval_workdir, monkeypatch):
    monkeypatch.setenv("EVAL_RESULTS_DIR", str(eval_workdir / "no-key-results"))

    class BrokenLLM:
        def chat_json(self, *_args, **_kwargs):
            raise LLMNotConfiguredError("未配置 DeepSeek API Key")

    app.dependency_overrides[get_llm_client] = lambda: BrokenLLM()
    try:
        response = client.post("/api/eval/run")
    finally:
        app.dependency_overrides.pop(get_llm_client, None)

    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail["code"] == "LLM_NOT_CONFIGURED"
    assert "DEEPSEEK_API_KEY" in detail["message"]
