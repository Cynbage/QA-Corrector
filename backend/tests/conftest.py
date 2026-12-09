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

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="qa_corrector_tests_"))
os.environ["DATA_DIR"] = str(TEST_DATA_DIR)
os.environ["DATABASE_URL"] = (
    f"sqlite:///{(TEST_DATA_DIR / 'test_app.db').as_posix()}"
)
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")


def pytest_sessionfinish(session, exitstatus) -> None:  # noqa: ARG001
    """测试结束后清理临时数据目录。"""
    shutil.rmtree(TEST_DATA_DIR, ignore_errors=True)


__all__ = ["BACKEND_DIR", "PROJECT_ROOT", "TEST_DATA_DIR"]
