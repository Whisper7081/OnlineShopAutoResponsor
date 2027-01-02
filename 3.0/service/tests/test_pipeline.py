"""管线行为测试：幂等、状态机、护栏降级、定制话术、上下文注入。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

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


async def test_pause_during_generation_prevents_inflight_reply(
    settings_factory: Callable[..., Settings],
    channel: MockXianyuChannel,
    store: InMemorySessionStore,
    machine: SessionMachine,
    audit: InMemoryAuditLog,
) -> None:
    """LLM 生成期间被人工暂停：候选回复必须在发送前被丢弃。"""
    import asyncio

    class SlowLLM:
        async def complete(self, *, system: str, turns: list[object]) -> str:
            await asyncio.sleep(0.01)
            return "这条回复不应发出。"

    settings = settings_factory()
    agent = SupportAgent(
        settings=settings,
        channel=channel,
        store=store,
        machine=machine,
        rules=load_reply_rules(settings.reply_rules_path),
        llm=SlowLLM(),  # type: ignore[arg-type]
        audit=audit,
    )
    task = asyncio.create_task(agent.handle(inbound("m-race", "在吗")))
    await asyncio.sleep(0)
    await machine.pause("buyer-1", reason="manual", actor="desktop")
    outcome = await task
    assert outcome.status is OutcomeStatus.PAUSED_SKIPPED
    assert channel.sent_texts == []
    assert (await machine.get("buyer-1")).state is SessionState.PAUSED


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


async def test_customization_reply_comes_from_rules_section(
    settings_factory: Callable[..., Settings],
    channel: MockXianyuChannel,
    store: InMemorySessionStore,
    machine: SessionMachine,
    audit: InMemoryAuditLog,
    tmp_path: Path,
) -> None:
    """`reply-rules.md` 里有 `## 定制订单话术` 时，管线原样发送该段（§5.5 话术以文件为准）。"""
    rules_path = Path(tmp_path) / "rules-with-script.md"
    rules_path.write_text(
        SAMPLE_RULES + "\n## 定制订单话术\n图收到啦，今晚先做效果图给你看～\n",
        encoding="utf-8",
    )
    settings = settings_factory(reply_rules_path=rules_path)
    agent = SupportAgent(
        settings=settings,
        channel=channel,
        store=store,
        machine=machine,
        rules=load_reply_rules(rules_path),
        llm=FakeLLM([]),
        audit=audit,
    )

    outcome = await agent.handle(inbound("m-custom2", "想定制一个钱包"))

    assert outcome.status is OutcomeStatus.CUSTOMIZATION_FORWARDED
    assert channel.sent_texts == ["图收到啦，今晚先做效果图给你看～"]


async def test_customization_falls_back_when_section_missing(
    make_agent: MakeAgent, channel: MockXianyuChannel
) -> None:
    agent = make_agent([])

    await agent.handle(inbound("m-custom3", "想定制，改个尺寸"))

    assert channel.sent_texts == [CUSTOMIZATION_REPLY]


async def test_humanlike_typing_delay_uses_char_count(
    settings_factory: Callable[..., Settings],
    channel: MockXianyuChannel,
    store: InMemorySessionStore,
    machine: SessionMachine,
    audit: InMemoryAuditLog,
) -> None:
    """按字数算打字时间：5 字 × 10ms = 50ms，且先在 sleep 再发送。"""
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    settings = settings_factory(
        humanlike_typing_enabled=True,
        humanlike_ms_per_char=10,
        humanlike_min_delay_ms=0,
        humanlike_max_delay_ms=1000,
    )
    agent = SupportAgent(
        settings=settings,
        channel=channel,
        store=store,
        machine=machine,
        rules=load_reply_rules(settings.reply_rules_path),
        llm=FakeLLM(["你好呀朋友"]),
        audit=audit,
        sleep=fake_sleep,
    )

    await agent.handle(inbound("m-typing", "在吗"))

    assert sleeps == [pytest.approx(0.05)]


async def test_humanlike_typing_delay_clamped_to_limits(
    settings_factory: Callable[..., Settings],
    channel: MockXianyuChannel,
    store: InMemorySessionStore,
    machine: SessionMachine,
    audit: InMemoryAuditLog,
) -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    settings = settings_factory(
        humanlike_typing_enabled=True,
        humanlike_ms_per_char=1000,
        humanlike_min_delay_ms=100,
        humanlike_max_delay_ms=200,
    )
    agent = SupportAgent(
        settings=settings,
        channel=channel,
        store=store,
        machine=machine,
        rules=load_reply_rules(settings.reply_rules_path),
        llm=FakeLLM(["很长的一句话" * 5]),
        audit=audit,
        sleep=fake_sleep,
    )

    await agent.handle(inbound("m-typing2", "在吗"))

    assert sleeps == [pytest.approx(0.2)]


@pytest.mark.parametrize("ambiguous", [False, True])
async def test_history_product_context(
    make_agent: MakeAgent,
    machine: SessionMachine,
    channel: MockXianyuChannel,
    item: ItemInfo,
    ambiguous: bool,
) -> None:
    from session.models import ChatMessage, ChatRole

    channel.register_item(item)
    agent = make_agent(["我帮您看看"])
    records = [ChatMessage(role=ChatRole.BUYER, text="在吗", msg_id="old", item_id=item.item_id)]
    if ambiguous:
        records.append(
            ChatMessage(role=ChatRole.BUYER, text="还有吗", msg_id="other", item_id="another")
        )
    await machine.import_history("buyer-1", "", records)
    assert (await agent.handle(inbound("old", item_id="foreign"))).status is OutcomeStatus.DUPLICATE
    await agent.handle(inbound("followup"))
    _, turns = agent._llm.calls[0]  # type: ignore[attr-defined]
    assert (item.title in "\n".join(turn.content for turn in turns)) == (not ambiguous)
