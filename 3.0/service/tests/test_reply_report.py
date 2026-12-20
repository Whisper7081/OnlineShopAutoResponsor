from __future__ import annotations

import pytest

from core.audit import InMemoryAuditLog
from core.channel import WECOM_PROFILE, ChannelEvent
from core.dispatcher import CommandDispatcher
from core.notify import ReplyReportBatch, ReplyReportNotice
from core.reply_report import ReplyReportAggregator
from qq.notify import QQGroupNotifier, format_reply_batch, format_reply_report
from session.machine import SessionMachine
from session.store import InMemorySessionStore
from tests.fakes import RecordingQQBotClient


class FakeSender:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def send_to(self, buyer_id: str, text: str) -> str:
        self.sent.append((buyer_id, text))
        return "remote-1"

    async def send_image_to(
        self, buyer_id: str, image_url: str, *, width: int = 0, height: int = 0
    ) -> str:
        return "image-1"


class FakeReporter:
    def __init__(self, *, raises: bool = False) -> None:
        self.notices: list[ReplyReportNotice] = []
        self.raises = raises

    async def send_reply_report(self, notice: ReplyReportNotice) -> bool:
        if self.raises:
            raise RuntimeError("reporter down")
        self.notices.append(notice)
        return True


class FakeBatchReporter:
    def __init__(self) -> None:
        self.batches: list[ReplyReportBatch] = []

    async def send_reply_batch(self, batch: ReplyReportBatch) -> bool:
        self.batches.append(batch)
        return True


def _event(text: str = "/reply buyer-1 你好") -> ChannelEvent:
    return ChannelEvent(
        channel="wecom",
        event_id="e-1",
        conversation_id="chat-1",
        sender_id="admin-1",
        text=text,
        is_group=True,
        reply_token="req-1",
        raw_type="text",
    )


def _dispatcher(reporter: FakeReporter) -> tuple[CommandDispatcher, SessionMachine]:
    audit = InMemoryAuditLog()
    machine = SessionMachine(InMemorySessionStore(), audit)
    dispatcher = CommandDispatcher(
        machine=machine,
        admin_ids=frozenset({"admin-1"}),
        audit=audit,
        sender=FakeSender(),
        profile=WECOM_PROFILE,
    )
    dispatcher.set_reporter(reporter)
    return dispatcher, machine


def test_format_reply_report_has_fields() -> None:
    text = format_reply_report(
        ReplyReportNotice(
            channel="xianyu",
            target_ref="buyer-9",
            text="马上安排发货",
            actor="agent",
            mode="auto",
        )
    )

    assert "【回复汇报】闲鱼" in text
    assert "buyer-9" in text
    assert "马上安排发货" in text
    assert "agent" in text


def test_format_reply_batch_lists_multiple_notices() -> None:
    batch = ReplyReportBatch(
        notices=(
            ReplyReportNotice(channel="xianyu", target_ref="buyer-1", text="自动回复"),
            ReplyReportNotice(
                channel="wecom",
                target_ref="buyer-2",
                text="人工代发",
                actor="wecom:admin-1",
                mode="human",
            ),
        )
    )

    text = format_reply_batch(batch)

    assert "本时段 2 条" in text
    assert "闲鱼" in text and "企业微信" in text
    assert "自动" in text and "人工" in text


@pytest.mark.asyncio
async def test_aggregator_merges_notices_into_one_batch() -> None:
    inner = FakeBatchReporter()
    aggregator = ReplyReportAggregator(inner=inner, window_seconds=60.0)

    await aggregator.send_reply_report(
        ReplyReportNotice(channel="xianyu", target_ref="buyer-1", text="a")
    )
    await aggregator.send_reply_report(
        ReplyReportNotice(channel="wecom", target_ref="buyer-2", text="b")
    )
    await aggregator.aclose()

    assert len(inner.batches) == 1
    assert [notice.target_ref for notice in inner.batches[0].notices] == [
        "buyer-1",
        "buyer-2",
    ]


@pytest.mark.asyncio
async def test_aggregator_flush_without_items_is_noop() -> None:
    inner = FakeBatchReporter()
    aggregator = ReplyReportAggregator(inner=inner, window_seconds=60.0)

    assert await aggregator.flush() is True

    assert inner.batches == []


@pytest.mark.asyncio
async def test_dispatcher_reports_human_reply() -> None:
    reporter = FakeReporter()
    dispatcher, _machine = _dispatcher(reporter)

    outcome = await dispatcher.handle(_event())

    assert outcome.handled is True
    assert len(reporter.notices) == 1
    notice = reporter.notices[0]
    assert notice.channel == "wecom"
    assert notice.target_ref == "buyer-1"
    assert notice.mode == "human"
    assert notice.actor == "wecom:admin-1"


@pytest.mark.asyncio
async def test_reporter_failure_does_not_break_command() -> None:
    reporter = FakeReporter(raises=True)
    dispatcher, machine = _dispatcher(reporter)

    outcome = await dispatcher.handle(_event())

    assert outcome.handled is True
    assert (await machine.get("buyer-1")).state.value == "paused"


@pytest.mark.asyncio
async def test_qq_notifier_sends_reply_report_to_group() -> None:
    client = RecordingQQBotClient()
    audit = InMemoryAuditLog()
    notifier = QQGroupNotifier(client=client, group_openid="group-1", audit=audit)

    ok = await notifier.send_reply_report(
        ReplyReportNotice(
            channel="wecom",
            target_ref="buyer-1",
            text="已回复买家",
            actor="wecom:admin-1",
        )
    )

    assert ok is True
    assert client.sent_texts
    assert "【回复汇报】企业微信" in client.sent_texts[0]
    entries = [e for e in audit.read_all() if e.event == "qq.notify"]
    assert entries and entries[-1].extra["kind"] == "reply_report"
