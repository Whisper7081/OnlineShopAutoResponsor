"""轻量混合检索知识库（RAG：零依赖中文 BM25 + 可选 Embedding RRF 融合）。

设计要点：
- 无外部依赖（仅标准库 + 现有 `httpx`/`pydantic`）；
- 未配置 Embedding 或远端向量服务异常时，自动静默降级为纯 BM25，绝不影响主链路。
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from pydantic import SecretStr

__all__ = [
    "BM25Index",
    "EmbeddingClient",
    "HttpEmbeddingClient",
    "HybridRetriever",
    "RagDocument",
    "RagHit",
    "cosine_similarity",
    "tokenize_zh",
]

_WORD_RE = re.compile(r"[A-Za-z0-9_]+")
_ZH_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")


def tokenize_zh(text: str) -> list[str]:
    """轻量中英文分词：英文/数字小写词 + 中文连续片段 unigram/bigram。"""
    tokens: list[str] = [m.group(0).lower() for m in _WORD_RE.finditer(text)]
    for run_match in _ZH_RUN_RE.finditer(text):
        run = run_match.group(0)
        tokens.extend(run)
        if len(run) >= 2:
            tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
    return tokens


@dataclass(frozen=True, slots=True)
class RagDocument:
    """可被检索的知识片段（规则章节、商品资料等）。"""

    doc_id: str
    title: str
    content: str
    metadata: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RagHit:
    """单条召回命中及其相关性得分。"""

    doc: RagDocument
    score: float


class BM25Index:
    """内存版 Okapi BM25 索引（标题重复加权 2 次）。"""

    def __init__(
        self,
        docs: Sequence[RagDocument],
        *,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self._docs = list(docs)
        self._k1 = k1
        self._b = b
        self._doc_freqs: list[Counter[str]] = []
        self._doc_lens: list[int] = []
        df: Counter[str] = Counter()
        for doc in self._docs:
            weighted_text = f"{doc.title}\n{doc.title}\n{doc.content}"
            toks = tokenize_zh(weighted_text)
            counts = Counter(toks)
            self._doc_freqs.append(counts)
            self._doc_lens.append(len(toks))
            for tok in counts:
                df[tok] += 1
        self._df = df
        self._avg_dl = (
            sum(self._doc_lens) / len(self._doc_lens) if self._doc_lens else 0.0
        )

    def search(self, query: str, *, top_k: int = 3) -> list[RagHit]:
        if not self._docs or top_k <= 0:
            return []
        q_tokens = tokenize_zh(query)
        if not q_tokens:
            return []
        n_docs = len(self._docs)
        avg_dl = self._avg_dl or 1.0
        hits: list[RagHit] = []
        for idx, doc in enumerate(self._docs):
            tf_map = self._doc_freqs[idx]
            dl = self._doc_lens[idx]
            score = 0.0
            for tok in q_tokens:
                tf = tf_map.get(tok, 0)
                if tf <= 0:
                    continue
                doc_freq = self._df.get(tok, 0)
                idf = math.log((n_docs - doc_freq + 0.5) / (doc_freq + 0.5) + 1.0)
                denom = tf + self._k1 * (1.0 - self._b + self._b * (dl / avg_dl))
                score += idf * (tf * (self._k1 + 1.0)) / denom
            if score > 0.0:
                hits.append(RagHit(doc=doc, score=score))
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]


class EmbeddingClient(Protocol):
    """向量生成客户端协议。"""

    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class HttpEmbeddingClient:
    """OpenAI 兼容 `POST {base_url}/embeddings` 客户端。"""

    def __init__(
        self,
        *,
        api_key: str | SecretStr,
        base_url: str,
        model: str,
        timeout: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
        self._endpoint = f"{base_url.strip().rstrip('/')}/embeddings"
        self._model = model.strip()
        self._client = httpx.AsyncClient(timeout=timeout, transport=transport)

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        headers: dict[str, str] = {}
        secret = self._api_key.get_secret_value().strip()
        if secret:
            headers["Authorization"] = f"Bearer {secret}"
        response = await self._client.post(
            self._endpoint,
            json={"model": self._model, "input": list(texts)},
            headers=headers,
        )
        if response.status_code != 200:
            raise RuntimeError(f"Embedding HTTP {response.status_code}")
        data: Any = response.json()
        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list) or len(items) != len(texts):
            raise RuntimeError("Embedding 响应结构非法")
        ordered = sorted(
            items,
            key=lambda x: int(x.get("index", 0)) if isinstance(x, Mapping) else 0,
        )
        vectors: list[list[float]] = []
        for item in ordered:
            raw_vec = item.get("embedding") if isinstance(item, Mapping) else None
            if not isinstance(raw_vec, list):
                raise RuntimeError("Embedding 向量字段非法")
            vectors.append([float(v) for v in raw_vec])
        return vectors

    async def aclose(self) -> None:
        await self._client.aclose()


class HybridRetriever:
    """BM25 + 可选 Embedding 向量 RRF（Reciprocal Rank Fusion）混合召回器。"""

    def __init__(
        self,
        embedder: EmbeddingClient | None = None,
        *,
        rrf_k: int = 60,
    ) -> None:
        self._embedder = embedder
        self._rrf_k = max(1, rrf_k)

    async def search(
        self,
        query: str,
        docs: Sequence[RagDocument],
        *,
        top_k: int = 3,
    ) -> list[RagHit]:
        q = query.strip()
        if not q or not docs or top_k <= 0:
            return []

        bm25_hits = BM25Index(docs).search(q, top_k=max(top_k * 2, 6))
        if self._embedder is None:
            return bm25_hits[:top_k]

        try:
            texts = [q, *(f"{d.title}\n{d.content}" for d in docs)]
            vectors = await self._embedder.embed(texts)
            if len(vectors) != len(texts):
                return bm25_hits[:top_k]
            q_vec = vectors[0]
            vec_scored = [
                (doc, cosine_similarity(q_vec, vectors[idx + 1]))
                for idx, doc in enumerate(docs)
            ]
            vec_scored.sort(key=lambda item: item[1], reverse=True)
            vec_hits = [
                RagHit(doc=doc, score=sim)
                for doc, sim in vec_scored[: max(top_k * 2, 6)]
                if sim > 0.0
            ]
        except Exception:
            # 向量服务不可用时静默降级为纯 BM25，不打断客服主链路
            return bm25_hits[:top_k]

        by_id: dict[str, RagDocument] = {d.doc_id: d for d in docs}
        rrf_scores: dict[str, float] = {}
        for rank, hit in enumerate(bm25_hits, start=1):
            rrf_scores[hit.doc.doc_id] = rrf_scores.get(hit.doc.doc_id, 0.0) + (
                1.0 / (self._rrf_k + rank)
            )
        for rank, hit in enumerate(vec_hits, start=1):
            rrf_scores[hit.doc.doc_id] = rrf_scores.get(hit.doc.doc_id, 0.0) + (
                1.0 / (self._rrf_k + rank)
            )
        merged = [
            RagHit(doc=by_id[doc_id], score=score)
            for doc_id, score in rrf_scores.items()
        ]
        merged.sort(key=lambda h: h.score, reverse=True)
        return merged[:top_k]
