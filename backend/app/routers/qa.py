"""智能问答接口（Spec 01 4.3）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import QaLog
from ..schemas import AskRequest, AskResponse, QaHistoryItemOut
from ..services.llm_client import LLMClient, LLMNotConfiguredError, get_llm_client
from ..services.rag_service import answer_question, qa_log_to_history

router = APIRouter(prefix="/api/qa", tags=["qa"])


@router.post("/ask", response_model=AskResponse)
def ask_question(
    payload: AskRequest,
    db: Session = Depends(get_db),
    llm_client: LLMClient = Depends(get_llm_client),
) -> AskResponse:
    """执行受控 Agentic RAG 四阶段流水线并返回结构化答案。"""
    try:
        result = answer_question(
            db,
            question=payload.question,
            asker_id=payload.asker_id,
            asker_name=payload.asker_name,
            create_ticket_on_reject=payload.create_ticket_on_reject,
            llm_client=llm_client,
        )
    except LLMNotConfiguredError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "LLM_NOT_CONFIGURED",
                "message": (
                    f"{exc} 当前无法完成大模型证据核验与受控生成，"
                    "请配置 DEEPSEEK_API_KEY 后重试。"
                ),
            },
        ) from exc

    qa_log = result.qa_log
    return AskResponse(
        qa_id=qa_log.id,
        question=qa_log.question,
        decision=qa_log.decision,
        reject_reason_type=qa_log.reject_reason_type,
        answer=qa_log.answer,
        confidence=qa_log.confidence,
        citations=result.citations,
        guardrail=result.guardrail,
        auto_ticket_id=result.auto_ticket_id,
        latency_ms=qa_log.latency_ms,
        created_at=qa_log.created_at,
    )


@router.get("/history", response_model=list[QaHistoryItemOut])
def get_qa_history(
    limit: int = 30,
    db: Session = Depends(get_db),
) -> list[QaHistoryItemOut]:
    """最近问答记录（附带关联纠错工单 ID 与状态）。"""
    limit = max(1, min(200, int(limit)))
    qa_logs = (
        db.query(QaLog)
        .order_by(QaLog.created_at.desc())
        .limit(limit)
        .all()
    )
    return [qa_log_to_history(db, qa_log) for qa_log in qa_logs]


__all__ = ["router"]
