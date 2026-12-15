"""商品资料库、多轮/跨商品 item_id 切换、发图端口与 /api/items/* 接口测试。"""

from __future__ import annotations

import base64
from collections.abc import Sequence
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent.context import ItemTracker
from agent.llm import ChatTurn
from agent.rules import ReplyRules
from config import Settings
from core.audit import InMemoryAuditLog
from items_kb import ItemKnowledgeError, ItemKnowledgeStore
from main import create_app
from pipeline import SupportAgent, extract_image_directives
from session.machine import SessionMachine
from session.store import InMemorySessionStore
from xianyu.mock import MockXianyuChannel
from xianyu.protocol import InboundMessage, ItemInfo


class _ScriptedLLM:
    def __init__(self, replies: list[str]) -> None:
        self._replies = list(replies)
        self.calls: list[list[ChatTurn]] = []

    async def complete(self, *, system: str, turns: Sequence[ChatTurn]) -> str:
        self.calls.append(list(turns))
        return self._replies.pop(0)


def test_item_knowledge_store_crud_and_matching(tmp_path: Path) -> None:
    store = ItemKnowledgeStore(tmp_path / "items")
    snap = store.upsert_snapshot(
        ItemInfo(item_id="item-a", title="亚克力定制立牌", price="39.9", description="高清双面")
    )
    assert snap.title == "亚克力定制立牌"

    saved = store.save_knowledge(
        "item-a",
        notes="厚度 5mm，支持来图定制。",
        aliases=["立牌", "A款"],
    )
    assert saved.notes == "厚度 5mm，支持来图定制。"
    assert saved.aliases == ("立牌", "A款")
    # 再次同步快照不会覆盖运营已录入的 notes / aliases
    refreshed = store.upsert_snapshot(
        ItemInfo(item_id="item-a", title="亚克力定制立牌", price="42")
    )
    assert refreshed.price == "42"
    assert refreshed.notes == "厚度 5mm，支持来图定制。"
    assert refreshed.aliases == ("立牌", "A款")

    img = store.add_image(
        "item-a",
        data=b"\x89PNG\r\n\x1a\nfake",
        mime_type="image/png",
        send_note="买家问尺寸大小时发送",
        public_url="https://cdn.example.com/size.png",
    )
    found = store.get_image_file("item-a", img.image_id)
    assert found is not None
    assert found[0].read_bytes() == b"\x89PNG\r\n\x1a\nfake"

    # 跨商品关键词唯一匹配
    store.save_knowledge("item-b", notes="金属挂件", aliases=["钥匙扣", "B款"], title="金属钥匙扣")
    assert store.match_item_in_text("请问 B款 有现货吗") == "item-b"
    assert store.match_item_in_text("立牌和钥匙扣都要") is None  # 命中多个不瞎猜

    assert store.delete_image("item-a", img.image_id) is True
    assert store.get_image_file("item-a", img.image_id) is None

    with pytest.raises(ItemKnowledgeError):
        store.add_image("item-a", data=b"x", mime_type="application/pdf", send_note="bad")


def test_extract_image_directives_strips_tags_and_caps_at_3() -> None:
    text, ids = extract_image_directives(
        "尺寸表发你参考 [SEND_IMAGE:img_1] [SEND_IMAGE:img_2] [SEND_IMAGE:img_1] "
        "[SEND_IMAGE:img_3] [SEND_IMAGE:img_4]"
    )
    assert text == "尺寸表发你参考"
    assert ids == ["img_1", "img_2", "img_3"]


@pytest.mark.asyncio
async def test_pipeline_multi_turn_cross_item_and_image_sending(tmp_path: Path) -> None:
    kb = ItemKnowledgeStore(tmp_path / "items")
    kb.save_knowledge("item-a", notes="A款尺寸 10cm", aliases=["A款"], title="A款立牌")
    img = kb.add_image(
        "item-a",
        data=b"\x89PNG\r\n\x1a\nimg",
        mime_type="image/png",
        send_note="买家问尺寸时发尺寸表",
    )
    kb.save_knowledge("item-b", notes="B款材质为铝合金", aliases=["B款"], title="B款钥匙扣")

    audit = InMemoryAuditLog()
    store = InMemorySessionStore()
    machine = SessionMachine(store, audit)
    tracker = ItemTracker()
    channel = MockXianyuChannel(
        items={
            "item-a": ItemInfo(item_id="item-a", title="A款立牌", price="39"),
            "item-b": ItemInfo(item_id="item-b", title="B款钥匙扣", price="19"),
        }
    )
    await channel.connect()
    llm = _ScriptedLLM(
        [
            "这款是标准 10cm 的。",
            f"尺寸表发给你看下哦 [SEND_IMAGE:{img.image_id}]",
            "B款采用铝合金材质。",
        ]
    )
    rules = ReplyRules(
        text="# 规则\n礼貌回复。",
        sha256="sha-kb",
        path=Path("rules.md"),
        loaded_at="2026-12-15T00:00:00Z",
    )
    agent = SupportAgent(
        settings=Settings(llm_api_key="sk-test", humanlike_typing_enabled=False),
        channel=channel,
        store=store,
        machine=machine,
        rules=rules,
        llm=llm,
        audit=audit,
        item_tracker=tracker,
        items_kb=kb,
    )

    # 第 1 轮：带 item_id=item-a
    await agent.handle(
        InboundMessage(
            msg_id="m1", buyer_id="b1", buyer_nick="买家", text="介绍一下", item_id="item-a"
        )
    )
    # 第 2 轮：不带 item_id，自动续接 item-a 并触发发图
    await agent.handle(
        InboundMessage(msg_id="m2", buyer_id="b1", buyer_nick="买家", text="发一下尺寸表")
    )
    assert channel.sent[-1][1] == "尺寸表发给你看下哦"  # 标记已剥离
    assert len(channel.sent_images) == 1
    assert channel.sent_images[0][0] == "b1"
    assert img.filename in channel.sent_images[0][1]

    # 第 3 轮：不带 item_id，口头改问 B款 -> 自动切换为 item-b，不串货
    await agent.handle(
        InboundMessage(msg_id="m3", buyer_id="b1", buyer_nick="买家", text="那B款是什么材质")
    )
    third_turns_text = "\n".join(t.content for t in llm.calls[2])
    assert "B款材质为铝合金" in third_turns_text
    assert tracker.get("b1") == "item-b"


def test_items_knowledge_api_endpoints(tmp_path: Path) -> None:
    rules_file = tmp_path / "reply-rules.md"
    rules_file.write_text("# 规则\n礼貌回复。", encoding="utf-8")
    settings = Settings(
        llm_api_key="sk-test",
        reply_rules_path=rules_file,
        audit_log_path=tmp_path / "audit.jsonl",
        items_data_dir=tmp_path / "items",
        learning_enabled=False,
        humanlike_typing_enabled=False,
    )
    channel = MockXianyuChannel(
        items={"item-99": ItemInfo(item_id="item-99", title="定制徽章", price="15")}
    )
    app = create_app(settings=settings, channel=channel)

    with TestClient(app) as client:
        assert client.get("/api/items").json() == {"count": 0, "items": []}

        # 同步闲鱼快照
        synced = client.post("/api/items/item-99/sync")
        assert synced.status_code == 200
        assert synced.json()["title"] == "定制徽章"

        # 保存文字与别名
        put_res = client.put(
            "/api/items/item-99/knowledge",
            json={"notes": "直径 58mm 马口铁", "aliases": ["徽章", "吧唧"]},
        )
        assert put_res.status_code == 200
        assert put_res.json()["aliases"] == ["徽章", "吧唧"]

        # 上传图片 + 读取预览 + 删除
        b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nhello").decode("ascii")
        up = client.post(
            "/api/items/item-99/images",
            json={
                "content_base64": f"data:image/png;base64,{b64}",
                "mime_type": "image/png",
                "send_note": "买家问背面工艺时发图",
            },
        )
        assert up.status_code == 200
        image_id = up.json()["image_id"]

        preview = client.get(f"/api/items/item-99/images/{image_id}")
        assert preview.status_code == 200
        assert preview.content == b"\x89PNG\r\n\x1a\nhello"

        listing = client.get("/api/items").json()
        assert listing["count"] == 1
        assert listing["items"][0]["has_notes"] is True
        assert listing["items"][0]["image_count"] == 1

        deleted = client.delete(f"/api/items/item-99/images/{image_id}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert client.get(f"/api/items/item-99/images/{image_id}").status_code == 404
