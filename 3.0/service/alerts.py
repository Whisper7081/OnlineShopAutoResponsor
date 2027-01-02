"""捞人 / 告警记录。

桌面端「告警与捞人」页需要的列表，从审计流水**派生**（不另存一份，避免两套真相）：
- 捞人：`agent.escalated`，以及 QQ 侧 `qq.notify`(kind=escalation)；
- 定制转发：`qq.notify` / `qq.notify.image` 且 extra.kind=customization；
- 群告警：`qq.notify`(kind=alert) 与发送失败 `qq.send.failed`；
- 系统异常：供应商切换失败、worker 异常、学习失败、QQ token/WS 异常（默认不返回）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from core.audit import AuditEntry

DEFAULT_ALERT_LIMIT = 50
MAX_ALERT_LIMIT = 500
DETAIL_VALUE_LIMIT = 200

_NOTIFY_EVENTS: frozenset[str] = frozenset({"qq.notify", "qq.notify.image"})
_SYSTEM_EVENTS: frozenset[str] = frozenset(
    {
        "llm.failover",
        "worker.error",
        "learning.failed",
        "qq.token.failed",
        "qq.ws.error",
        "qq.ws.session_invalid",
        "monitor.error",
        "monitor.notify.error",
    }
)


class AlertKind(StrEnum):
    ESCALATION = "escalation"
    CUSTOMIZATION = "customization"
    ALERT = "alert"
    SYSTEM = "system"


@dataclass(frozen=True, slots=True)
class AlertItem:
    ts: str
    kind: AlertKind
    event: str
    buyer_id: str
    msg_id: str | None
    summary: str
    result: str
    detail: dict[str, str]


def classify(entry: AuditEntry) -> AlertKind | None:
    """把一条审计记录归类；不属于告警/捞人返回 None。"""
    event = entry.event
    if event == "agent.escalated":
        return AlertKind.ESCALATION
    if event in {"monitor.alert", "delivery.review", "notify.pending"}:
        return AlertKind.ALERT
    if event in _NOTIFY_EVENTS:
        kind = entry.extra.get("kind")
        if kind == "customization":
            return AlertKind.CUSTOMIZATION
        if kind == "alert":
            return AlertKind.ALERT
        if kind == "escalation":
            return AlertKind.ESCALATION
        return None
    if event == "qq.send.failed":
        return AlertKind.ALERT
    if event in _SYSTEM_EVENTS:
        return AlertKind.SYSTEM
    return None


def _detail(extra: Mapping[str, Any]) -> dict[str, str]:
    """只保留字符串值（前端直接展示），超长截断；不把 dict/list 强转成字符串。"""
    detail: dict[str, str] = {}
    for key, value in extra.items():
        if isinstance(value, str):
            detail[key] = value[:DETAIL_VALUE_LIMIT]
    return detail


def _to_item(entry: AuditEntry, kind: AlertKind) -> AlertItem:
    return AlertItem(
        ts=entry.ts,
        kind=kind,
        event=entry.event,
        buyer_id=entry.target,
        msg_id=entry.msg_id,
        summary=entry.summary,
        result=entry.result,
        detail=_detail(entry.extra),
    )


def build_alerts(
    entries: Sequence[AuditEntry],
    *,
    kind: AlertKind | None = None,
    include_system: bool = False,
    limit: int = DEFAULT_ALERT_LIMIT,
) -> tuple[int, list[AlertItem]]:
    """返回 (过滤后总数, 按时间倒序且截断到 [1, 500] 的列表)。"""
    items: list[AlertItem] = []
    for entry in entries:
        alert_kind = classify(entry)
        if alert_kind is None:
            continue
        if alert_kind is AlertKind.SYSTEM and not include_system:
            continue
        if kind is not None and alert_kind != kind:
            continue
        items.append(_to_item(entry, alert_kind))
    items.sort(key=lambda item: item.ts, reverse=True)
    capped = max(1, min(limit, MAX_ALERT_LIMIT))
    return len(items), items[:capped]
