"""管线行为测试：幂等、状态机、护栏降级、定制话术、上下文注入。"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from agent.llm import LLMError
from agent.rules import load_reply_rules
from config import Settings
from core.audit import InMemoryAuditLog
from pipeline import (
    CUSTOMIZATION_REPLY,
    ESCALATION_REPLY,
    OutcomeStatus,
    SupportAgent,
)
from session.machine import SessionMachine
from session.models import SessionState
from session.store import InMemorySessionStore
from tests.conftest import SAMPLE_RULES
from tests.fakes import FakeLLM
from xianyu.mock import MockXianyuChannel
from xianyu.protocol import InboundMessage, ItemInfo

MakeAgent = Callable[..., SupportAgent]


@pytest.fixture()
def make_agent(
    settings_factory: Callable[..., Settings],
    channel: MockXianyuChannel,
    store: InMemorySessionStore,
    machine: SessionMachine,
    audit: InMemoryAuditLog,
) -> MakeAgent:
    def build(replies: list[str | Exception], **overrides: object) -> SupportAgent:
        settings = settings_factory(**overrides)
        rules = load_reply_rules(settings.reply_rules_path)
        return SupportAgent(
            settings=settings,
            channel=channel,
            store=store,
            machine=machine,
            rules=rules,
            llm=FakeLLM(replies),
            audit=audit,
        )

    return build


def inbound(
    msg_id: str = "m-1",
    text: str = "这个多少钱？",
    *,
    buyer_id: str = "buyer-1",
    item_id: str | None = None,
    image_urls: tuple[str, ...] = (),
) -> InboundMessage:
    return InboundMessage(
        msg_id=msg_id,
        buyer_id=buyer_id,
        buyer_nick="买家",
        text=text,
        item_id=item_id,
        image_urls=image_urls,
    )


async def test_reply_sent_and_audited(
    make_agent: MakeAgent, channel: MockXianyuChannel, audit: InMemoryAuditLog
) -> None:
    agent = make_agent(["这款是头层牛皮，支持定制刻字。"])
    outcome = await agent.handle(inbound())

    assert outcome.status is OutcomeStatus.REPLIED
    assert channel.sent_texts == ["这款是头层牛皮，支持定制刻字。"]
    assert "reply.sent" in audit.events()


async def test_duplicate_msg_id_is_ignored(
    make_agent: MakeAgent, channel: MockXianyuChannel
) -> None:
    agent = make_agent(["第一句回复。"])
    first = await agent.handle(inbound("m-dup"))
    second = await agent.handle(inbound("m-dup"))

    assert first.status is OutcomeStatus.REPLIED
    assert second.status is OutcomeStatus.DUPLICATE
    assert len(channel.sent_texts) == 1


async def test_paused_session_records_but_never_replies(
    make_agent: MakeAgent,
    channel: MockXianyuChannel,
    machine: SessionMachine,
    audit: InMemoryAuditLog,
) -> None:
    await machine.pause("buyer-1", reason="manual", actor="desktop")
    agent = make_agent([])

    outcome = await agent.handle(inbound("m-paused", "在吗？"))

    assert outcome.status is OutcomeStatus.PAUSED_SKIPPED
    assert channel.sent_texts == []
    session = await machine.get("buyer-1")
    assert session.state is SessionState.PAUSED
    assert any(m.text == "在吗？" for m in session.messages)
    assert "reply.skipped" in audit.events()


async def test_guard_violation_escalates_instead_of_sending(
    make_agent: MakeAgent,
    channel: MockXianyuChannel,
    machine: SessionMachine,
    audit: InMemoryAuditLog,
) -> None:
    agent = make_agent(["保证明天发货，绝对没问题。"])

    outcome = await agent.handle(inbound("m-guard"))

    assert outcome.status is OutcomeStatus.ESCALATED
    assert channel.sent_texts == [ESCALATION_REPLY]
    session = await machine.get("buyer-1")
    assert session.state is SessionState.PAUSED
    assert session.pause_reason is not None
    assert session.pause_reason.startswith("guard:")
    assert "agent.escalated" in audit.events()


async def test_llm_error_escalates_to_human(
    make_agent: MakeAgent,
    channel: MockXianyuChannel,
    machine: SessionMachine,
) -> None:
    agent = make_agent([LLMError("upstream 502")])

    outcome = await agent.handle(inbound("m-llm-err"))

    assert outcome.status is OutcomeStatus.ESCALATED
    assert channel.sent_texts == [ESCALATION_REPLY]
    assert (await machine.get("buyer-1")).state is SessionState.PAUSED


async def test_closed_session_is_skipped(
    make_agent: MakeAgent, channel: MockXianyuChannel, machine: SessionMachine
) -> None:
    await machine.close("buyer-1", actor="tester", reason="done")
    agent = make_agent([])

    outcome = await agent.handle(inbound("m-closed"))

    assert outcome.status is OutcomeStatus.CLOSED_SKIPPED
    assert channel.sent_texts == []


async def test_customization_uses_fixed_script_without_llm(
    make_agent: MakeAgent, channel: MockXianyuChannel
) -> None:
    agent = make_agent([])  # 若调用 LLM 会抛 LLMError

    outcome = await agent.handle(inbound("m-custom", "我想定制一个钱包"))

    assert outcome.status is OutcomeStatus.CUSTOMIZATION_FORWARDED
    assert channel.sent_texts == [CUSTOMIZATION_REPLY]
    assert agent._llm.calls == []  # type: ignore[attr-defined]


async def test_item_info_is_injected_and_rules_used_as_system_prompt(
    make_agent: MakeAgent, channel: MockXianyuChannel, item: ItemInfo
) -> None:
    channel.register_item(item)
    agent = make_agent(["头层牛皮，可定制刻字。"], max_reply_chars=200)

    await agent.handle(inbound("m-item", "是什么材质？", item_id=item.item_id))

    system, turns = agent._llm.calls[0]  # type: ignore[attr-defined]
    assert SAMPLE_RULES in system
    assert "只依据商品详情" in system
    joined = "\n".join(turn.content for turn in turns)
    assert item.title in joined
    assert item.price in joined


async def test_missing_item_info_does_not_fabricate(
    make_agent: MakeAgent, channel: MockXianyuChannel
) -> None:
    """通道拿不到商品详情时，提示词里不得出现商品详情块，更不得编造字段。"""
    channel.items.clear()
    agent = make_agent(["稍等，我帮您确认一下商品信息。"])

    await agent.handle(inbound("m-no-item", "是什么材质？", item_id="item-404"))

    _, turns = agent._llm.calls[0]  # type: ignore[attr-defined]
    joined = "\n".join(turn.content for turn in turns)
    assert "[商品详情]" not in joined
    assert "商品ID" not in joined
