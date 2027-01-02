"""捞人/告警记录派生逻辑测试（纯函数，不碰网络与 IO）。"""

from __future__ import annotations

from typing import Any

import pytest

from alerts import AlertKind, build_alerts, classify
from core.audit import AuditEntry

BASE_TS = "2026-12-10T10:00:00+00:00"


def entry(
    event: str,
    *,
    ts: str = BASE_TS,
    target: str = "buyer-1",
    msg_id: str | None = "m-1",
    summary: str = "",
    result: str = "ok",
    extra: dict[str, Any] | None = None,
) -> AuditEntry:
    return AuditEntry(
        event=event,
        actor="agent",
        target=target,
        msg_id=msg_id,
        summary=summary,
        result=result,
        extra=extra or {},
        ts=ts,
    )


@pytest.mark.parametrize(
    ("audit_entry", "expected"),
    [
        (entry("agent.escalated", summary="guard:price_promise"), AlertKind.ESCALATION),
        (entry("qq.notify", extra={"kind": "customization"}), AlertKind.CUSTOMIZATION),
        (entry("qq.notify.image", extra={"kind": "customization"}), AlertKind.CUSTOMIZATION),
        (entry("qq.notify", extra={"kind": "escalation"}), AlertKind.ESCALATION),
        (entry("qq.notify", extra={"kind": "alert"}), AlertKind.ALERT),
        (entry("qq.send.failed"), AlertKind.ALERT),
        (entry("llm.failover"), AlertKind.SYSTEM),
        (entry("worker.error"), AlertKind.SYSTEM),
        (entry("qq.ws.error"), AlertKind.SYSTEM),
        (entry("message.recorded"), None),
        (entry("reply.sent"), None),
        (entry("agent.escalated2"), None),
    ],
)
def test_classify(audit_entry: AuditEntry, expected: AlertKind | None) -> None:
    assert classify(audit_entry) is expected


def test_unknown_notify_kind_is_dropped() -> None:
    assert classify(entry("qq.notify", extra={"kind": "unknown"})) is None
    assert classify(entry("qq.notify")) is None


def test_system_excluded_by_default() -> None:
    entries = [entry("llm.failover"), entry("agent.escalated")]

    count, alerts = build_alerts(entries)

    assert count == 1
    assert alerts[0].kind is AlertKind.ESCALATION

    count_all, alerts_all = build_alerts(entries, include_system=True)
    assert count_all == 2
    assert {item.kind for item in alerts_all} == {AlertKind.ESCALATION, AlertKind.SYSTEM}


@pytest.mark.parametrize(
    ("kind", "expected_event"),
    [
        (AlertKind.ESCALATION, "agent.escalated"),
        (AlertKind.CUSTOMIZATION, "qq.notify"),
        (AlertKind.ALERT, "qq.send.failed"),
    ],
)
def test_kind_filter(kind: AlertKind, expected_event: str) -> None:
    entries = [
        entry("agent.escalated"),
        entry("qq.notify", extra={"kind": "customization"}),
        entry("qq.send.failed"),
    ]

    count, alerts = build_alerts(entries, kind=kind)

    assert count == 1
    assert alerts[0].kind is kind
    assert alerts[0].event == expected_event


def test_order_count_and_limit() -> None:
    entries = [
        entry("agent.escalated", ts=f"2026-12-10T10:0{i}:00+00:00", msg_id=f"m-{i}")
        for i in range(5)
    ]

    count, alerts = build_alerts(entries, limit=2)

    assert count == 5
    assert [item.msg_id for item in alerts] == ["m-4", "m-3"]


@pytest.mark.parametrize("limit", [0, -5, 1])
def test_limit_lower_bound(limit: int) -> None:
    entries = [entry("agent.escalated", msg_id="m-1"), entry("agent.escalated", msg_id="m-2")]

    count, alerts = build_alerts(entries, limit=limit)

    assert count == 2
    assert len(alerts) == 1


def test_limit_upper_bound_does_not_raise() -> None:
    entries = [entry("agent.escalated")]

    count, alerts = build_alerts(entries, limit=10_000)

    assert count == 1
    assert len(alerts) == 1


def test_detail_keeps_only_strings_and_truncates() -> None:
    long_text = "x" * 500
    audit_entry = entry(
        "agent.escalated",
        extra={"reason": long_text, "count": 3, "nested": {"a": 1}, "reply": "稍等"},
    )

    _, alerts = build_alerts([audit_entry])

    detail = alerts[0].detail
    assert set(detail) == {"reason", "reply"}
    assert len(detail["reason"]) == 200
    assert detail["reply"] == "[已隐藏]"


def test_identity_fields_are_passed_through() -> None:
    audit_entry = entry(
        "agent.escalated", target="buyer-9", msg_id=None, summary="llm_error:boom", result="paused"
    )

    _, alerts = build_alerts([audit_entry])

    item = alerts[0]
    assert item.buyer_id == "buyer-9"
    assert item.msg_id is None
    assert item.summary == "llm_error:boom"
    assert item.result == "paused"
