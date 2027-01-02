"""会话状态机测试.

覆盖任务契约要求的 6 类行为:
1. paused 状态下入站消息只记录, 不改状态;
2. resume 返回的历史包含 paused 期间消息与真人回复, 顺序正确且不超 history_limit;
3. 同一 msg_id 重复入站只记录一次 (幂等);
4. 状态切换与消息记录均落审计;
5. 非法流转抛 SessionTransitionError;
6. RedisSessionStore 用 fakeredis 异步实例做 save/get 往返.
"""

from __future__ import annotations

import fakeredis.aioredis
import pytest

from core.audit import InMemoryAuditLog
from session import store as store_module
from session.machine import MESSAGE_HISTORY_LIMIT, SessionMachine
from session.models import (
    BuyerSession,
    ChatMessage,
    ChatRole,
    SessionState,
    SessionTransitionError,
)
from session.store import InMemorySessionStore, RedisSessionStore
from xianyu.protocol import InboundMessage

BUYER_ID = "buyer-1"


def make_inbound(msg_id: str, text: str, buyer_id: str = BUYER_ID) -> InboundMessage:
    return InboundMessage(
        msg_id=msg_id,
        buyer_id=buyer_id,
        buyer_nick="小买家",
        text=text,
    )


def make_machine(
    *, history_limit: int = 10
) -> tuple[SessionMachine, InMemorySessionStore, InMemoryAuditLog]:
    store = InMemorySessionStore()
    audit = InMemoryAuditLog()
    machine = SessionMachine(store, audit, history_limit=history_limit)
    return machine, store, audit


async def test_get_creates_auto_session_and_persists() -> None:
    machine, store, _ = make_machine()

    session = await machine.get(BUYER_ID)

    assert session.buyer_id == BUYER_ID
    assert session.state is SessionState.AUTO
    stored = await store.get(BUYER_ID)
    assert stored is not None
    assert stored.state is SessionState.AUTO


async def test_paused_inbound_only_records_without_state_change() -> None:
    machine, store, _ = make_machine()
    paused = await machine.pause(BUYER_ID, reason="agent-unsure", actor="agent")
    assert paused.state is SessionState.PAUSED

    session = await machine.record_inbound(make_inbound("m-1", "在吗"))

    assert session.state is SessionState.PAUSED
    assert session.pause_reason == "agent-unsure"
    assert session.paused_by == "agent"
    assert [(m.role, m.text) for m in session.messages] == [(ChatRole.BUYER, "在吗")]

    stored = await store.get(BUYER_ID)
    assert stored is not None
    assert stored.state is SessionState.PAUSED
    assert len(stored.messages) == 1


async def test_resume_returns_paused_history_in_order_with_limit() -> None:
    machine, store, _ = make_machine(history_limit=4)
    await machine.record_inbound(make_inbound("m-0", "开场"))
    await machine.record_inbound(make_inbound("m-1", "想定制"))
    await machine.record_human_reply(BUYER_ID, "我先看下", actor="human:alice")
    await machine.pause(BUYER_ID, reason="handover", actor="human:alice")
    await machine.record_inbound(make_inbound("m-2", "暂停期间买家消息1"))
    await machine.record_human_reply(BUYER_ID, "真人回复中", actor="human:alice")
    await machine.record_inbound(make_inbound("m-3", "暂停期间买家消息2"))

    session, history = await machine.resume(BUYER_ID, actor="qq:admin")

    assert session.state is SessionState.AUTO
    assert session.pause_reason is None
    assert session.paused_by is None
    assert len(history) == 4
    assert [(m.role, m.text) for m in history] == [
        (ChatRole.HUMAN, "我先看下"),
        (ChatRole.BUYER, "暂停期间买家消息1"),
        (ChatRole.HUMAN, "真人回复中"),
        (ChatRole.BUYER, "暂停期间买家消息2"),
    ]
    # paused 期间的买家消息与最近真人回复都必须在恢复上下文中.
    assert history[1].msg_id == "m-2"
    assert history[3].msg_id == "m-3"

    stored = await store.get(BUYER_ID)
    assert stored is not None
    assert stored.state is SessionState.AUTO
    assert stored.pause_reason is None


async def test_duplicate_msg_id_is_recorded_once() -> None:
    machine, store, audit = make_machine()

    first = await machine.record_inbound(make_inbound("m-dup", "在吗"))
    second = await machine.record_inbound(make_inbound("m-dup", "在吗"))

    assert len(first.messages) == 1
    assert len(second.messages) == 1
    stored = await store.get(BUYER_ID)
    assert stored is not None
    assert len(stored.messages) == 1
    assert audit.events().count("message.recorded") == 1


async def test_state_transitions_write_audit_entries() -> None:
    machine, _, audit = make_machine()

    await machine.pause(BUYER_ID, reason="agent-unsure", actor="human:alice")
    await machine.resume(BUYER_ID, actor="qq:admin")
    await machine.close(BUYER_ID, actor="human:alice", reason="order-done")

    assert audit.events() == ["session.pause", "session.resume", "session.close"]

    pause_entry = audit.entries[0]
    assert pause_entry.target == BUYER_ID
    assert pause_entry.actor == "human:alice"
    assert pause_entry.extra["reason"] == "agent-unsure"
    assert pause_entry.extra["actor"] == "human:alice"
    assert pause_entry.ts

    resume_entry = audit.entries[1]
    assert resume_entry.actor == "qq:admin"
    assert resume_entry.extra["paused_by"] == "human:alice"

    close_entry = audit.entries[2]
    assert close_entry.extra["reason"] == "order-done"


async def test_message_recording_writes_audit_entries() -> None:
    machine, _, audit = make_machine()

    await machine.record_inbound(make_inbound("m-1", "你好, 想定制一个杯子"))
    await machine.record_human_reply(BUYER_ID, "稍等, 我确认下", actor="human:alice")

    assert audit.events() == ["message.recorded", "reply.human"]
    recorded = audit.entries[0]
    assert recorded.msg_id == "m-1"
    assert recorded.target == BUYER_ID
    assert "你好" not in recorded.summary
    assert "message.recorded" in recorded.summary
    human = audit.entries[1]
    assert human.actor == "human:alice"
    assert "稍等" not in human.summary
    assert "reply.human" in human.summary


async def test_resume_requires_paused_state() -> None:
    machine, _, _ = make_machine()
    await machine.get(BUYER_ID)  # AUTO

    with pytest.raises(SessionTransitionError):
        await machine.resume(BUYER_ID, actor="human:alice")


async def test_resume_twice_raises() -> None:
    machine, _, _ = make_machine()
    await machine.pause(BUYER_ID, reason="handover", actor="agent")
    await machine.resume(BUYER_ID, actor="human:alice")

    with pytest.raises(SessionTransitionError):
        await machine.resume(BUYER_ID, actor="human:alice")


async def test_pause_closed_session_raises() -> None:
    machine, _, _ = make_machine()
    await machine.close(BUYER_ID, actor="agent", reason="order-done")

    with pytest.raises(SessionTransitionError):
        await machine.pause(BUYER_ID, reason="handover", actor="agent")


async def test_closed_session_ignores_inbound_without_recording() -> None:
    machine, store, audit = make_machine()
    await machine.close(BUYER_ID, actor="agent", reason="order-done")

    session = await machine.record_inbound(make_inbound("m-1", "还在吗"))

    assert session.state is SessionState.CLOSED
    assert session.messages == []
    stored = await store.get(BUYER_ID)
    assert stored is not None
    assert stored.messages == []
    assert audit.events()[-1] == "message.ignored"
    assert audit.entries[-1].result == "skipped"


def test_buyer_session_append_recent_and_last_human_reply() -> None:
    session = BuyerSession(buyer_id=BUYER_ID)
    for index in range(5):
        session.append(
            ChatMessage(role=ChatRole.BUYER, text=f"买家{index}", msg_id=f"m-{index}"),
            limit=3,
        )

    assert len(session.messages) == 3
    assert [m.text for m in session.messages] == ["买家2", "买家3", "买家4"]
    assert [m.text for m in session.recent(2)] == ["买家3", "买家4"]
    assert session.recent(0) == []

    session.append(ChatMessage(role=ChatRole.HUMAN, text="真人1"), limit=3)

    assert [m.text for m in session.recent(2)] == ["买家4", "真人1"]
    assert session.last_human_reply is not None
    assert session.last_human_reply.text == "真人1"
    assert session.last_human_reply.to_json_dict()["role"] == "human"


def test_buyer_session_json_roundtrip() -> None:
    session = BuyerSession(
        buyer_id=BUYER_ID,
        state=SessionState.PAUSED,
        pause_reason="handover",
        paused_by="agent",
    )
    session.append(
        ChatMessage(role=ChatRole.BUYER, text="在吗", msg_id="m-1", ts="2026-11-30T05:00:00+00:00")
    )
    session.append(ChatMessage(role=ChatRole.HUMAN, text="稍等"))

    restored = BuyerSession.from_json_dict(session.to_json_dict())

    assert restored == session
    assert restored.last_human_reply is not None
    assert restored.last_human_reply.text == "稍等"


async def test_redis_session_store_roundtrip(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(store_module, "_make_client", lambda url: fake)
    store = RedisSessionStore("redis://localhost:6379/0", ttl_seconds=120)

    session = BuyerSession(
        buyer_id="buyer-9",
        state=SessionState.PAUSED,
        pause_reason="handover",
        paused_by="agent",
    )
    session.append(ChatMessage(role=ChatRole.BUYER, text="在吗", msg_id="m-1"))
    session.append(ChatMessage(role=ChatRole.HUMAN, text="稍等"))

    await store.save(session)
    loaded = await store.get("buyer-9")

    assert loaded == session
    assert loaded is not None
    assert loaded.state is SessionState.PAUSED
    assert loaded.pause_reason == "handover"
    assert loaded.messages[0].msg_id == "m-1"
    assert await store.get("missing-buyer") is None
    ttl = await fake.ttl("session:buyer-9")
    assert ttl == -1  # 人工暂停控制状态不允许静默过期

    await store.aclose()


async def test_in_memory_store_lists_sessions() -> None:
    store = InMemorySessionStore()
    await store.save(BuyerSession(buyer_id="buyer-a"))
    paused = BuyerSession(buyer_id="buyer-b", state=SessionState.PAUSED, pause_reason="handover")
    await store.save(paused)

    listed = await store.list_sessions()

    assert {item.buyer_id for item in listed} == {"buyer-a", "buyer-b"}
    # 快照语义：改列表里的对象不影响存储
    target = next(item for item in listed if item.buyer_id == "buyer-a")
    target.state = SessionState.CLOSED
    stored = await store.get("buyer-a")
    assert stored is not None and stored.state is SessionState.AUTO


async def test_redis_session_store_lists_sessions(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(store_module, "_make_client", lambda url: fake)
    store = RedisSessionStore("redis://localhost:6379/0", ttl_seconds=120)

    await store.save(BuyerSession(buyer_id="buyer-a"))
    await store.save(
        BuyerSession(buyer_id="buyer-b", state=SessionState.PAUSED, pause_reason="handover")
    )
    # 单条脏数据不得让整页列表失败
    await fake.set("session:corrupt", "{not-json")

    listed = await store.list_sessions()

    assert {item.buyer_id for item in listed} == {"buyer-a", "buyer-b"}
    await store.aclose()


async def test_machine_list_sessions_does_not_create() -> None:
    machine, store, _ = make_machine()

    assert await machine.list_sessions() == []
    assert await store.get(BUYER_ID) is None


async def test_duplicate_msg_id_still_detected_after_history_eviction() -> None:
    """历史滑窗淘汰旧消息后，旧 msg_id 再到达仍必须幂等丢弃（不能重复回复）。"""
    machine, store, audit = make_machine()
    for index in range(MESSAGE_HISTORY_LIMIT + 10):
        await machine.record_inbound(make_inbound(f"m-{index}", f"消息{index}"))
    # 最早的 m-0 已不在最近 60 条历史里
    stored = await store.get(BUYER_ID)
    assert stored is not None
    assert all(message.msg_id != "m-0" for message in stored.messages)
    assert stored.has_inbound_id("m-0")

    again = await machine.record_inbound(make_inbound("m-0", "重复消息"))
    assert len(again.messages) == MESSAGE_HISTORY_LIMIT
    assert again.has_inbound_id("m-0")
    assert audit.events().count("message.recorded") == MESSAGE_HISTORY_LIMIT + 10

    # JSON 往返后持久化去重集合仍保留
    dumped = again.to_json_dict()
    restored = BuyerSession.from_json_dict(dumped)
    assert restored.has_inbound_id("m-0")
    legacy = BuyerSession.from_json_dict({**dumped, "inbound_msg_ids": None})
    assert legacy.inbound_msg_ids == []
