"""本地轻量向量编码器：BAAI/bge-small-zh-v1.5（CLS Pooling + L2 归一化）。

严格对齐 Spec 02 2.1：
- 在导入 transformers 前设置 HuggingFace 镜像端点；
- 单例懒加载 ``AutoTokenizer`` + ``AutoModel``，CPU eval + torch.no_grad；
- ``encode_queries`` 自动追加 BGE 官方检索指令前缀，``encode_passages`` 不加前缀；
- 取 ``last_hidden_state[:, 0]``（CLS），L2 归一化，输出 ``float32 (N, 512)``。
"""

from __future__ import annotations

import os

# 必须在 transformers / huggingface_hub 导入前设置镜像端点
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

import threading  # noqa: E402

import numpy as np  # noqa: E402

from ..config import settings  # noqa: E402  （加载 .env 与 HF 镜像端点，必须在 transformers 之前）

import torch  # noqa: E402  （先于 transformers 导入，避免 Windows 下 DLL 加载顺序冲突）
from transformers import AutoModel, AutoTokenizer  # noqa: E402

BGE_QUERY_INSTRUCTION = "为这个句子生成表示以用于检索相关文章："
EMBEDDING_DIM = 512


class Embedder:
    """线程安全的 BGE 向量编码器单例。"""

    def __init__(self, model_name: str | None = None) -> None:
        self.model_name = model_name or settings.embedding_model_name
        self.dim = EMBEDDING_DIM
        self._tokenizer = None
        self._model = None
        self._load_lock = threading.Lock()
        self._inference_lock = threading.Lock()

    # ------------------------------------------------------------------ #
    # 模型懒加载
    # ------------------------------------------------------------------ #
    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def _ensure_loaded(self) -> None:
        if self._model is not None:
            return
        with self._load_lock:
            if self._model is not None:
                return
            tokenizer = AutoTokenizer.from_pretrained(self.model_name)
            model = AutoModel.from_pretrained(self.model_name)
            hidden_size = int(getattr(model.config, "hidden_size", 0) or 0)
            if hidden_size and hidden_size != self.dim:
                raise ValueError(
                    f"Embedding 模型 {self.model_name} 输出维度为 {hidden_size}，"
                    f"期望 {self.dim}（BAAI/bge-small-zh-v1.5）"
                )
            model.eval()
            for parameter in model.parameters():
                parameter.requires_grad_(False)
            self._tokenizer = tokenizer
            self._model = model

    # ------------------------------------------------------------------ #
    # 编码
    # ------------------------------------------------------------------ #
    def _encode(self, texts: list[str], batch_size: int = 16) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        self._ensure_loaded()
        assert self._tokenizer is not None and self._model is not None
        batches: list[np.ndarray] = []
        with self._inference_lock, torch.no_grad():
            for start in range(0, len(texts), batch_size):
                batch = texts[start : start + batch_size]
                encoded = self._tokenizer(
                    batch,
                    padding=True,
                    truncation=True,
                    max_length=512,
                    return_tensors="pt",
                )
                outputs = self._model(**encoded)
                cls_vectors = outputs.last_hidden_state[:, 0, :]
                batches.append(cls_vectors.cpu().numpy().astype(np.float32))
        vectors = np.vstack(batches).astype(np.float32)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        norms[norms == 0] = 1e-12
        return (vectors / norms).astype(np.float32)

    def encode_queries(self, queries: list[str]) -> np.ndarray:
        """对查询编码，自动追加 BGE 官方检索指令前缀。"""
        if not queries:
            return np.zeros((0, self.dim), dtype=np.float32)
        instructed = [f"{BGE_QUERY_INSTRUCTION}{query}" for query in queries]
        return self._encode(instructed)

    def encode_passages(self, passages: list[str]) -> np.ndarray:
        """对文档切片（embedding_text）编码，不加指令前缀。"""
        if not passages:
            return np.zeros((0, self.dim), dtype=np.float32)
        return self._encode([passage if passage else "" for passage in passages])


_default_embedder: Embedder | None = None
_embedder_lock = threading.Lock()


def get_embedder() -> Embedder:
    """获取全局单例 Embedder（首次调用时创建，模型在首次编码时懒加载）。"""
    global _default_embedder
    if _default_embedder is None:
        with _embedder_lock:
            if _default_embedder is None:
                _default_embedder = Embedder()
    return _default_embedder


__all__ = [
    "BGE_QUERY_INSTRUCTION",
    "EMBEDDING_DIM",
    "Embedder",
    "get_embedder",
]
