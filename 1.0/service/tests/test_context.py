"""买家上下文测试：只读加载、脱敏、商品标题降级、ItemTracker 有界。"""

from __future__ import annotations

from agent.context import ItemTracker, SessionContextProvider, redact
from session.machine import SessionMachine
from session.store import InMemorySessionStore
from xianyu.protocol import InboundMessage, ItemInfo


def test_redact_masks_phone_email_and_long_digits() -> None:
    text = "手机号 13800138000，邮箱 a.b@example.com，订单 123456789012"

    masked = redact(text)

    assert "13800138000" not in masked
    assert "a.b@example.com" not in masked
    assert "123456789012" not in masked
    assert masked.count("***") >= 3
    assert "手机号" in masked  # 结构保留，只是值被遮掉


def test_item_tracker_is_bounded() -> None:
    tracker = ItemTracker(limit=2)
    tracker.remember("b1", "item-1")
    tracker.remember("b2", "item-2")
    tracker.remember("b3", "item-3")

    assert tracker.get("b1") is None  # 最旧的被淘汰
    assert tracker.get("b3") == "item-3"


async def test_unknown_buyer_returns_none(store: InMemorySessionStore) -> None:
    provider = SessionContextProvider(store=store)

    assert await provider.load("nobody") is None


async def test_loads_state_messages_and_redacted_human_reply(
    store: InMemorySessionStore, machine: SessionMachine
) -> None:
    await machine.record_inbound(
        InboundMessage(
            msg_id="m-1",
            buyer_id="buyer-1",
            buyer_nick="小明",
            text="我的手机号 13800138000，能刻字吗",
        )
    )
    await machine.record_human_reply("buyer-1", "可以定制，邮箱 a@b.com", actor="human")
    await machine.pause("buyer-1", reason="agent_unsure", actor="agent")

    context = await SessionContextProvider(store=store).load("buyer-1")

    assert context is not None
    assert context.state == "paused"
    assert context.pause_reason == "agent_unsure"
    assert context.last_human_reply is not None
    assert "a@b.com" not in context.last_human_reply
    assert "***" in context.last_human_reply
    joined = " ".join(text for _, text in context.recent_messages)
    assert "13800138000" not in joined
    assert "***" in joined
    roles = [role for role, _ in context.recent_messages]
    assert "buyer" in roles
    assert "human" in roles


async def test_item_title_is_loaded_from_tracker(
    store: InMemorySessionStore, machine: SessionMachine
) -> None:
    await machine.record_inbound(
        InboundMessage(msg_id="m-2", buyer_id="buyer-2", buyer_nick="小红", text="在吗")
    )
    tracker = ItemTracker()
    tracker.remember("buyer-2", "item-9")

    async def lookup(item_id: str) -> ItemInfo | None:
        return ItemInfo(item_id=item_id, title="手工皮具钱包 定制刻字")

    context = await SessionContextProvider(
        store=store, tracker=tracker, item_lookup=lookup
    ).load("buyer-2")

    assert context is not None
    assert context.item_id == "item-9"
    assert context.item_title == "手工皮具钱包 定制刻字"


async def test_item_lookup_failure_degrades_to_none_title(
    store: InMemorySessionStore, machine: SessionMachine
) -> None:
    await machine.record_inbound(
        InboundMessage(msg_id="m-3", buyer_id="buyer-3", buyer_nick="小刚", text="在吗")
    )
    tracker = ItemTracker()
    tracker.remember("buyer-3", "item-9")

    async def broken_lookup(item_id: str) -> ItemInfo | None:
        raise RuntimeError("通道未连接")

    context = await SessionContextProvider(
        store=store, tracker=tracker, item_lookup=broken_lookup
    ).load("buyer-3")

    assert context is not None
    assert context.item_id == "item-9"
    assert context.item_title is None
