"""AstrBot P1-4：轻量混合检索知识库（中文 BM25 + 可选 Embedding RRF）离线测试。"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from agent.builtin_tools import build_builtin_tools
from agent.rag import (
    BM25Index,
    HttpEmbeddingClient,
    HybridRetriever,
    RagDocument,
    tokenize_zh,
)
from agent.rules import ReplyRules
from core.audit import InMemoryAuditLog
from items_kb import ItemKnowledgeStore
from main import create_app
from session.machine import SessionMachine
from session.store import InMemorySessionStore
from tests.fakes import FakeLLM
from xianyu.protocol import ItemInfo


def test_tokenize_zh_and_bm25_colloquial_retrieval() -> None:
    toks = tokenize_zh("iPhone15 能便宜吗")
    assert "iphone15" in toks
    assert "便宜" in toks

    docs = [
        RagDocument(
            doc_id="price",
            title="价格说明",
            content="店铺标价为实价，一般不接受大额议价，便宜请先咨询运营。",
        ),
        RagDocument(
            doc_id="ship",
            title="发货说明",
            content="现货订单按规则安排快递发出，禁止私自承诺具体交期。",
        ),
    ]
    index = BM25Index(docs)
    hit_price = index.search("能便宜吗 刀一下", top_k=2)
    assert hit_price and hit_price[0].doc.doc_id == "price"

    hit_ship = index.search("多久能发 快递", top_k=2)
    assert hit_ship and hit_ship[0].doc.doc_id == "ship"


@pytest.mark.asyncio
async def test_hybrid_retriever_rrf_and_fallback_on_error() -> None:
    docs = [
        RagDocument(doc_id="d1", title="退换规则", content="拆封影响二次销售不支持无理由退换。"),
        RagDocument(doc_id="d2", title="刻字定制", content="支持皮具激光刻字，需要确认文字内容。"),
    ]

    # A. 字面无重合但向量高相似 -> RRF 融合提升 d2 到首位
    def _embed_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        inputs = body["input"]
        data: list[dict[str, Any]] = []
        for idx, text in enumerate(inputs):
            if idx == 0:
                vec = [0.0, 1.0]  # query: "印名字"
            elif "刻字" in text:
                vec = [0.0, 0.99]
            else:
                vec = [1.0, 0.0]
            data.append({"index": idx, "embedding": vec})
        return httpx.Response(200, json={"data": data})

    embedder = HttpEmbeddingClient(
        api_key="k",
        base_url="https://mock.embed/v1",
        model="text-embed",
        transport=httpx.MockTransport(_embed_handler),
    )
    try:
        retriever = HybridRetriever(embedder=embedder)
        hits = await retriever.search("印名字", docs, top_k=1)
        assert hits and hits[0].doc.doc_id == "d2"
    finally:
        await embedder.aclose()

    # B. Embedding 异常时静默降级为纯 BM25，不抛异常
    class _BrokenEmbedder:
        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            raise RuntimeError("embed down")

    fallback_retriever = HybridRetriever(embedder=_BrokenEmbedder())
    fb_hits = await fallback_retriever.search("激光刻字", docs, top_k=1)
    assert fb_hits and fb_hits[0].doc.doc_id == "d2"


@pytest.mark.asyncio
async def test_builtin_tools_rag_search_and_exact_compatibility(tmp_path: Path) -> None:
    audit = InMemoryAuditLog()
    machine = SessionMachine(InMemorySessionStore(), audit)
    items_kb = ItemKnowledgeStore(tmp_path / "items")
    items_kb.upsert_snapshot(
        ItemInfo(item_id="wallet-1", title="手工头层牛皮钱包", price="199", condition="全新")
    )
    items_kb.save_knowledge("wallet-1", notes="支持免费激光刻字", aliases=["皮夹", "短款钱包"])
    items_kb.upsert_snapshot(
        ItemInfo(item_id="bag-2", title="帆布托特包", price="89", condition="全新")
    )
    rules = ReplyRules(
        text="## 价格规则\n标价为实价，不接受刀价议价。\n\n## 快递规则\n默认发中通快递。",
        sha256="x",
        path=tmp_path / "reply-rules.md",
        loaded_at="2026-12-25T00:00:00+00:00",
    )
    tools = {
        t.spec.name: t
        for t in build_builtin_tools(
            get_rules=lambda: rules,
            machine=machine,
            items_kb=items_kb,
        )
    }

    rule_hit = await tools["search_reply_rules"].run(
        {"query": "发什么快递"}, umo="u", buyer_id="b"
    )
    assert rule_hit.ok is True
    assert "快递规则" in rule_hit.output

    item_rag = await tools["get_item_knowledge"].run(
        {"query": "激光刻字皮夹"}, umo="u", buyer_id="b"
    )
    assert item_rag.ok is True
    assert "wallet-1" in item_rag.output

    item_exact = await tools["get_item_knowledge"].run(
        {"item_id": "bag-2"}, umo="u", buyer_id="b"
    )
    assert "帆布托特包" in item_exact.output

    item_missing = await tools["get_item_knowledge"].run(
        {"item_id": "no-such-item"}, umo="u", buyer_id="b"
    )
    assert "禁止编造商品属性或价格" in item_missing.output


def test_fastapi_assembles_rag_retriever(settings_factory) -> None:
    app = create_app(settings=settings_factory(), llm=FakeLLM(["ok"]))
    with TestClient(app) as client:
        assert isinstance(app.state.rag_retriever, HybridRetriever)
        assert client.get("/healthz").status_code == 200
