"""NumPy 稠密向量 + 金融增强 BM25 持久化混合检索引擎（Spec 02 第 2 节）。

- 稠密向量：L2 归一化矩阵内积即精确余弦相似度，持久化 ``data/index/embeddings.npy``；
- 切片 ID：``data/index/chunk_ids.json``（规范要求的索引文件）；
- 补充元数据：``data/index/chunk_meta.json``（切片来源类型 / embedding_text），
  用于服务重启后恢复 BM25 语料与权威纠错加权标记，不改变规范约定的两个索引文件；
- 稀疏检索：纯 Python 金融定制 BM25Okapi（k1=1.5, b=0.75）；
- 融合打分：``0.65 * dense + 0.35 * norm_bm25``，
  ``source_type == "verified_correction"`` 且 ``dense >= 0.70`` 时 ``+0.15``（上限 1.0）。
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

from ..config import INDEX_DIR
from ..models import Chunk

EMBEDDING_DIM = 512

DENSE_WEIGHT = 0.65
BM25_WEIGHT = 0.35
VERIFIED_BOOST = 0.15
VERIFIED_DENSE_THRESHOLD = 0.70

BM25_K1 = 1.5
BM25_B = 0.75

_FINANCIAL_TOKEN_RE = re.compile(
    r"(?i)(?:[a-z]+\d+[a-z0-9]*|\d+(?:[.,]\d+)*(?:%|％)?)"
)
_CHINESE_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")


# --------------------------------------------------------------------------- #
# 金融增强分词与 BM25
# --------------------------------------------------------------------------- #
def tokenize_financial_zh(text: str) -> list[str]:
    """金融定制中文分词：数字/小数/百分比/年份季度词 + 中文单字与相邻双字 Bigram。

    示例：``"归母净利润"`` -> ``["归","母","净","利","润","归母","母净","净利","利润"]``。
    """
    if not text:
        return []
    tokens: list[str] = []
    for match in _FINANCIAL_TOKEN_RE.finditer(text):
        token = match.group(0)
        tokens.append(token.lower() if any(ch.isalpha() for ch in token) else token)
    for run in _CHINESE_RUN_RE.findall(text):
        tokens.extend(run)
        tokens.extend(run[index : index + 2] for index in range(len(run) - 1))
    return tokens


class BM25Okapi:
    """纯 Python 实现的 BM25Okapi（正 IDF 变体，避免小语料下负分影响归一化）。"""

    def __init__(
        self,
        corpus: Sequence[Sequence[str]],
        k1: float = BM25_K1,
        b: float = BM25_B,
    ) -> None:
        self.k1 = k1
        self.b = b
        self.corpus: list[list[str]] = [list(document) for document in corpus]
        self.doc_lengths: list[int] = [len(document) for document in self.corpus]
        self.doc_count = len(self.corpus)
        self.avgdl = (
            sum(self.doc_lengths) / self.doc_count if self.doc_count else 0.0
        )
        self.doc_term_freqs: list[Counter[str]] = [
            Counter(document) for document in self.corpus
        ]
        self.inverted_index: dict[str, dict[int, int]] = {}
        for doc_index, freqs in enumerate(self.doc_term_freqs):
            for term, freq in freqs.items():
                self.inverted_index.setdefault(term, {})[doc_index] = freq
        self.idf: dict[str, float] = {}
        for term, postings in self.inverted_index.items():
            doc_freq = len(postings)
            self.idf[term] = math.log(
                1.0 + (self.doc_count - doc_freq + 0.5) / (doc_freq + 0.5)
            )

    def get_scores(self, query_tokens: Sequence[str]) -> list[float]:
        scores = [0.0] * self.doc_count
        if not self.corpus or self.avgdl <= 0:
            return scores
        for term in set(query_tokens):
            idf = self.idf.get(term)
            if idf is None:
                continue
            for doc_index, freq in self.inverted_index[term].items():
                doc_len = self.doc_lengths[doc_index]
                denominator = freq + self.k1 * (
                    1.0 - self.b + self.b * doc_len / self.avgdl
                )
                if denominator <= 0:
                    continue
                scores[doc_index] += (
                    idf * freq * (self.k1 + 1.0) / denominator
                )
        return scores


# --------------------------------------------------------------------------- #
# 混合索引
# --------------------------------------------------------------------------- #
class HybridIndex:
    """线程安全的混合索引：稠密矩阵 + BM25 倒排 + 权威纠错加权。"""

    def __init__(
        self,
        index_dir: str | Path | None = None,
        embedder: Any | None = None,
    ) -> None:
        self.index_dir = Path(index_dir or INDEX_DIR)
        self.index_dir.mkdir(parents=True, exist_ok=True)
        self.embeddings_path = self.index_dir / "embeddings.npy"
        self.chunk_ids_path = self.index_dir / "chunk_ids.json"
        self.meta_path = self.index_dir / "chunk_meta.json"

        self._lock = threading.RLock()
        self._embedder = embedder

        self.embeddings: np.ndarray = np.zeros(
            (0, EMBEDDING_DIM), dtype=np.float32
        )
        self.chunk_ids: list[str] = []
        self._source_types: list[str] = []
        self._texts: list[str] = []
        self._id_to_row: dict[str, int] = {}
        self._bm25: BM25Okapi | None = None

        with self._lock:
            self._load_from_disk()

    # ------------------------------------------------------------------ #
    # 基础属性与持久化
    # ------------------------------------------------------------------ #
    @property
    def size(self) -> int:
        return len(self.chunk_ids)

    def __len__(self) -> int:
        return self.size

    def _embedder_or_default(self):
        if self._embedder is None:
            from .embedder import get_embedder

            self._embedder = get_embedder()
        return self._embedder

    def _reset_state(self) -> None:
        self.embeddings = np.zeros((0, EMBEDDING_DIM), dtype=np.float32)
        self.chunk_ids = []
        self._source_types = []
        self._texts = []
        self._id_to_row = {}
        self._bm25 = None

    def _load_from_disk(self) -> None:
        """从磁盘恢复索引；文件缺失或损坏时保持空索引（等待从数据库重建）。"""
        self._reset_state()
        if not (self.embeddings_path.exists() and self.chunk_ids_path.exists()):
            return
        try:
            embeddings = np.load(self.embeddings_path, allow_pickle=False)
            raw_ids = json.loads(self.chunk_ids_path.read_text(encoding="utf-8"))
            if (
                not isinstance(raw_ids, list)
                or embeddings.ndim != 2
                or embeddings.shape[1] != EMBEDDING_DIM
                or embeddings.shape[0] != len(raw_ids)
            ):
                return
            self.embeddings = np.ascontiguousarray(embeddings, dtype=np.float32)
            self.chunk_ids = [str(chunk_id) for chunk_id in raw_ids]
            self._source_types = ["document_chunk"] * len(self.chunk_ids)
            self._texts = [""] * len(self.chunk_ids)
            if self.meta_path.exists():
                meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
                if (
                    isinstance(meta, list)
                    and len(meta) == len(self.chunk_ids)
                    and [str(item.get("id")) for item in meta] == self.chunk_ids
                ):
                    self._source_types = [
                        str(item.get("source_type") or "document_chunk")
                        for item in meta
                    ]
                    self._texts = [
                        str(item.get("embedding_text") or "") for item in meta
                    ]
            self._reindex_map()
            self._build_bm25()
        except Exception:  # noqa: BLE001 - 索引损坏时降级为空索引
            self._reset_state()

    def _persist(self) -> None:
        """原子写入稠密向量、切片 ID 与补充元数据。"""
        temporary_embeddings = self.embeddings_path.with_name(
            f"{self.embeddings_path.name}.tmp"
        )
        with open(temporary_embeddings, "wb") as handle:
            np.save(
                handle,
                np.ascontiguousarray(self.embeddings, dtype=np.float32),
                allow_pickle=False,
            )
        os.replace(temporary_embeddings, self.embeddings_path)

        self._write_json(self.chunk_ids_path, self.chunk_ids)
        self._write_json(
            self.meta_path,
            [
                {
                    "id": chunk_id,
                    "source_type": source_type,
                    "embedding_text": text,
                }
                for chunk_id, source_type, text in zip(
                    self.chunk_ids, self._source_types, self._texts
                )
            ],
        )

    @staticmethod
    def _write_json(path: Path, payload: Any) -> None:
        temporary = path.with_name(f"{path.name}.tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        os.replace(temporary, path)

    def _reindex_map(self) -> None:
        self._id_to_row = {
            chunk_id: row for row, chunk_id in enumerate(self.chunk_ids)
        }

    def _build_bm25(self) -> None:
        if self._texts and len(self._texts) == len(self.chunk_ids):
            corpus = [tokenize_financial_zh(text) for text in self._texts]
            self._bm25 = BM25Okapi(corpus)
        else:
            self._bm25 = None

    # ------------------------------------------------------------------ #
    # 与数据库同步
    # ------------------------------------------------------------------ #
    @staticmethod
    def _active_chunks(db) -> list[Chunk]:  # noqa: ANN001
        return (
            db.query(Chunk)
            .filter(Chunk.is_active.is_(True))
            .order_by(Chunk.created_at.asc(), Chunk.chunk_index.asc())
            .all()
        )

    def rebuild_from_db(self, db) -> int:  # noqa: ANN001
        """以数据库活跃切片为唯一真源，全量重新向量化并落盘。"""
        chunks = self._active_chunks(db)
        texts = [chunk.embedding_text for chunk in chunks]
        embedder = self._embedder_or_default()
        vectors = (
            embedder.encode_passages(texts)
            if texts
            else np.zeros((0, EMBEDDING_DIM), dtype=np.float32)
        )
        with self._lock:
            self.embeddings = np.ascontiguousarray(vectors, dtype=np.float32)
            self.chunk_ids = [chunk.id for chunk in chunks]
            self._texts = texts
            self._source_types = [
                chunk.source_type or "document_chunk" for chunk in chunks
            ]
            self._reindex_map()
            self._build_bm25()
            self._persist()
        return len(chunks)

    def sync_with_db(self, db) -> int:  # noqa: ANN001
        """启动时校验内存索引与数据库活跃切片是否一致：一致则仅刷新元数据，否则重建。"""
        chunks = self._active_chunks(db)
        database_ids = [chunk.id for chunk in chunks]
        with self._lock:
            if (
                len(database_ids) == len(self.chunk_ids)
                and set(database_ids) == set(self.chunk_ids)
                and self.embeddings.shape[0] == len(database_ids)
            ):
                row_map = {
                    chunk_id: row for row, chunk_id in enumerate(self.chunk_ids)
                }
                order = [row_map[chunk_id] for chunk_id in database_ids]
                self.embeddings = np.ascontiguousarray(
                    self.embeddings[order], dtype=np.float32
                )
                self.chunk_ids = database_ids
                self._texts = [chunk.embedding_text for chunk in chunks]
                self._source_types = [
                    chunk.source_type or "document_chunk" for chunk in chunks
                ]
                self._reindex_map()
                self._build_bm25()
                self._persist()
                return len(database_ids)
        return self.rebuild_from_db(db)

    # ------------------------------------------------------------------ #
    # 增量更新
    # ------------------------------------------------------------------ #
    def add_chunks(self, db_chunks: Sequence[Any], vectors: np.ndarray) -> int:
        """增量追加/覆盖切片向量并立即落盘（无需重启即可被检索到）。"""
        chunks = list(db_chunks)
        if not chunks:
            return 0
        vectors = np.asarray(vectors, dtype=np.float32)
        if (
            vectors.ndim != 2
            or vectors.shape[0] != len(chunks)
            or vectors.shape[1] != EMBEDDING_DIM
        ):
            raise ValueError(
                f"向量维度不匹配：期望 ({len(chunks)}, {EMBEDDING_DIM})，"
                f"实际 {vectors.shape}"
            )
        with self._lock:
            appended_vectors: list[np.ndarray] = []
            for chunk, vector in zip(chunks, vectors):
                chunk_id = str(getattr(chunk, "id"))
                embedding_text = str(getattr(chunk, "embedding_text", "") or "")
                source_type = str(
                    getattr(chunk, "source_type", "document_chunk")
                    or "document_chunk"
                )
                row = self._id_to_row.get(chunk_id)
                if row is not None and row < self.embeddings.shape[0]:
                    self.embeddings[row] = vector
                    self._texts[row] = embedding_text
                    self._source_types[row] = source_type
                else:
                    appended_vectors.append(vector)
                    self.chunk_ids.append(chunk_id)
                    self._texts.append(embedding_text)
                    self._source_types.append(source_type)
            if appended_vectors:
                self.embeddings = np.vstack(
                    [self.embeddings, np.asarray(appended_vectors, dtype=np.float32)]
                )
            self._reindex_map()
            self._build_bm25()
            self._persist()
        return len(chunks)

    def remove_document_chunks(self, db, doc_id: str) -> int:  # noqa: ANN001
        """移除某文档的全部切片（软删除后同步刷新内存与磁盘索引）。"""
        if not doc_id:
            return 0
        removed_ids = {
            row[0]
            for row in db.query(Chunk.id).filter(Chunk.document_id == doc_id).all()
        }
        if not removed_ids:
            return 0
        with self._lock:
            keep_rows = [
                row
                for row, chunk_id in enumerate(self.chunk_ids)
                if chunk_id not in removed_ids
            ]
            removed_count = len(self.chunk_ids) - len(keep_rows)
            if removed_count <= 0:
                return 0
            self.embeddings = np.ascontiguousarray(
                self.embeddings[keep_rows], dtype=np.float32
            )
            self.chunk_ids = [self.chunk_ids[row] for row in keep_rows]
            self._texts = [self._texts[row] for row in keep_rows]
            self._source_types = [self._source_types[row] for row in keep_rows]
            self._reindex_map()
            self._build_bm25()
            self._persist()
        return removed_count

    def clear(self) -> None:
        """清空索引（重置演示环境时使用）。"""
        with self._lock:
            self._reset_state()
            self._persist()

    # ------------------------------------------------------------------ #
    # 检索
    # ------------------------------------------------------------------ #
    def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        """混合检索，返回按 final_score 倒序的候选切片。"""
        query = (query or "").strip()
        if not query:
            return []
        embedder = self._embedder_or_default()
        query_vector = embedder.encode_queries([query])[0]

        with self._lock:
            total = len(self.chunk_ids)
            if total == 0:
                return []
            dense_scores = np.clip(
                self.embeddings @ query_vector, 0.0, 1.0
            ).astype(np.float64)

            raw_bm25 = np.zeros(total, dtype=np.float64)
            normalized_bm25 = np.zeros(total, dtype=np.float64)
            if self._bm25 is not None:
                scores = np.asarray(
                    self._bm25.get_scores(tokenize_financial_zh(query)),
                    dtype=np.float64,
                )
                if scores.shape[0] == total:
                    raw_bm25 = scores
                    max_score = float(scores.max()) if total else 0.0
                    if max_score > 0:
                        normalized_bm25 = np.clip(
                            scores / (max_score + 1e-6), 0.0, 1.0
                        )

            hybrid_scores = (
                DENSE_WEIGHT * dense_scores + BM25_WEIGHT * normalized_bm25
            )
            final_scores = hybrid_scores.copy()
            source_types = np.asarray(
                self._source_types
                if len(self._source_types) == total
                else ["document_chunk"] * total,
                dtype=object,
            )
            boost_mask = (source_types == "verified_correction") & (
                dense_scores >= VERIFIED_DENSE_THRESHOLD
            )
            if bool(boost_mask.any()):
                final_scores[boost_mask] = np.minimum(
                    1.0, hybrid_scores[boost_mask] + VERIFIED_BOOST
                )

            limit = max(1, int(top_k))
            order = np.argsort(-final_scores, kind="stable")[:limit]
            results: list[dict[str, Any]] = []
            for row in order:
                row_index = int(row)
                results.append(
                    {
                        "chunk_id": self.chunk_ids[row_index],
                        "dense_score": float(dense_scores[row_index]),
                        "bm25_score": float(raw_bm25[row_index]),
                        "norm_bm25": float(normalized_bm25[row_index]),
                        "hybrid_score": float(hybrid_scores[row_index]),
                        "final_score": float(final_scores[row_index]),
                        "source_type": str(source_types[row_index]),
                        "verified_boost": bool(boost_mask[row_index]),
                    }
                )
            return results


_default_index: HybridIndex | None = None
_index_lock = threading.Lock()


def get_hybrid_index() -> HybridIndex:
    """获取全局单例 HybridIndex。"""
    global _default_index
    if _default_index is None:
        with _index_lock:
            if _default_index is None:
                _default_index = HybridIndex()
    return _default_index


__all__ = [
    "BM25Okapi",
    "HybridIndex",
    "tokenize_financial_zh",
    "get_hybrid_index",
    "DENSE_WEIGHT",
    "BM25_WEIGHT",
    "VERIFIED_BOOST",
    "VERIFIED_DENSE_THRESHOLD",
]
