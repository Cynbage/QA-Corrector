"""pytest 全局配置：在导入 app 之前注入独立临时数据目录与数据库。

这样测试不会污染仓库内的 ``data/app.db``、``data/index`` 与 ``data/uploads``，
同时始终使用仓库内受版本管理的 ``data/seed_docs`` 预置语料。
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="qa_corrector_tests_"))
os.environ["DATA_DIR"] = str(TEST_DATA_DIR)
os.environ["DATABASE_URL"] = (
    f"sqlite:///{(TEST_DATA_DIR / 'test_app.db').as_posix()}"
)
os.environ["EVAL_RESULTS_DIR"] = str(TEST_DATA_DIR / "eval_results")
# 测试环境显式关闭真实 Key，避免开发者本地 .env 影响确定性断言
os.environ["DEEPSEEK_API_KEY"] = ""
os.environ["DEEPSEEK_MODEL"] = "deepseek-chat"
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")


@pytest.fixture(scope="session")
def client():
    """整个测试会话共享的 FastAPI TestClient（lifespan 首次启动时初始化语料与索引）。"""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def db():
    """独立数据库会话（测试间共享同一 SQLite 库）。"""
    from app.database import SessionLocal

    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def pytest_sessionfinish(session, exitstatus) -> None:  # noqa: ARG001
    """测试结束后清理临时数据目录。"""
    shutil.rmtree(TEST_DATA_DIR, ignore_errors=True)


__all__ = ["BACKEND_DIR", "PROJECT_ROOT", "TEST_DATA_DIR"]
