"""自动回复频率上限：滑动窗口与管线行为测试。"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from agent.ratelimit import SlidingWindowLimiter
from agent.rules import load_reply_rules
from config import Settings
from core.audit import InMemoryAuditLog
from pipeline import OutcomeStatus, SupportAgent
from session.machine import SessionMachine
from session.models import SessionState
from session.store import InMemorySessionStore
from tests.fakes import FakeLLM
from xianyu.mock import MockXianyuChannel
from xianyu.protocol import InboundMessage


def _inbound(msg_id: str, text: str = "你好") -> InboundMessage:
    return InboundMessage(
        msg_id=msg_id, buyer_id="buyer-1", buyer_nick="买家", text=text
    )


def test_sliding_window_limiter_counts_and_recovers() -> None:
    now = 1000.0
    limiter = SlidingWindowLimiter(2, window_seconds=60.0, clock=lambda: now)
    assert limiter.try_acquire() is True
    now = 1030.0
    assert limiter.try_acquire() is True
    assert limiter.try_acquire() is False
    # 窗口滑过第一条（1000）后恢复一个额度，第二条（1030）仍占用
    now = 1061.0
    assert limiter.try_acquire() is True
    assert limiter.try_acquire() is False


def test_sliding_window_limiter_zero_means_unlimited() -> None:
    limiter = SlidingWindowLimiter(0)
    assert all(limiter.try_acquire() for _ in range(100))


def test_sliding_window_limiter_rejects_bad_window() -> None:
    with pytest.raises(ValueError):
        SlidingWindowLimiter(1, window_seconds=0)


async def test_pipeline_skips_reply_after_rate_limit(
    settings_factory: Callable[..., Settings],
    channel: MockXianyuChannel,
    store: InMemorySessionStore,
    machine: SessionMachine,
    audit: InMemoryAuditLog,
) -> None:
    settings = settings_factory(auto_reply_rate_limit_per_minute=1)
    now = 1000.0
    limiter = SlidingWindowLimiter(1, window_seconds=60.0, clock=lambda: now)
    agent = SupportAgent(
        settings=settings,
        channel=channel,
        store=store,
        machine=machine,
        rules=load_reply_rules(settings.reply_rules_path),
        llm=FakeLLM(["第一句回复。", "第二句不应发出。"]),
        audit=audit,
        rate_limiter=limiter,
    )

    first = await agent.handle(_inbound("m-1"))
    second = await agent.handle(_inbound("m-2"))

    assert first.status is OutcomeStatus.REPLIED
    assert second.status is OutcomeStatus.RATE_LIMITED
    assert channel.sent_texts == ["第一句回复。"]
    assert "reply.skipped" in audit.events()
    # 被限流的消息仍写入会话历史，状态保持 auto，窗口滑过后自动恢复
    session = await store.get("buyer-1")
    assert session is not None
    assert session.state is SessionState.AUTO
    assert any(message.msg_id == "m-2" for message in session.messages)

    now += 61.0
    third = await agent.handle(_inbound("m-3"))
    assert third.status is OutcomeStatus.REPLIED


async def test_rate_limit_zero_never_blocks(
    settings_factory: Callable[..., Settings],
    channel: MockXianyuChannel,
    store: InMemorySessionStore,
    machine: SessionMachine,
    audit: InMemoryAuditLog,
) -> None:
    settings = settings_factory(auto_reply_rate_limit_per_minute=0)
    agent = SupportAgent(
        settings=settings,
        channel=channel,
        store=store,
        machine=machine,
        rules=load_reply_rules(settings.reply_rules_path),
        llm=FakeLLM(["一。", "二。", "三。"]),
        audit=audit,
    )
    for index in range(3):
        outcome = await agent.handle(_inbound(f"m-{index}"))
        assert outcome.status is OutcomeStatus.REPLIED
    assert len(channel.sent_texts) == 3
