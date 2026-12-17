"""管线与 QQ 通知的联动测试：定制转发、捞人报告、口径基准注入、通知故障隔离。"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from agent.llm import LLMError
from agent.rules import load_reply_rules
from config import Settings
from core.audit import InMemoryAuditLog
from pipeline import CUSTOMIZATION_REPLY, ESCALATION_REPLY, OutcomeStatus, SupportAgent
from session.machine import SessionMachine
from session.store import InMemorySessionStore
from tests.fakes import FakeLLM, RecordingNotifier
from xianyu.mock import MockXianyuChannel
from xianyu.protocol import InboundMessage

MakeAgent = Callable[..., SupportAgent]


@pytest.fixture()
def make_agent(
    settings_factory: Callable[..., Settings],
    channel: MockXianyuChannel,
    store: InMemorySessionStore,
    machine: SessionMachine,
    audit: InMemoryAuditLog,
) -> MakeAgent:
    def build(
        replies: list[str | Exception],
        *,
        notifier: RecordingNotifier | None = None,
        **overrides: object,
    ) -> SupportAgent:
        settings = settings_factory(**overrides)
        return SupportAgent(
            settings=settings,
            channel=channel,
            store=store,
            machine=machine,
            rules=load_reply_rules(settings.reply_rules_path),
            llm=FakeLLM(replies),
            audit=audit,
            notifier=notifier,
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
        buyer_nick="小明",
        text=text,
        item_id=item_id,
        image_urls=image_urls,
    )


async def test_customization_is_forwarded_to_qq_group(
    make_agent: MakeAgent, channel: MockXianyuChannel
) -> None:
    notifier = RecordingNotifier()
    agent = make_agent([], notifier=notifier)

    outcome = await agent.handle(
        inbound(
            "m-custom",
            "想定制刻字",
            item_id="item-9",
            image_urls=("https://img.example/1.jpg",),
        )
    )

    assert outcome.status is OutcomeStatus.CUSTOMIZATION_FORWARDED
    assert channel.sent_texts == [CUSTOMIZATION_REPLY]  # 买家侧仍是固定话术
    assert len(notifier.customizations) == 1
    notice = notifier.customizations[0]
    assert notice.buyer_id == "buyer-1"
    assert notice.buyer_nick == "小明"
    assert notice.item_id == "item-9"
    assert notice.image_urls == ("https://img.example/1.jpg",)


async def test_guard_violation_escalates_and_reports_to_qq(
    make_agent: MakeAgent,
) -> None:
    notifier = RecordingNotifier()
    agent = make_agent(["保证明天发货，绝对没问题。"], notifier=notifier)

    outcome = await agent.handle(inbound("m-guard", "能便宜点吗"))

    assert outcome.status is OutcomeStatus.ESCALATED
    assert len(notifier.escalations) == 1
    notice = notifier.escalations[0]
    assert notice.reason.startswith("guard:")
    assert notice.last_message == "能便宜点吗"
    assert notice.buyer_id == "buyer-1"


async def test_llm_error_reports_to_qq(make_agent: MakeAgent) -> None:
    notifier = RecordingNotifier()
    agent = make_agent([LLMError("upstream 502")], notifier=notifier)

    outcome = await agent.handle(inbound("m-err"))

    assert outcome.status is OutcomeStatus.ESCALATED
    assert notifier.escalations[0].reason.startswith("llm_error:")


async def test_notifier_failure_does_not_break_reply(
    make_agent: MakeAgent,
    channel: MockXianyuChannel,
    audit: InMemoryAuditLog,
) -> None:
    """捞人通知通道故障时，买家侧兜底话术照常发出，只多一条 notify.error 审计。"""
    notifier = RecordingNotifier(raise_exc=RuntimeError("qq down"))
    agent = make_agent(["保证明天发货，绝对没问题。"], notifier=notifier)

    outcome = await agent.handle(inbound("m-notify-fail", "能便宜点吗"))

    assert outcome.status is OutcomeStatus.ESCALATED
    assert channel.sent_texts == [ESCALATION_REPLY]
    assert "notify.error" in audit.events()


async def test_human_reply_is_injected_as_baseline(
    make_agent: MakeAgent, machine: SessionMachine
) -> None:
    await machine.record_human_reply(
        "buyer-1", "亲，这款可以定制，稍后给您报价格", actor="human"
    )
    agent = make_agent(["好的，稍后给您确认。"], notifier=RecordingNotifier())

    await agent.handle(inbound("m-baseline", "能刻字吗"))

    _, turns = agent._llm.calls[0]  # type: ignore[attr-defined]
    joined = "\n".join(turn.content for turn in turns)
    assert "[口径基准]" in joined
    assert "亲，这款可以定制" in joined
    assert "不得矛盾" in joined


async def test_baseline_absent_without_human_reply(make_agent: MakeAgent) -> None:
    agent = make_agent(["在的。"], notifier=RecordingNotifier())

    await agent.handle(inbound("m-no-baseline", "在吗"))

    _, turns = agent._llm.calls[0]  # type: ignore[attr-defined]
    joined = "\n".join(turn.content for turn in turns)
    assert "[口径基准]" not in joined


async def test_pipeline_works_without_notifier(make_agent: MakeAgent) -> None:
    agent = make_agent(["在的。"])

    outcome = await agent.handle(inbound("m-no-notifier", "在吗"))

    assert outcome.status is OutcomeStatus.REPLIED
