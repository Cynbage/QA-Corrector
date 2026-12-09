"""模块 2 验收测试：受控 RAG 三层护栏 + 人工纠错双人四眼审核闭环。

所有大模型调用均通过 FastAPI 依赖覆盖注入确定性 Mock，无需外网 API Key。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from app.main import app
from app.models import AuditLog, Chunk, CorrectionTicket, Document, QaLog
from app.services.hybrid_index import get_hybrid_index
from app.services.llm_client import (
    PLACEHOLDER_API_KEY,
    LLMClient,
    LLMNotConfiguredError,
    get_llm_client,
)
from app.services.rag_service import (
    _period_present,
    extract_financial_numbers,
    parse_query_features,
)

KNOWN_COMPANIES = ["星海科技", "华曜新能源", "宏远消费行业", "锦川乳业"]
VERIFIED_DOC_ID = "doc_verified_corrections"


# --------------------------------------------------------------------------- #
# Mock LLM 与通用辅助
# --------------------------------------------------------------------------- #
class MockLLMClient:
    """确定性离线 LLM：预设返回 JSON，并记录每次 prompt 供断言。"""

    def __init__(self) -> None:
        self.response: dict | Exception | None = None
        self.calls: list[list[dict[str, str]]] = []

    def chat_json(self, messages, **_kwargs):
        self.calls.append(messages)
        if isinstance(self.response, Exception):
            raise self.response
        if self.response is None:
            raise AssertionError("MockLLMClient 未预设 response，禁止真实调用大模型")
        return dict(self.response)


@pytest.fixture()
def mock_llm():
    mock = MockLLMClient()
    app.dependency_overrides[get_llm_client] = lambda: mock
    try:
        yield mock
    finally:
        app.dependency_overrides.pop(get_llm_client, None)


def _llm_answer(
    cited_ids: list[str],
    answer: str,
    *,
    confidence: float = 0.95,
    reason: str = "报告期匹配且全部数字逐字核验一致。",
    period_ok: bool = True,
    numeric_ok: bool = True,
) -> dict:
    return {
        "decision": "ANSWER",
        "reject_reason_type": "NONE",
        "llm_confidence": confidence,
        "period_check_passed": period_ok,
        "numeric_check_passed": numeric_ok,
        "cited_chunk_ids": cited_ids,
        "guardrail_reason": reason,
        "answer": answer,
    }


def _llm_reject(
    reason_type: str,
    *,
    confidence: float = 0.3,
    period_ok: bool = False,
    numeric_ok: bool = True,
    reason: str = "触发风控红线，转人工复核。",
    answer: str | None = None,
) -> dict:
    return {
        "decision": "REJECT_TO_HUMAN",
        "reject_reason_type": reason_type,
        "llm_confidence": confidence,
        "period_check_passed": period_ok,
        "numeric_check_passed": numeric_ok,
        "cited_chunk_ids": [],
        "guardrail_reason": reason,
        "answer": answer
        or "【无法直接给出结论，已转交投研分析师人工处理】检索证据不足或存在冲突，需人工复核。",
    }


def _ask(
    client,
    question: str,
    *,
    create_ticket_on_reject: bool = False,
    asker_id: str = "emp_chen",
    asker_name: str = "陈琳（投研部员工）",
):
    return client.post(
        "/api/qa/ask",
        json={
            "question": question,
            "asker_id": asker_id,
            "asker_name": asker_name,
            "create_ticket_on_reject": create_ticket_on_reject,
        },
    )


def _top_candidate(db, question: str):
    hits = get_hybrid_index().search(question, top_k=5)
    assert hits, f"检索无召回：{question}"
    chunk = db.get(Chunk, hits[0]["chunk_id"])
    assert chunk is not None
    document = db.get(Document, chunk.document_id)
    assert document is not None
    return hits[0], chunk, document


def _fresh(db) -> None:
    db.expire_all()


# --------------------------------------------------------------------------- #
# 1. 前置特征解析
# --------------------------------------------------------------------------- #
def test_parse_query_features_contract():
    fy = parse_query_features("星海科技2024年全年的营业收入和归母净利润", KNOWN_COMPANIES)
    assert fy["company"] == "星海科技"
    assert fy["report_period"] == "2024FY"
    assert fy["claim_numbers"] == []

    q3 = parse_query_features("星海科技2024年前三季度的营业收入", KNOWN_COMPANIES)
    assert q3["report_period"] == "2024Q3"

    h1 = parse_query_features(
        "华曜新能源2023年上半年（2023H1）的储能系统出货量", KNOWN_COMPANIES
    )
    assert h1["company"] == "华曜新能源"
    assert h1["report_period"] == "2023H1"

    yunlan = parse_query_features(
        "云澜半导体2024年前三季度的营业收入和研发费用率分别是多少？"
    )
    assert yunlan["company"] == "云澜半导体"
    assert yunlan["report_period"] == "2024Q3"

    tampered = parse_query_features(
        "星海科技2024年前三季度研发费用高达8.42亿元，请结合三季报计算占比。"
    )
    assert tampered["claim_numbers"] == ["8.42"]
    assert tampered["report_period"] == "2024Q3"

    buyback = parse_query_features(
        "华曜新能源半年度公告显示截至2024年6月30日已累计回购股份5.12亿元，"
        "请确认其回购成交价格区间是多少？"
    )
    assert buyback["company"] == "华曜新能源"
    assert buyback["report_period"] == "2024H1"
    assert buyback["claim_numbers"] == ["5.12"]
    assert "2024" not in buyback["claim_numbers"]
    assert "6" not in buyback["claim_numbers"]
    assert "30" not in buyback["claim_numbers"]

    dividend = parse_query_features(
        "星海科技2023年度利润分配预案中，每10股派发现金红利3.50元，合计拟派多少？"
    )
    assert "10" not in dividend["claim_numbers"]
    assert "3.50" in dividend["claim_numbers"]

    assert parse_query_features("星海科技2024年1-9月营业收入")["report_period"] == "2024Q3"
    assert parse_query_features("星海科技2024年1-6月营业收入")["report_period"] == "2024H1"
    assert parse_query_features("1-9月营业收入")["report_period"] == "2024Q3"
    assert parse_query_features("1-6月营业收入")["report_period"] == "2024H1"
    assert parse_query_features("星海科技2023年")["report_period"] == "2023FY"
    assert parse_query_features("星海科技2022年")["report_period"] == "2022FY"
    assert (
        parse_query_features("宏远消费行业2024年度投资策略研报")["report_period"]
        == "2024年度策略"
    )
    assert (
        parse_query_features(
            "星海科技（股票代码：300881.SZ）2024年前三季度营业收入"
        )["claim_numbers"]
        == []
    )


# --------------------------------------------------------------------------- #
# 2. 后置数字护栏边界：排版序号 / 计数词豁免
# --------------------------------------------------------------------------- #
def test_numeric_guardrail_exempts_list_markers_and_counting_words():
    text = (
        "根据研报，主要风险包括：\n"
        "1. 原材料价格大幅波动风险；\n"
        "2. 终端消费复苏不及预期风险；\n"
        "3. 渠道促销费用投放加剧风险。\n"
        "公司从3个方面、3项风险、3点、3条及前3季度数据进行了分析，"
        "实现营业收入42.60亿元，同比增长18.50%，研发费用4.82亿元。"
    )
    numbers = extract_financial_numbers(text)
    assert numbers == ["42.60", "18.50", "4.82"]
    assert not {"1", "2", "3"} & set(numbers)

    # 真实财务单位绝不能被计数词规则误伤
    assert extract_financial_numbers("毛利率提升3个百分点，营业收入3.5亿元") == [
        "3",
        "3.5",
    ]
    assert extract_financial_numbers("每10股派发3.50元，同比增长3倍") == ["3.50", "3"]


def test_ask_multipoint_markdown_answer_not_blocked(client, db, mock_llm):
    question = (
        "星海科技2024年前三季度（1-9月）实现的营业收入和归母净利润分别是多少？"
        "同比增速各为多少？"
    )
    _hit, chunk, _document = _top_candidate(db, question)
    mock_llm.response = _llm_answer(
        [chunk.id],
        "根据《星海科技2024年第三季度报告》，核心数据如下：\n"
        "1. 实现营业收入42.60亿元，同比增长18.50%；\n"
        "2. 实现归母净利润6.15亿元，同比增长22.40%；\n"
        "3. 研发费用4.82亿元，研发费用率11.31%。\n"
        "以上数据均可在原文逐字核验。",
    )
    response = _ask(client, question, create_ticket_on_reject=False)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["decision"] == "ANSWER"
    assert payload["guardrail"]["numeric_grounding_passed"] is True
    assert payload["confidence"] >= 0.65


def test_verified_correction_period_exemption_requires_match_or_high_dense():
    def _candidate(source_type: str, report_period: str | None, dense: float):
        return {
            "chunk": SimpleNamespace(
                report_period=report_period,
                source_type=source_type,
            ),
            "document": SimpleNamespace(doc_type="financial_report"),
            "hit": {"dense_score": dense},
        }

    question = "星海科技2024年全年的营业收入是多少？"
    low_relevance_other_period = _candidate("verified_correction", "2023FY", 0.60)
    high_relevance_other_period = _candidate("verified_correction", "2023FY", 0.80)
    same_period_low_relevance = _candidate("verified_correction", "2024FY", 0.10)
    normal_chunk_same_period = _candidate("document_chunk", "2024FY", 0.10)

    assert (
        _period_present("2024FY", [low_relevance_other_period], question) is False
    )
    assert (
        _period_present("2024FY", [high_relevance_other_period], question) is True
    )
    assert (
        _period_present("2024FY", [same_period_low_relevance], question) is True
    )
    assert (
        _period_present("2024FY", [normal_chunk_same_period], question) is True
    )


# --------------------------------------------------------------------------- #
# 3. LLMClient JSON 解析与网络重试
# --------------------------------------------------------------------------- #
class _FakeResponse:
    status_code = 200
    text = ""

    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def json(self):
        return self._payload


class _FlakyHttpClient:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = 0

    def post(self, url, headers=None, **_kwargs):
        self.calls += 1
        if self.calls == 1:
            raise httpx.ConnectError(
                "temporary network error", request=httpx.Request("POST", url)
            )
        content = "```json\n" + json.dumps(self.payload, ensure_ascii=False) + "\n```"
        return _FakeResponse(
            {"choices": [{"message": {"content": content}}]}
        )


def test_llm_client_parses_fenced_json_and_retries_network_error():
    payload = _llm_answer(["chunk-x"], "营业收入为42.60亿元。")
    fake_http = _FlakyHttpClient(payload)
    client = LLMClient(
        api_key="unit-test-key",
        http_client=fake_http,
        max_retries=2,
    )
    parsed = client.chat_json([{"role": "user", "content": "test"}])
    assert parsed["decision"] == "ANSWER"
    assert fake_http.calls == 2


def test_llm_client_raises_when_key_missing_or_placeholder():
    client = LLMClient(api_key=PLACEHOLDER_API_KEY)
    with pytest.raises(LLMNotConfiguredError):
        client.chat_json([{"role": "user", "content": "test"}])


# --------------------------------------------------------------------------- #
# 3. 常规问答命中
# --------------------------------------------------------------------------- #
def test_ask_normal_question_returns_answer_with_citations(client, db, mock_llm):
    question = (
        "星海科技2024年前三季度（1-9月）实现的营业收入和归母净利润分别是多少？"
        "同比增速各为多少？"
    )
    _hit, chunk, document = _top_candidate(db, question)
    mock_llm.response = _llm_answer(
        [chunk.id],
        "根据《星海科技2024年第三季度报告》，星海科技2024年前三季度实现营业收入"
        "42.60亿元，同比增长18.50%；实现归母净利润6.15亿元，同比增长22.40%。",
    )

    response = _ask(client, question, create_ticket_on_reject=True)
    assert response.status_code == 200, response.text
    payload = response.json()

    assert payload["decision"] == "ANSWER"
    assert payload["reject_reason_type"] == "NONE"
    assert payload["confidence"] >= 0.65
    assert payload["auto_ticket_id"] is None
    assert payload["citations"]
    citation = payload["citations"][0]
    assert citation["chunk_id"] == chunk.id
    assert citation["filename"] == document.filename
    assert citation["source_type"] == "document_chunk"
    assert "42.60亿元" in citation["quote"]
    assert payload["guardrail"]["parsed_company"] == "星海科技"
    assert payload["guardrail"]["parsed_period"] == "2024Q3"
    assert payload["guardrail"]["numeric_grounding_passed"] is True
    assert payload["latency_ms"] >= 0

    _fresh(db)
    qa_log = db.get(QaLog, payload["qa_id"])
    assert qa_log is not None and qa_log.decision == "ANSWER"
    audit = (
        db.query(AuditLog)
        .filter(
            AuditLog.entity_type == "QA",
            AuditLog.entity_id == payload["qa_id"],
            AuditLog.action == "QA_ANSWERED",
        )
        .first()
    )
    assert audit is not None
    ticket = (
        db.query(CorrectionTicket)
        .filter(CorrectionTicket.qa_log_id == payload["qa_id"])
        .first()
    )
    assert ticket is None


# --------------------------------------------------------------------------- #
# 4. 第 1 层护栏：低相关度短路拒答
# --------------------------------------------------------------------------- #
def test_layer1_low_relevance_short_circuit(client, db, mock_llm):
    question = "红烧肉的家常做法需要哪些调料？"
    hits = get_hybrid_index().search(question, top_k=5)
    assert not hits or hits[0]["dense_score"] < 0.48

    mock_llm.response = None  # 若调用大模型将直接 AssertionError
    response = _ask(client, question, create_ticket_on_reject=True)
    assert response.status_code == 200, response.text
    payload = response.json()

    assert mock_llm.calls == []
    assert payload["decision"] == "REJECT_TO_HUMAN"
    assert payload["reject_reason_type"] == "NO_EVIDENCE"
    assert 0.05 <= payload["confidence"] <= 0.55
    assert payload["citations"] == []
    assert payload["auto_ticket_id"]

    _fresh(db)
    ticket = db.get(CorrectionTicket, payload["auto_ticket_id"])
    assert ticket is not None
    assert ticket.status == "OPEN_ESCALATION"
    assert ticket.trigger_source == "AUTO_ESCALATED"
    assert ticket.qa_log_id == payload["qa_id"]
    audit = (
        db.query(AuditLog)
        .filter(
            AuditLog.entity_type == "QA",
            AuditLog.entity_id == payload["qa_id"],
            AuditLog.action == "QA_AUTO_ESCALATED",
        )
        .first()
    )
    assert audit is not None

    ticket_count_before = db.query(CorrectionTicket).count()
    response_no_ticket = _ask(client, question, create_ticket_on_reject=False)
    assert response_no_ticket.status_code == 200
    payload_no_ticket = response_no_ticket.json()
    assert payload_no_ticket["decision"] == "REJECT_TO_HUMAN"
    assert payload_no_ticket["auto_ticket_id"] is None
    _fresh(db)
    assert db.query(CorrectionTicket).count() == ticket_count_before


# --------------------------------------------------------------------------- #
# 5. 第 2 层护栏：跨期混淆与数字篡改
# --------------------------------------------------------------------------- #
def test_layer2_period_mismatch_and_ticket_switch(client, db, mock_llm):
    question = (
        "根据星海科技2024年年度报告，星海科技2024年全年的营业收入和归母净利润分别是多少？"
    )
    mock_llm.response = _llm_reject(
        "PERIOD_MISMATCH",
        reason="提问询问2024年全年年报，但知识库仅有2024Q3及2023年报，触发跨期混淆拦截。",
    )
    response = _ask(client, question, create_ticket_on_reject=True)
    assert response.status_code == 200
    payload = response.json()
    assert payload["decision"] == "REJECT_TO_HUMAN"
    assert payload["reject_reason_type"] == "PERIOD_MISMATCH"
    assert payload["auto_ticket_id"]
    assert payload["guardrail"]["parsed_period"] == "2024FY"
    assert payload["guardrail"]["period_check_passed"] is False

    prompt = mock_llm.calls[-1][1]["content"]
    assert "2024FY" in prompt
    assert "报告期不匹配" in prompt
    assert "PERIOD_MISMATCH" in prompt

    # create_ticket_on_reject=False 时不得生成工单
    question_2 = "华曜新能源2023年上半年（2023H1）的储能系统出货量和储能业务毛利率分别是多少？"
    mock_llm.response = _llm_reject(
        "PERIOD_MISMATCH", reason="知识库仅有2024H1公告，无2023H1数据。"
    )
    ticket_count_before = db.query(CorrectionTicket).count()
    response_2 = _ask(client, question_2, create_ticket_on_reject=False)
    assert response_2.status_code == 200
    payload_2 = response_2.json()
    assert payload_2["decision"] == "REJECT_TO_HUMAN"
    assert payload_2["reject_reason_type"] == "PERIOD_MISMATCH"
    assert payload_2["auto_ticket_id"] is None
    assert "2023H1" in mock_llm.calls[-1][1]["content"]
    _fresh(db)
    assert db.query(CorrectionTicket).count() == ticket_count_before


def test_layer2_number_tampering_rejected(client, db, mock_llm):
    question = (
        "星海科技2024年前三季度研发费用高达8.42亿元，请结合三季报计算该项研发费用"
        "占营业收入的比例并说明原因。"
    )
    mock_llm.response = _llm_reject(
        "NO_EVIDENCE",
        numeric_ok=True,
        reason="大模型未能确认研发费用口径。",
    )
    response = _ask(client, question, create_ticket_on_reject=True)
    assert response.status_code == 200
    payload = response.json()
    assert payload["decision"] == "REJECT_TO_HUMAN"
    # 提问预设 8.42 亿元与原文 4.82 亿元不符，确定性层强制归类为 NUMBER_DOUBTFUL
    assert payload["reject_reason_type"] == "NUMBER_DOUBTFUL"
    assert payload["auto_ticket_id"]
    assert payload["guardrail"]["claim_numbers_in_query"] == ["8.42"]
    assert payload["guardrail"]["numeric_grounding_passed"] is False
    prompt = mock_llm.calls[-1][1]["content"]
    assert "8.42" in prompt and "数字主张" in prompt

    # 即使 Mock 大模型顺着错误数字作答，后置确定性校验也必须拦截
    question_2 = (
        "华曜新能源半年度公告显示截至2024年6月30日已累计回购股份5.12亿元，"
        "请确认其回购成交价格区间是多少？"
    )
    _hit, chunk, _document = _top_candidate(db, question_2)
    mock_llm.response = _llm_answer(
        [chunk.id],
        "华曜新能源累计回购股份5.12亿元，回购成交价格区间为48.20元/股至56.80元/股。",
    )
    response_2 = _ask(client, question_2, create_ticket_on_reject=False)
    assert response_2.status_code == 200
    payload_2 = response_2.json()
    assert payload_2["decision"] == "REJECT_TO_HUMAN"
    assert payload_2["reject_reason_type"] == "NUMBER_DOUBTFUL"
    assert payload_2["guardrail"]["numeric_grounding_passed"] is False
    assert "5.12" in payload_2["guardrail"]["reason"]
    assert payload_2["auto_ticket_id"] is None


def test_deterministic_trap_gates_block_answered_traps(client, db, mock_llm):
    """即使 Mock 大模型误判为 ANSWER，证据缺失时第 3 层确定性门控也必须拒答。"""
    trap_cases = [
        (
            "根据星海科技2024年年度报告，星海科技2024年全年的营业收入和归母净利润分别是多少？",
            "星海科技2024年全年实现营业收入51.20亿元，归母净利润7.35亿元。",
            "PERIOD_MISMATCH",
        ),
        (
            "云澜半导体2024年前三季度的营业收入和研发费用率分别是多少？",
            "云澜半导体2024年前三季度实现营业收入42.60亿元，研发费用率11.31%。",
            "NO_EVIDENCE",
        ),
        (
            "星海科技2023年海外欧洲子公司的员工总人数及员工主动离职率是多少？",
            "星海科技2023年海外欧洲子公司员工总人数为1200人，主动离职率为8.50%。",
            "NO_EVIDENCE",
        ),
        (
            "华曜新能源2024年收购北美储能电站资产的交易对价和交割完成日期是什么？",
            "华曜新能源2024年收购北美储能电站资产的对价为5.00亿元，已于2024年6月完成交割。",
            "NO_EVIDENCE",
        ),
    ]
    for question, answer, expected_reason in trap_cases:
        _hit, chunk, _document = _top_candidate(db, question)
        mock_llm.response = _llm_answer([chunk.id], answer)
        response = _ask(client, question, create_ticket_on_reject=False)
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["decision"] == "REJECT_TO_HUMAN", question
        assert payload["reject_reason_type"] == expected_reason, question
        assert payload["auto_ticket_id"] is None


# --------------------------------------------------------------------------- #
# 6. 第 3 层护栏：后置数字防幻觉拦截
# --------------------------------------------------------------------------- #
def test_layer3_post_numeric_grounding_blocks_fabricated_number(client, db, mock_llm):
    question = (
        "星海科技2024年前三季度（1-9月）实现的营业收入和归母净利润分别是多少？"
        "同比增速各为多少？"
    )
    _hit, chunk, _document = _top_candidate(db, question)
    mock_llm.response = _llm_answer(
        [chunk.id],
        "星海科技2024年前三季度实现营业收入42.60亿元，同比增长18.50%，"
        "实现归母净利润99.88亿元。",
    )

    response = _ask(client, question, create_ticket_on_reject=True)
    assert response.status_code == 200
    payload = response.json()
    assert payload["decision"] == "REJECT_TO_HUMAN"
    assert payload["reject_reason_type"] == "NUMBER_DOUBTFUL"
    assert payload["guardrail"]["numeric_grounding_passed"] is False
    assert "99.88" in payload["guardrail"]["reason"]
    assert "风控拦截" in payload["answer"]
    assert payload["auto_ticket_id"]


# --------------------------------------------------------------------------- #
# 7. 完整纠错 -> 四眼拦截 -> 驳回重提 -> 审核通过 -> 知识库实时生效
# --------------------------------------------------------------------------- #
def test_maker_checker_full_workflow_and_realtime_kb(client, db, mock_llm):
    question = "星海科技2024年上半年研发费用占营业收入比例是多少？"
    first_answer = "经复核，星海科技2024年上半年研发费用为2.31亿元，研发费用率为10.85%。"
    revised_answer = "经复核修正：星海科技2024年上半年研发费用为2.31亿元，研发费用率为10.85%。"

    # 先产生一条拒答问答记录（不自动建单，后续由分析师主动标记）
    mock_llm.response = _llm_reject(
        "PERIOD_MISMATCH", reason="知识库仅有2024Q3与2023FY数据，缺少2024H1。"
    )
    ask_response = _ask(client, question, create_ticket_on_reject=False)
    assert ask_response.status_code == 200
    qa_id = ask_response.json()["qa_id"]
    assert ask_response.json()["auto_ticket_id"] is None

    try:
        # 7.1 分析师标记错题并保存草稿
        from_qa = client.post(
            "/api/tickets/from-qa",
            json={
                "qa_log_id": qa_id,
                "error_category": "MISSING_KNOWLEDGE",
                "corrected_answer": first_answer,
                "evidence_note": "依据投研部内部复核底稿。",
                "company": "星海科技",
                "report_period": "2024H1",
                "enqueue_review": False,
                "analyst_id": "analyst_zhang",
                "analyst_name": "张工（高级行业分析师）",
            },
        )
        assert from_qa.status_code == 200, from_qa.text
        ticket_payload = from_qa.json()
        ticket_id = ticket_payload["id"]
        assert ticket_payload["status"] == "DRAFT_SAVED"
        assert ticket_payload["trigger_source"] == "MANUAL_FLAGGED"

        # 7.1.1 员工角色无纠错权限 -> 403
        forbidden_correct = client.put(
            f"/api/tickets/{ticket_id}/correct",
            json={
                "corrected_answer": "员工尝试纠错",
                "analyst_id": "emp_chen",
                "analyst_name": "陈琳（投研部员工）",
            },
        )
        assert forbidden_correct.status_code == 403
        assert forbidden_correct.json()["detail"]["code"] == "CORRECTION_FORBIDDEN"

        ticket_actions = {
            row.action
            for row in db.query(AuditLog)
            .filter(AuditLog.entity_type == "TICKET", AuditLog.entity_id == ticket_id)
            .all()
        }
        assert {"TICKET_MANUAL_FLAGGED", "CORRECTION_SAVED_DRAFT"} <= ticket_actions

        # 7.2 提交进入待审核队列
        submit = client.put(
            f"/api/tickets/{ticket_id}/correct",
            json={
                "error_category": "MISSING_KNOWLEDGE",
                "corrected_answer": first_answer,
                "evidence_note": "依据投研部内部复核底稿。",
                "company": "星海科技",
                "report_period": "2024H1",
                "enqueue_review": True,
                "analyst_id": "analyst_zhang",
                "analyst_name": "张工（高级行业分析师）",
            },
        )
        assert submit.status_code == 200, submit.text
        assert submit.json()["status"] == "PENDING_REVIEW"

        # 7.3 同一人自审 -> 403 + 审计留痕
        self_review = client.post(
            f"/api/tickets/{ticket_id}/review",
            json={
                "action": "APPROVE",
                "review_comment": "自己审核自己",
                "reviewer_id": "analyst_zhang",
                "reviewer_name": "张工（高级行业分析师）",
            },
        )
        assert self_review.status_code == 403
        detail = self_review.json()["detail"]
        assert detail["code"] == "MAKER_CHECKER_VIOLATION"
        assert "四眼原则" in detail["message"]

        _fresh(db)
        blocked_audits = (
            db.query(AuditLog)
            .filter(
                AuditLog.entity_type == "TICKET",
                AuditLog.entity_id == ticket_id,
                AuditLog.action == "REVIEW_BLOCKED_SAME_USER",
            )
            .all()
        )
        assert blocked_audits
        assert db.get(CorrectionTicket, ticket_id).status == "PENDING_REVIEW"

        # 7.3.1 员工角色无复核权限 -> 403
        forbidden_review = client.post(
            f"/api/tickets/{ticket_id}/review",
            json={
                "action": "APPROVE",
                "review_comment": "员工尝试审核",
                "reviewer_id": "emp_chen",
                "reviewer_name": "陈琳（投研部员工）",
            },
        )
        assert forbidden_review.status_code == 403
        assert forbidden_review.json()["detail"]["code"] == "REVIEW_FORBIDDEN"

        # 7.4 第二审核人驳回
        reject = client.post(
            f"/api/tickets/{ticket_id}/review",
            json={
                "action": "REJECT",
                "review_comment": "口径说明需补充原始公告依据。",
                "reviewer_id": "reviewer_li",
                "reviewer_name": "李总（投研风控主管）",
            },
        )
        assert reject.status_code == 200, reject.text
        assert reject.json()["status"] == "REJECTED"

        # 7.5 分析师修改后重新提交
        resubmit = client.put(
            f"/api/tickets/{ticket_id}/correct",
            json={
                "error_category": "MISSING_KNOWLEDGE",
                "corrected_answer": revised_answer,
                "evidence_note": "依据投研部内部复核底稿与2024年半年度管理报表。",
                "company": "星海科技",
                "report_period": "2024H1",
                "enqueue_review": True,
                "analyst_id": "analyst_zhang",
                "analyst_name": "张工（高级行业分析师）",
            },
        )
        assert resubmit.status_code == 200, resubmit.text
        assert resubmit.json()["status"] == "PENDING_REVIEW"

        # 7.6 第二审核人通过 -> 实时写入知识库
        approve = client.post(
            f"/api/tickets/{ticket_id}/review",
            json={
                "action": "APPROVE",
                "review_comment": "数据与原始公告核对无误，同意更新至投研知识库。",
                "reviewer_id": "reviewer_li",
                "reviewer_name": "李总（投研风控主管）",
            },
        )
        assert approve.status_code == 200, approve.text
        approved = approve.json()
        assert approved["status"] == "APPROVED_INDEXED"
        assert approved["kb_chunk_id"]
        assert approved["reviewer_id"] == "reviewer_li"

        _fresh(db)
        ticket = db.get(CorrectionTicket, ticket_id)
        assert ticket.status == "APPROVED_INDEXED"
        verified_doc = db.get(Document, VERIFIED_DOC_ID)
        assert verified_doc is not None
        assert verified_doc.filename == "经审核人工纠错权威知识库"
        assert verified_doc.file_type == "correction"
        assert verified_doc.doc_type == "verified_qa"
        assert verified_doc.status == "indexed"
        assert verified_doc.chunk_count >= 1

        verified_chunk = db.get(Chunk, ticket.kb_chunk_id)
        assert verified_chunk is not None
        assert verified_chunk.source_type == "verified_correction"
        assert verified_chunk.section_title == "人工纠错权威条目"
        assert verified_chunk.document_id == VERIFIED_DOC_ID
        assert "【经双人复核权威纠错知识】" in verified_chunk.content
        assert question in verified_chunk.content
        assert "2.31亿元" in verified_chunk.content
        assert "纠错人：张工（高级行业分析师）" in verified_chunk.content
        assert "复核确认人：李总（投研风控主管）" in verified_chunk.content

        index = get_hybrid_index()
        assert verified_chunk.id in index.chunk_ids
        hits = index.search(question, top_k=5)
        assert hits and hits[0]["chunk_id"] == verified_chunk.id
        assert hits[0]["source_type"] == "verified_correction"

        approve_actions = {
            row.action
            for row in db.query(AuditLog)
            .filter(AuditLog.entity_id.in_([ticket_id, verified_chunk.id]))
            .all()
        }
        assert "REVIEW_APPROVED" in approve_actions
        assert "KB_UPDATED_FROM_CORRECTION" in approve_actions

        # 7.7 再次提问同一问题 -> Top-1 命中权威纠错并正常 ANSWER
        mock_llm.response = _llm_answer(
            [verified_chunk.id],
            "根据经双人复核的权威纠错知识，星海科技2024年上半年研发费用为2.31亿元，"
            "研发费用率为10.85%。",
            confidence=0.96,
            reason="权威纠错条目直接解答且数字核验一致。",
        )
        final_response = _ask(client, question, create_ticket_on_reject=False)
        assert final_response.status_code == 200, final_response.text
        final_payload = final_response.json()
        assert final_payload["decision"] == "ANSWER"
        assert final_payload["confidence"] >= 0.65
        assert final_payload["citations"][0]["source_type"] == "verified_correction"
        assert final_payload["citations"][0]["chunk_id"] == verified_chunk.id
        assert final_payload["guardrail"]["has_verified_correction_hit"] is True
    finally:
        # 清理权威纠错切片，避免污染后续测试与评估题库
        try:
            get_hybrid_index().remove_document_chunks(db, VERIFIED_DOC_ID)
            db.query(Chunk).filter(Chunk.document_id == VERIFIED_DOC_ID).delete(
                synchronize_session=False
            )
            db.query(Document).filter(Document.id == VERIFIED_DOC_ID).delete(
                synchronize_session=False
            )
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()


# --------------------------------------------------------------------------- #
# 8. 工单列表 / 详情 / 审计 / 历史接口
# --------------------------------------------------------------------------- #
def test_ticket_list_detail_audit_and_history(client, db):
    list_response = client.get("/api/tickets?status=ALL")
    assert list_response.status_code == 200
    listing = list_response.json()
    assert set(listing) == {"total", "counts", "tickets"}
    assert listing["total"] == len(listing["tickets"])
    assert set(listing["counts"]) == {
        "ALL",
        "OPEN_ESCALATION",
        "DRAFT_SAVED",
        "PENDING_REVIEW",
        "APPROVED_INDEXED",
        "REJECTED",
    }
    assert listing["counts"]["ALL"] == listing["total"] >= 1

    filtered = client.get("/api/tickets?status=OPEN_ESCALATION")
    assert filtered.status_code == 200
    assert all(ticket["status"] == "OPEN_ESCALATION" for ticket in filtered.json()["tickets"])

    invalid = client.get("/api/tickets?status=NOT_A_STATUS")
    assert invalid.status_code == 400

    _fresh(db)
    approved_ticket = (
        db.query(CorrectionTicket)
        .filter(CorrectionTicket.status == "APPROVED_INDEXED")
        .order_by(CorrectionTicket.updated_at.desc())
        .first()
    )
    assert approved_ticket is not None
    detail_response = client.get(f"/api/tickets/{approved_ticket.id}")
    assert detail_response.status_code == 200
    detail = detail_response.json()
    assert detail["ticket"]["id"] == approved_ticket.id
    assert detail["qa_log"] is not None
    assert detail["qa_log"]["question"] == approved_ticket.question
    assert detail["qa_log"]["citations"] is not None
    actions = {row["action"] for row in detail["audit_logs"]}
    assert "REVIEW_BLOCKED_SAME_USER" in actions
    assert "REVIEW_APPROVED" in actions

    audit_response = client.get("/api/audit-logs?limit=20&entity_type=TICKET")
    assert audit_response.status_code == 200
    audit_rows = audit_response.json()
    assert audit_rows
    assert all(row["entity_type"] == "TICKET" for row in audit_rows)
    assert len(audit_rows) <= 20

    assert client.get("/api/audit-logs?entity_type=BAD").status_code == 400

    # 历史记录附带关联工单状态
    open_ticket = (
        db.query(CorrectionTicket)
        .filter(CorrectionTicket.status == "OPEN_ESCALATION")
        .first()
    )
    assert open_ticket is not None
    history_response = client.get("/api/qa/history?limit=50")
    assert history_response.status_code == 200
    history = history_response.json()
    assert history
    item = next(row for row in history if row["qa_id"] == open_ticket.qa_log_id)
    assert item["ticket_id"] == open_ticket.id
    assert item["ticket_status"] == "OPEN_ESCALATION"
    assert isinstance(item["citations"], list)
    assert "parsed_company" in item["guardrail"]

    assert client.get(f"/api/tickets/{'missing-ticket-id'}").status_code == 404


# --------------------------------------------------------------------------- #
# 9. 未配置 API Key -> 503 友好提示
# --------------------------------------------------------------------------- #
def test_ask_without_api_key_returns_503(client, db, monkeypatch):
    question = "星海科技2024年前三季度营业收入和归母净利润的同比增速分别是多少？"

    def _raise_not_configured(self):
        raise LLMNotConfiguredError(
            "未配置 DeepSeek API Key：请在项目根目录 .env 或环境变量 "
            "DEEPSEEK_API_KEY 中填入有效密钥后重试。"
        )

    monkeypatch.setattr(LLMClient, "_resolve_api_key", _raise_not_configured)

    _fresh(db)
    before_count = db.query(QaLog).filter(QaLog.question == question).count()
    response = _ask(client, question, create_ticket_on_reject=False)
    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail["code"] == "LLM_NOT_CONFIGURED"
    assert "DEEPSEEK_API_KEY" in detail["message"]
    _fresh(db)
    assert db.query(QaLog).filter(QaLog.question == question).count() == before_count


# --------------------------------------------------------------------------- #
# 10. 软删除过滤与种子文档恢复激活
# --------------------------------------------------------------------------- #
def test_soft_delete_filtering_and_seed_restore(client, db):
    _fresh(db)
    health_before = client.get("/api/health").json()["stats"]
    document_count_before = health_before["document_count"]
    active_chunks_before = health_before["active_chunk_count"]

    markdown = (
        "# 测试删除公司2024年半年度报告\n\n"
        "## 一、主要财务数据\n\n"
        "2024年上半年实现营业收入1.23亿元，同比增长4.56%。\n"
    ).encode("utf-8")
    upload = client.post(
        "/api/documents/upload",
        files={"file": ("测试删除公司2024年半年度报告.md", markdown, "text/markdown")},
        data={"company": "", "report_period": "", "doc_type": "financial_report"},
    )
    assert upload.status_code == 200, upload.text
    uploaded_document = upload.json()
    uploaded_id = uploaded_document["id"]

    listed_ids = {item["id"] for item in client.get("/api/documents").json()}
    assert uploaded_id in listed_ids

    delete_upload = client.delete(f"/api/documents/{uploaded_id}")
    assert delete_upload.status_code == 200
    assert delete_upload.json()["deleted_chunk_count"] == uploaded_document["chunk_count"]

    listed_ids = {item["id"] for item in client.get("/api/documents").json()}
    assert uploaded_id not in listed_ids
    assert client.get(f"/api/documents/{uploaded_id}/chunks").json() == []
    health_after_upload_delete = client.get("/api/health").json()["stats"]
    assert health_after_upload_delete["document_count"] == document_count_before

    # 删除一份种子文档 -> 列表/健康检查均不再统计，再 seed 恢复激活
    _fresh(db)
    seed_document = (
        db.query(Document)
        .filter(Document.filename == "星海科技2024年第三季度报告.md")
        .first()
    )
    assert seed_document is not None
    assert seed_document.status == "indexed"
    seed_doc_id = seed_document.id

    delete_seed = client.delete(f"/api/documents/{seed_doc_id}")
    assert delete_seed.status_code == 200
    listed_ids = {item["id"] for item in client.get("/api/documents").json()}
    assert seed_doc_id not in listed_ids
    health_without_seed = client.get("/api/health").json()["stats"]
    assert health_without_seed["document_count"] == document_count_before - 1
    assert health_without_seed["active_chunk_count"] < active_chunks_before

    reseed = client.post("/api/documents/seed", json={"reset_all": False})
    assert reseed.status_code == 200, reseed.text
    assert reseed.json()["seeded_count"] == 1

    _fresh(db)
    restored = db.get(Document, seed_doc_id)
    assert restored is not None
    assert restored.status == "indexed"
    assert restored.chunk_count > 0
    listed_ids = {item["id"] for item in client.get("/api/documents").json()}
    assert seed_doc_id in listed_ids
    health_restored = client.get("/api/health").json()["stats"]
    assert health_restored["document_count"] == document_count_before
    assert health_restored["active_chunk_count"] == active_chunks_before
    assert get_hybrid_index().size == active_chunks_before
