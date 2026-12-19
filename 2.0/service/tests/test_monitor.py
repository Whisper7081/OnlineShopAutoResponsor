"""经营侧监控测试：异常识别、议价频率、高频问题聚合、管线与 API 联动。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent.rules import load_reply_rules
from config import Settings
from core.audit import InMemoryAuditLog
from learning.recorder import LearningRecorder
from learning.store import LearningStore
from main import create_app
from monitor.anomalies import AnomalyKind, detect_anomalies
from monitor.bargaining import BargainingTracker, is_bargain
from monitor.questions import build_question_report, is_question, normalize_question
from monitor.service import MonitorService
from pipeline import OutcomeStatus, SupportAgent
from session.machine import SessionMachine
from session.models import SessionState
from session.store import InMemorySessionStore
from tests.fakes import FakeLLM, RecordingNotifier
from xianyu.mock import MockXianyuChannel
from xianyu.protocol import InboundMessage, ItemInfo


# ------------------------------------------------------------------ 异常识别
@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("东西收到就退款不退货哈", AnomalyKind.REFUND_NO_RETURN),
        ("我要申请仅退款", AnomalyKind.REFUND_NO_RETURN),
        ("你们虚假发货，物流五天都不动", AnomalyKind.FAKE_LOGISTICS),
        ("快递显示已签收但我没收到", AnomalyKind.FAKE_LOGISTICS),
        ("你个sb，骗子滚蛋", AnomalyKind.ABUSIVE),
        ("加我微信，走支付宝转账", AnomalyKind.OFF_PLATFORM),
        ("扫码付款就行，不走平台", AnomalyKind.OFF_PLATFORM),
    ],
)
def test_detect_anomalies_each_kind(text: str, kind: AnomalyKind) -> None:
    hits = detect_anomalies(text)

    assert any(hit.kind is kind for hit in hits)
    hit = next(hit for hit in hits if hit.kind is kind)
    assert hit.label
    assert hit.matched


def test_detect_anomalies_benign_message_has_no_hits() -> None:
    assert detect_anomalies("这款是什么材质？能便宜点吗") == ()
    assert detect_anomalies("请问退款怎么操作？") == ()
    assert detect_anomalies("") == ()


def test_detect_anomalies_can_hit_multiple_kinds() -> None:
    kinds = {hit.kind for hit in detect_anomalies("虚假发货，加我微信聊")}

    assert kinds == {AnomalyKind.FAKE_LOGISTICS, AnomalyKind.OFF_PLATFORM}


# ------------------------------------------------------------------ 议价频率
def test_bargain_keywords() -> None:
    assert is_bargain("能便宜点吗")
    assert is_bargain("包邮吗")
    assert not is_bargain("这款是什么材质")


def test_bargaining_tracker_limits_within_24h() -> None:
    tracker = BargainingTracker(window_hours=24, limit=3)
    start = datetime(2026, 12, 14, 10, 0, 0)

    for index in range(3):
        observation = tracker.observe("buyer-1", "便宜点", now=start + timedelta(minutes=index))
        assert observation.count == index + 1
        assert observation.alert is False

    fourth = tracker.observe("buyer-1", "再便宜点", now=start + timedelta(minutes=4))
    assert fourth.count == 4
    assert fourth.alert is True

    later = tracker.observe("buyer-1", "少点", now=start + timedelta(hours=30))
    assert later.count == 1
    assert later.alert is False


def test_bargaining_tracker_hydrates_history() -> None:
    tracker = BargainingTracker(window_hours=24, limit=3)
    now = datetime(2026, 12, 14, 12, 0, 0)
    tracker.hydrate(
        "buyer-1",
        [
            (now - timedelta(hours=2), "便宜点"),
            (now - timedelta(hours=1), "优惠点"),
            (now - timedelta(hours=30), "包邮吗"),  # 窗口外，不应计入
        ],
        now=now,
    )
    assert tracker.is_hydrated("buyer-1")

    observation = tracker.observe("buyer-1", "最低多少", now=now)

    assert observation.count == 3
    assert observation.alert is False


# ------------------------------------------------------------------ 监控服务
def _clock_sequence(initial: datetime) -> tuple[Callable[[], datetime], list[datetime]]:
    moments = [initial]

    def clock() -> datetime:
        return moments[0]

    return clock, moments


async def test_monitor_alerts_audit_and_notify_only() -> None:
    audit = InMemoryAuditLog()
    notifier = RecordingNotifier()
    monitor = MonitorService(audit=audit, notifier=notifier)

    notices = await monitor.observe(
        buyer_id="buyer-1",
        buyer_nick="小明",
        msg_id="m-1",
        text="加我微信聊",
    )

    assert len(notices) == 1
    assert notices[0].kind == "off_platform"
    assert notices[0].target == "buyer-1"
    assert len(notifier.alerts) == 1
    entry = next(item for item in audit.entries if item.event == "monitor.alert")
    assert entry.target == "buyer-1"
    assert entry.msg_id == "m-1"
    assert entry.result == "detected"
    assert entry.extra["kind"] == "off_platform"


async def test_monitor_throttles_repeated_alerts() -> None:
    audit = InMemoryAuditLog()
    notifier = RecordingNotifier()
    clock, moments = _clock_sequence(datetime(2026, 12, 14, 10, 0, 0))
    monitor = MonitorService(
        audit=audit, notifier=notifier, clock=clock, alert_cooldown_seconds=600
    )

    first = await monitor.observe(
        buyer_id="buyer-1", buyer_nick="小明", msg_id="m-1", text="加我微信"
    )
    second = await monitor.observe(
        buyer_id="buyer-1", buyer_nick="小明", msg_id="m-2", text="加我微信"
    )
    assert len(first) == 1
    assert second == ()
    assert len(notifier.alerts) == 1
    assert any(entry.event == "monitor.alert.suppressed" for entry in audit.entries)

    moments[0] = moments[0] + timedelta(seconds=601)
    third = await monitor.observe(
        buyer_id="buyer-1", buyer_nick="小明", msg_id="m-3", text="加我微信"
    )
    assert len(third) == 1
    assert len(notifier.alerts) == 2


async def test_monitor_bargain_frequency_alert() -> None:
    audit = InMemoryAuditLog()
    notifier = RecordingNotifier()
    clock, moments = _clock_sequence(datetime(2026, 12, 14, 10, 0, 0))
    monitor = MonitorService(audit=audit, notifier=notifier, clock=clock)

    for index in range(3):
        moments[0] = datetime(2026, 12, 14, 10, index, 0)
        assert (
            await monitor.observe(
                buyer_id="buyer-1", buyer_nick="小明", msg_id=f"m-{index}", text="便宜点"
            )
            == ()
        )

    moments[0] = datetime(2026, 12, 14, 10, 4, 0)
    notices = await monitor.observe(
        buyer_id="buyer-1", buyer_nick="小明", msg_id="m-4", text="再便宜点"
    )

    assert len(notices) == 1
    assert notices[0].kind == "bargaining"
    assert "4" in notices[0].title
    assert len(notifier.alerts) == 1


async def test_monitor_notifier_failure_is_audited_not_raised() -> None:
    audit = InMemoryAuditLog()
    monitor = MonitorService(
        audit=audit, notifier=RecordingNotifier(raise_exc=RuntimeError("qq down"))
    )

    notices = await monitor.observe(
        buyer_id="buyer-1", buyer_nick="小明", msg_id="m-1", text="加我微信"
    )

    assert len(notices) == 1
    assert any(entry.event == "monitor.notify.error" for entry in audit.entries)


async def test_monitor_hydrates_bargaining_from_journal(tmp_path: Path) -> None:
    store = LearningStore(tmp_path / "learning")
    base = datetime(2026, 12, 14, 9, 0, 0)
    recorder = LearningRecorder(store, clock=lambda: base)
    for _ in range(3):
        recorder.record(buyer_id="buyer-1", role="buyer", text="便宜点", kind="message")
    audit = InMemoryAuditLog()
    notifier = RecordingNotifier()
    monitor = MonitorService(
        audit=audit,
        notifier=notifier,
        journal_reader=store,
        clock=lambda: base + timedelta(hours=1),
    )

    notices = await monitor.observe(
        buyer_id="buyer-1", buyer_nick="小明", msg_id="m-4", text="再便宜点"
    )

    assert len(notices) == 1
    assert notices[0].kind == "bargaining"


async def test_pipeline_monitor_only_alerts_and_does_not_pause(
    settings_factory: Callable[..., Settings],
    channel: MockXianyuChannel,
    store: InMemorySessionStore,
    machine: SessionMachine,
    audit: InMemoryAuditLog,
) -> None:
    settings = settings_factory()
    notifier = RecordingNotifier()
    monitor = MonitorService(audit=audit, notifier=notifier)
    agent = SupportAgent(
        settings=settings,
        channel=channel,
        store=store,
        machine=machine,
        rules=load_reply_rules(settings.reply_rules_path),
        llm=FakeLLM(["好的。"]),
        audit=audit,
        monitor=monitor,
    )

    outcome = await agent.handle(
        InboundMessage(
            msg_id="m-bad",
            buyer_id="buyer-1",
            buyer_nick="小明",
            text="你个sb，加我微信",
        )
    )

    assert outcome.status is OutcomeStatus.REPLIED
    assert channel.sent_texts == ["好的。"]
    assert (await machine.get("buyer-1")).state is SessionState.AUTO
    assert len(notifier.alerts) >= 1
    assert "monitor.alert" in audit.events()


async def test_pipeline_survives_monitor_exception(
    settings_factory: Callable[..., Settings],
    channel: MockXianyuChannel,
    store: InMemorySessionStore,
    machine: SessionMachine,
    audit: InMemoryAuditLog,
) -> None:
    class BrokenMonitor:
        async def observe(self, **_: object) -> tuple[object, ...]:
            raise RuntimeError("monitor boom")

    settings = settings_factory()
    agent = SupportAgent(
        settings=settings,
        channel=channel,
        store=store,
        machine=machine,
        rules=load_reply_rules(settings.reply_rules_path),
        llm=FakeLLM(["好的。"]),
        audit=audit,
        monitor=BrokenMonitor(),  # type: ignore[arg-type]
    )

    outcome = await agent.handle(
        InboundMessage(msg_id="m-ok", buyer_id="buyer-1", buyer_nick="小明", text="在吗")
    )

    assert outcome.status is OutcomeStatus.REPLIED
    assert "monitor.error" in audit.events()


# ------------------------------------------------------------------ 高频问题
class _FakeJournal:
    def __init__(self, entries: dict[str, list[dict[str, object]]]) -> None:
        self._entries = entries

    def read_journal(self, day: str) -> list[dict[str, object]]:
        return list(self._entries.get(day, []))


def _question_entry(text: str, *, ts: str, buyer_id: str = "buyer-1") -> dict[str, object]:
    return {"ts": ts, "buyer_id": buyer_id, "role": "buyer", "kind": "message", "text": text}


def test_question_helpers() -> None:
    assert is_question("什么时候发货？")
    assert is_question("包邮吗")
    assert not is_question("好的")
    assert normalize_question(" 什么时候 发货？") == "什么时候发货"


def test_build_question_report_groups_and_finds_gaps() -> None:
    journal = _FakeJournal(
        {
            "2026-12-14": [
                _question_entry("能定制吗？", ts="2026-12-14T10:00:00"),
                _question_entry("什么时候发货", ts="2026-12-14T10:01:00"),
                _question_entry("什么材质", ts="2026-12-14T10:02:00"),
                _question_entry("什么材质？", ts="2026-12-14T10:03:00", buyer_id="buyer-2"),
                {"ts": "2026-12-14T10:04:00", "buyer_id": "b", "role": "agent", "text": "好的"},
            ],
            "2026-12-13": [
                _question_entry("什么材质", ts="2026-12-13T09:00:00"),
                _question_entry("在吗", ts="2026-12-13T09:01:00"),
            ],
        }
    )

    report = build_question_report(
        journal,
        days=2,
        rules_text="支持定制刻字，发货时间以详情为准",
        item_text="手工钱包，可定制刻字",
        now=datetime(2026, 12, 14, 12, 0, 0),
    )

    assert report.scanned_messages == 6
    assert report.question_messages == 6
    top = report.questions[0]
    assert top.question == "什么材质"
    assert top.count == 3
    assert top.buyer_count == 2
    assert "商品属性" in top.topics

    topics = {stat.topic: stat for stat in report.topics}
    assert topics["定制"].rules_covered is True
    assert topics["定制"].item_covered is True
    assert topics["定制"].gap is False
    assert topics["发货物流"].rules_covered is True
    assert topics["发货物流"].item_covered is False
    assert topics["发货物流"].gap is True
    assert topics["商品属性"].rules_covered is False
    assert topics["商品属性"].gap is True
    assert topics["其他"].gap is False
    gap_names = {stat.topic for stat in report.gaps}
    assert {"发货物流", "商品属性"} <= gap_names
    assert "定制" not in gap_names


# ------------------------------------------------------------------ API 联动
def test_monitor_alert_appears_in_alerts_api(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=settings_factory(),
        channel=MockXianyuChannel(),
        llm=FakeLLM(["好的。"]),
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/simulate/inbound",
            json={"msg_id": "al-m", "buyer_id": "buyer-m", "text": "加我微信聊"},
        )
        assert response.status_code == 200
        body = client.get("/api/alerts?kind=alert").json()
        assert body["count"] == 1
        alert = body["alerts"][0]
        assert alert["event"] == "monitor.alert"
        assert alert["buyer_id"] == "buyer-m"
        assert alert["msg_id"] == "al-m"
        # 仅告警：会话仍是 auto，不自动暂停
        session = client.get("/api/sessions/buyer-m").json()
        assert session["state"] == "auto"


def test_monitor_questions_api_reads_journal_and_item(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = settings_factory()
    store = LearningStore(settings.learning_data_dir)
    day = datetime.now().date().isoformat()
    stamp = datetime.now().isoformat(timespec="seconds")
    store.append_journal(
        day,
        {
            "ts": stamp,
            "buyer_id": "b1",
            "role": "buyer",
            "kind": "message",
            "text": "什么时候发货？",
        },
    )
    store.append_journal(
        day, {"ts": stamp, "buyer_id": "b2", "role": "buyer", "kind": "message", "text": "什么材质"}
    )
    store.append_journal(
        day, {"ts": stamp, "buyer_id": "b1", "role": "agent", "kind": "reply", "text": "好的"}
    )
    item = ItemInfo(
        item_id="item-1",
        title="手工钱包",
        description="头层牛皮，支持定制刻字",
        attributes={"材质": "头层牛皮"},
    )
    app = create_app(
        settings=settings, channel=MockXianyuChannel({"item-1": item}), llm=FakeLLM([])
    )

    with TestClient(app) as client:
        body = client.get("/api/monitor/questions?days=1&limit=5").json()
        assert body["days"] == 1
        assert body["scanned_messages"] == 2
        assert body["question_messages"] == 2
        assert {item["question"] for item in body["questions"]} == {"什么时候发货", "什么材质"}
        assert body["item_found"] is None

        with_item = client.get("/api/monitor/questions?days=1&limit=5&item_id=item-1").json()
        assert with_item["item_id"] == "item-1"
        assert with_item["item_found"] is True
        topics = {stat["topic"]: stat for stat in with_item["topics"]}
        assert topics["商品属性"]["item_covered"] is True
        assert topics["发货物流"]["item_covered"] is False

        missing = client.get("/api/monitor/questions?days=1&limit=5&item_id=item-404").json()
        assert missing["item_found"] is False
        assert missing["item_id"] == "item-404"

        # 参数上下限钳制，不报错
        clamped = client.get("/api/monitor/questions?days=0&limit=9999").json()
        assert clamped["days"] == 1
        assert len(clamped["questions"]) <= 100
