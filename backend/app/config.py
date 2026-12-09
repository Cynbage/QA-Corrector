"""全局配置：`.env` 加载、存储目录初始化、检索与护栏阈值。

重要约定：
1. 本模块必须在 ``transformers`` / ``huggingface_hub`` 之前被导入，
   以保证 HuggingFace 镜像端点 ``HF_ENDPOINT`` 在模型下载前生效。
2. ``DATA_DIR`` / ``SEED_DOCS_DIR`` 支持环境变量覆盖（便于 pytest 使用独立临时目录），
   未覆盖时默认使用仓库根目录下的 ``data/``。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# backend/app/config.py -> parents[0]=app, parents[1]=backend, parents[2]=仓库根目录
PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
BACKEND_DIR: Path = PROJECT_ROOT / "backend"

# 仅补充缺失的环境变量，不覆盖测试或部署时显式传入的值
load_dotenv(dotenv_path=PROJECT_ROOT / ".env", override=False)

# 国内网络镜像友好：若 `.env` 与环境变量均未设置，则默认使用 hf-mirror
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")


def _resolve_path(raw: str | None, default: Path) -> Path:
    """解析目录配置：相对路径统一以仓库根目录为基准。"""
    if not raw:
        return default
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = (PROJECT_ROOT / path).resolve()
    return path


# 运行时数据目录（数据库 / 上传文件 / 向量索引）
DATA_DIR: Path = _resolve_path(os.getenv("DATA_DIR"), PROJECT_ROOT / "data")
# 预置种子语料目录（属于交付物，始终默认指向仓库内 data/seed_docs）
SEED_DOCS_DIR: Path = _resolve_path(os.getenv("SEED_DOCS_DIR"), PROJECT_ROOT / "data" / "seed_docs")
UPLOADS_DIR: Path = DATA_DIR / "uploads"
INDEX_DIR: Path = DATA_DIR / "index"

for _directory in (DATA_DIR, SEED_DOCS_DIR, UPLOADS_DIR, INDEX_DIR):
    _directory.mkdir(parents=True, exist_ok=True)


def _resolve_database_url(raw: str | None) -> str:
    """将 `.env` 中的相对 SQLite 路径解析为仓库根目录下的绝对路径。"""
    if not raw:
        return f"sqlite:///{(DATA_DIR / 'app.db').as_posix()}"
    if not raw.startswith("sqlite:///"):
        return raw
    path_part = raw[len("sqlite:///") :]
    if not path_part or path_part == ":memory:":
        return raw
    candidate = Path(path_part)
    # Windows 盘符路径（如 sqlite:///D:/data/app.db）已是绝对路径
    if candidate.is_absolute() or ":" in path_part.split("/")[0]:
        return raw
    return f"sqlite:///{(PROJECT_ROOT / candidate).resolve().as_posix()}"


_DEFAULT_DEEPSEEK_KEY = "your_deepseek_api_key_here"


@dataclass(frozen=True)
class Settings:
    """环境变量与默认值集合（严格对齐 Spec 00 第 5 节）。"""

    app_name: str = "智能投研问答助手与人工纠错系统"
    api_prefix: str = "/api"

    # DeepSeek 大模型配置
    deepseek_api_key: str = field(
        default_factory=lambda: os.getenv("DEEPSEEK_API_KEY", "")
    )
    deepseek_base_url: str = field(
        default_factory=lambda: os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
    )
    deepseek_model: str = field(
        default_factory=lambda: os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
    )

    # 本地轻量 Embedding 配置
    embedding_model_name: str = field(
        default_factory=lambda: os.getenv("EMBEDDING_MODEL_NAME", "BAAI/bge-small-zh-v1.5")
    )
    hf_endpoint: str = field(
        default_factory=lambda: os.getenv("HF_ENDPOINT", "https://hf-mirror.com")
    )

    # 检索与护栏阈值
    retrieval_top_k: int = field(
        default_factory=lambda: int(os.getenv("RETRIEVAL_TOP_K", "5"))
    )
    min_retrieval_dense_score: float = field(
        default_factory=lambda: float(os.getenv("MIN_RETRIEVAL_DENSE_SCORE", "0.48"))
    )
    min_final_confidence: float = field(
        default_factory=lambda: float(os.getenv("MIN_FINAL_CONFIDENCE", "0.65"))
    )

    # 数据库与存储
    database_url: str = field(
        default_factory=lambda: _resolve_database_url(os.getenv("DATABASE_URL"))
    )
    data_dir: Path = DATA_DIR
    seed_docs_dir: Path = SEED_DOCS_DIR
    uploads_dir: Path = UPLOADS_DIR
    index_dir: Path = INDEX_DIR

    # 上传限制与跨域
    max_upload_bytes: int = 20 * 1024 * 1024
    cors_origins: tuple[str, ...] = (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    )

    @property
    def llm_configured(self) -> bool:
        """是否已配置真实可用的 DeepSeek API Key。"""
        key = (self.deepseek_api_key or "").strip()
        return bool(key) and key != _DEFAULT_DEEPSEEK_KEY


settings = Settings()

__all__ = [
    "PROJECT_ROOT",
    "BACKEND_DIR",
    "DATA_DIR",
    "SEED_DOCS_DIR",
    "UPLOADS_DIR",
    "INDEX_DIR",
    "Settings",
    "settings",
]
