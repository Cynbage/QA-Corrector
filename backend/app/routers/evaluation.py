"""20 题标准评估基准接口（Spec 01 4.5）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ..services.eval_service import (
    clear_latest_report,
    load_latest_report,
    load_questions,
    run_benchmark,
)
from ..services.llm_client import LLMClient, LLMNotConfiguredError, get_llm_client

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


@router.get("/questions")
def get_evaluation_questions() -> list[dict]:
    """返回 20 道标准评估题。"""
    return load_questions()


@router.get("/latest")
def get_latest_evaluation() -> dict:
    """读取最新评估报告；不存在时返回 has_report=false。"""
    report = load_latest_report()
    if report is None:
        return {"has_report": False}
    return {"has_report": True, "report": report}


@router.post("/reset")
def reset_latest_evaluation() -> dict:
    """删除最新评估结果，保留 20 题题库，便于重新在线运行。"""
    clear_latest_report()
    return {"has_report": False}


@router.post("/run")
def run_evaluation(
    llm_client: LLMClient = Depends(get_llm_client),
) -> dict:
    """在线运行 20 题评估并生成最新报告。"""
    try:
        report = run_benchmark(llm_client=llm_client, persist=True, mode="live")
    except LLMNotConfiguredError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "LLM_NOT_CONFIGURED",
                "message": (
                    f"{exc} 无法执行 20 题在线评估，请配置 DEEPSEEK_API_KEY 后重试。"
                ),
            },
        ) from exc
    return {"has_report": True, "report": report}


__all__ = ["router"]
