from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from config import Settings
from core.audit import AuditEntry
from items_kb import ItemImageRecord, ItemKnowledgeRecord
from learning.models import BuyerProfile, PlaybookEntry
from main import create_app
from monitor.overview import build_overview_snapshot
from session.models import BuyerSession, SessionState
from tests.fakes import FakeLLM


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        llm_api_key="test-key",
        llm_base_url="http://llm.invalid/v1",
        llm_model="test-model",
        session_backend="memory",
        xianyu_backend="mock",
        audit_log_path=tmp_path / "audit.jsonl",
        learning_data_dir=tmp_path / "learning",
        items_data_dir=tmp_path / "items",
        learning_enabled=True,
        humanlike_typing_enabled=False,
    )


def test_overview_empty_snapshot() -> None:
    snap = build_overview_snapshot(
        entries=[],
        sessions=[],
        profiles=[],
        playbook_entries=[],
        items=[],
        days=7,
        today=date(2026, 12, 19),
    )

    assert snap.days == 7
    assert len(snap.daily) == 7
    assert snap.daily[0].date == "2026-12-13"
    assert snap.daily[-1].date == "2026-12-19"
    assert snap.auto_reply_rate == 0.0
    assert snap.sessions.total == 0
    assert snap.customers.total_profiles == 0
    assert [c.channel for c in snap.channels] == ["qq", "wecom", "wechat"]
    assert "不含闲鱼官方交易" in snap.data_note


def test_overview_aggregates_trends_reasons_channels_and_items() -> None:
    ref_today = date(2026, 12, 19)
    yesterday = ref_today - timedelta(days=1)
    entries = [
        AuditEntry(event="message.recorded", actor="agent", ts=f"{yesterday}T10:00:00"),
        AuditEntry(
            event="reply.sent",
            actor="agent",
            ts=f"{yesterday}T10:00:05",
            extra={"status": "customization_forwarded"},
        ),
        AuditEntry(
            event="agent.escalated",
            actor="agent",
            ts=f"{ref_today}T09:00:00",
            extra={"reason": "guard:price"},
        ),
        AuditEntry(
            event="agent.escalated",
            actor="agent",
            ts=f"{ref_today}T09:05:00",
            extra={"reason": "llm_error:timeout"},
        ),
        AuditEntry(event="reply.sent", actor="agent", ts=f"{ref_today}T09:10:00"),
        AuditEntry(event="reply.sent", actor="agent", ts=f"{ref_today}T09:11:00"),
        AuditEntry(
            event="reply.skipped",
            actor="agent",
            result="rate_limited",
            ts=f"{ref_today}T09:12:00",
        ),
        AuditEntry(event="monitor.alert", actor="monitor", ts=f"{ref_today}T09:15:00"),
        AuditEntry(event="qq.notify", actor="qq", result="ok", ts=f"{ref_today}T09:20:00"),
        AuditEntry(event="qq.send.failed", actor="qq", result="failed", ts=f"{ref_today}T09:21:00"),
        AuditEntry(event="qq.command", actor="qq:a", ts=f"{ref_today}T09:22:00"),
        AuditEntry(event="qq.chat", actor="qq:a", ts=f"{ref_today}T09:23:00"),
        AuditEntry(event="qq.nl.confirmed", actor="qq:a", ts=f"{ref_today}T09:24:00"),
        AuditEntry(event="wecom.notify", actor="wecom.webhook", ts=f"{ref_today}T09:30:00"),
        AuditEntry(event="wecom.notify.image", actor="wecom.bot", ts=f"{ref_today}T09:31:00"),
        AuditEntry(event="wecom.notify.failed", actor="wecom.webhook", ts=f"{ref_today}T09:32:00"),
        AuditEntry(event="wecom.command", actor="wecom:u", ts=f"{ref_today}T09:33:00"),
        AuditEntry(event="wecom.chat", actor="wecom:u", ts=f"{ref_today}T09:34:00"),
        AuditEntry(event="wecom.nl.confirmed", actor="wecom:u", ts=f"{ref_today}T09:35:00"),
        # 超出窗口的旧事件不应计入
        AuditEntry(event="reply.sent", actor="agent", ts="2026-11-01T09:00:00"),
        AuditEntry(event="message.recorded", actor="agent", ts="invalid-ts"),
    ]
    sessions = [
        BuyerSession(buyer_id="b1", state=SessionState.AUTO),
        BuyerSession(buyer_id="b2", state=SessionState.PAUSED, pause_reason="guard:price"),
        BuyerSession(buyer_id="b3", state=SessionState.CLOSED),
    ]
    old_received = (datetime.now(UTC) - timedelta(days=40)).isoformat()
    profiles = [
        BuyerProfile(
            buyer_id="b1",
            nick="买家甲",
            customizations=1,
            item_ids=("item-1", "item-2"),
            received_at=old_received,
        ),
        BuyerProfile(
            buyer_id="b2",
            nick="买家乙",
            item_ids=("item-1",),
        ),
    ]
    playbook = [
        PlaybookEntry(entry_id="p1", trigger="定制", reply="先看效果图", hits=5),
        PlaybookEntry(entry_id="p2", trigger="包邮", reply="默认包邮", hits=2),
    ]
    items = [
        ItemKnowledgeRecord(
            item_id="item-1",
            title="手工皮具钱包",
            notes="支持刻字",
            images=(
                ItemImageRecord(
                    image_id="img-1",
                    filename="a.png",
                    mime_type="image/png",
                    send_note="展示细节",
                ),
            ),
        )
    ]

    snap = build_overview_snapshot(
        entries=entries,
        sessions=sessions,
        profiles=profiles,
        playbook_entries=playbook,
        items=items,
        days=7,
        today=ref_today,
    )

    assert snap.sessions.total == 3
    assert (snap.sessions.auto, snap.sessions.paused, snap.sessions.closed) == (1, 1, 1)
    assert snap.window_totals.inbound_messages == 1
    assert snap.window_totals.auto_replies == 3
    assert snap.window_totals.customizations == 1
    assert snap.window_totals.escalations == 2
    assert snap.window_totals.rate_limited == 1
    assert snap.window_totals.alerts == 1
    assert snap.today.auto_replies == 2
    assert snap.today.escalations == 2
    assert snap.auto_reply_rate == round(3 / 5, 4)

    reason_map = {r.reason: r.count for r in snap.escalation_reasons}
    assert reason_map["价格承诺拦截"] == 1
    assert reason_map["LLM 调用失败"] == 1

    channel_map = {c.channel: c for c in snap.channels}
    assert channel_map["qq"].notify_ok == 1
    assert channel_map["qq"].notify_failed == 1
    assert channel_map["qq"].commands == 1
    assert channel_map["qq"].chat_answers == 1
    assert channel_map["qq"].nl_confirmed == 1
    assert channel_map["wecom"].notify_ok == 2
    assert channel_map["wecom"].notify_failed == 1
    assert channel_map["wecom"].commands == 1
    assert channel_map["wecom"].chat_answers == 1
    assert channel_map["wecom"].nl_confirmed == 1

    assert snap.hot_items[0].item_id == "item-1"
    assert snap.hot_items[0].title == "手工皮具钱包"
    assert snap.hot_items[0].buyer_count == 2
    assert snap.hot_items[0].has_notes is True
    assert snap.hot_items[0].image_count == 1
    assert snap.hot_items[1].item_id == "item-2"
    assert snap.hot_items[1].has_notes is False

    assert snap.customers.total_profiles == 2
    assert snap.customers.with_customization == 1
    assert snap.customers.received == 1
    assert snap.customers.deletable == 1
    assert snap.customers.playbook_entries == 2
    assert snap.customers.total_playbook_hits == 7


def test_overview_includes_wechat_metrics_and_cross_channel_conflicts() -> None:
    today = "2026-12-19"
    entries = [
        AuditEntry(
            event="wechat.notify",
            actor="wechat.notify",
            result="ok",
            ts=f"{today}T10:00:00",
        ),
        AuditEntry(
            event="wechat.notify.failed",
            actor="wechat.notify",
            result="failed",
            ts=f"{today}T10:01:00",
        ),
        AuditEntry(event="wechat.command", actor="wechat:u", result="ok", ts=f"{today}T10:02:00"),
        AuditEntry(
            event="wechat.channel.conflict",
            actor="wechat:u",
            result="blocked",
            ts=f"{today}T10:03:00",
        ),
        AuditEntry(event="qq.channel.conflict", actor="qq:u", ts=f"{today}T10:04:00"),
    ]

    snap = build_overview_snapshot(
        entries=entries,
        sessions=[],
        profiles=[],
        playbook_entries=[],
        items=[],
        days=7,
        today=date(2026, 12, 19),
    )

    channels = {row.channel: row for row in snap.channels}
    assert channels["wechat"].notify_ok == 1
    assert channels["wechat"].notify_failed == 1
    assert channels["wechat"].commands == 1
    assert channels["wechat"].conflicts == 1
    assert channels["qq"].conflicts == 1
    assert channels["wecom"].conflicts == 0


def test_monitor_overview_endpoint_and_clamping(tmp_path: Path) -> None:
    app = create_app(settings=_settings(tmp_path), llm=FakeLLM("ok"))

    with TestClient(app) as client:
        resp7 = client.get("/api/monitor/overview?days=7")
        assert resp7.status_code == 200
        data7 = resp7.json()
        assert data7["days"] == 7
        assert len(data7["daily"]) == 7
        assert "data_note" in data7

        assert client.get("/api/monitor/overview?days=0").json()["days"] == 1
        assert client.get("/api/monitor/overview?days=99").json()["days"] == 30
