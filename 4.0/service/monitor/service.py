"""经营侧监控服务：把识别结果落审计、发 QQ 群告警，并做低频节流。

硬性边界（AGENTS.md）：
- 监控只告警，**不自动处置**（不改会话状态、不代发买家消息）；
- 命中即写审计（`monitor.alert`，/api/alerts 会派生为 alert）；
- QQ 通知走 `core.notify.Notifier`，通知失败不得打断回复主链路。
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from core.audit import AuditEntry, AuditSink
from core.notify import AlertNotice, Notifier
from monitor.anomalies import detect_anomalies
from monitor.bargaining import BargainingTracker, is_bargain
from monitor.questions import JournalReader

#: 审计摘要最大长度。
SUMMARY_LIMIT = 120
#: 告警详情里引用的买家消息截断长度。
MESSAGE_EXCERPT_LIMIT = 120
#: 同一买家同一类告警的默认冷却时间（秒）：避免刷屏，保持「低频」。
DEFAULT_ALERT_COOLDOWN_SECONDS = 600.0
#: 议价告警的默认 24 小时窗口与阈值（超过 3 次才告警）。
DEFAULT_BARGAIN_WINDOW_HOURS = 24.0
DEFAULT_BARGAIN_LIMIT = 3
BARGAINING_KIND = "bargaining"
BARGAINING_LABEL = "议价频率异常"


def _clip(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: max(limit - 1, 0)] + "…"


def _parse_journal_ts(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        stamp = datetime.fromisoformat(raw.strip())
    except ValueError:
        return None
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone().replace(tzinfo=None)
    return stamp


class MonitorService:
    def __init__(
        self,
        *,
        audit: AuditSink,
        notifier: Notifier | None = None,
        journal_reader: JournalReader | None = None,
        clock: Callable[[], datetime] = datetime.now,
        alert_cooldown_seconds: float = DEFAULT_ALERT_COOLDOWN_SECONDS,
        bargain_window_hours: float = DEFAULT_BARGAIN_WINDOW_HOURS,
        bargain_limit: int = DEFAULT_BARGAIN_LIMIT,
    ) -> None:
        self._audit = audit
        self._notifier = notifier
        self._journal_reader = journal_reader
        self._clock = clock
        self._cooldown_seconds = max(alert_cooldown_seconds, 0.0)
        self._bargain_window_hours = bargain_window_hours
        self._bargain_limit = bargain_limit
        self._bargainer = BargainingTracker(window_hours=bargain_window_hours, limit=bargain_limit)
        self._last_alert: dict[tuple[str, str], datetime] = {}

    @property
    def bargainer(self) -> BargainingTracker:
        return self._bargainer

    async def observe(
        self,
        *,
        buyer_id: str,
        buyer_nick: str,
        msg_id: str,
        text: str,
        item_id: str | None = None,
    ) -> tuple[AlertNotice, ...]:
        """观察一条买家入站消息，返回本次实际发出的告警（已节流的不含在内）。"""
        if not text or not text.strip():
            return ()
        now = self._clock()
        emitted: list[AlertNotice] = []

        for hit in detect_anomalies(text):
            notice = await self._emit(
                buyer_id=buyer_id,
                buyer_nick=buyer_nick,
                msg_id=msg_id,
                text=text,
                kind=str(hit.kind),
                title=hit.label,
                detail_lines=["命中信号：" + "、".join(hit.matched)],
                item_id=item_id,
                extra={"matched": "、".join(hit.matched)},
                now=now,
            )
            if notice is not None:
                emitted.append(notice)

        if is_bargain(text):
            if self._journal_reader is not None and not self._bargainer.is_hydrated(buyer_id):
                self._bargainer.hydrate(buyer_id, self._load_history(buyer_id, now), now=now)
            observation = self._bargainer.observe(buyer_id, text, now=now)
            if observation.alert:
                notice = await self._emit(
                    buyer_id=buyer_id,
                    buyer_nick=buyer_nick,
                    msg_id=msg_id,
                    text=text,
                    kind=BARGAINING_KIND,
                    title=(
                        f"{BARGAINING_LABEL}（{self._bargain_window_hours:g} 小时内 "
                        f"{observation.count} 次）"
                    ),
                    detail_lines=[
                        f"窗口内议价次数：{observation.count}（阈值 {self._bargain_limit}）"
                    ],
                    item_id=item_id,
                    extra={
                        "count": str(observation.count),
                        "window_hours": f"{self._bargain_window_hours:g}",
                    },
                    now=now,
                )
                if notice is not None:
                    emitted.append(notice)
        return tuple(emitted)

    async def _emit(
        self,
        *,
        buyer_id: str,
        buyer_nick: str,
        msg_id: str,
        text: str,
        kind: str,
        title: str,
        detail_lines: list[str],
        item_id: str | None,
        extra: dict[str, str],
        now: datetime,
    ) -> AlertNotice | None:
        key = (buyer_id, kind)
        last = self._last_alert.get(key)
        if (
            last is not None
            and self._cooldown_seconds > 0
            and (now - last).total_seconds() < self._cooldown_seconds
        ):
            self._write(
                event="monitor.alert.suppressed",
                buyer_id=buyer_id,
                msg_id=msg_id,
                result="suppressed",
                summary=f"{title}（冷却期内不重复群告警）",
                extra={"kind": kind, "label": title, **extra},
            )
            return None

        self._last_alert[key] = now
        lines = [f"买家：{buyer_nick.strip() or '（昵称未获取）'}（{buyer_id}）"]
        lines.extend(detail_lines)
        if item_id:
            lines.append(f"商品ID：{item_id}")
        lines.append(f"消息：{_clip(text, MESSAGE_EXCERPT_LIMIT) or '（空）'}")
        notice = AlertNotice(
            kind=kind,
            title=title,
            detail="\n".join(lines),
            target=buyer_id,
            extra={"label": title, **extra},
        )
        self._write(
            event="monitor.alert",
            buyer_id=buyer_id,
            msg_id=msg_id,
            result="detected",
            summary=title,
            extra={"kind": kind, "label": title, **extra},
        )
        if self._notifier is not None:
            try:
                await self._notifier.send_alert(notice)
            except Exception as exc:  # 通知通道故障不得打断主链路
                self._write(
                    event="monitor.notify.error",
                    buyer_id=buyer_id,
                    msg_id=msg_id,
                    result="error",
                    summary=f"alert: {type(exc).__name__}: {exc}",
                    extra={"kind": kind},
                )
        return notice

    def _load_history(self, buyer_id: str, now: datetime) -> list[tuple[datetime, str]]:
        """从本地互动流水回填该买家最近窗口内的买家消息（用于议价计数）。"""
        if self._journal_reader is None:
            return []
        days = math.ceil(self._bargain_window_hours / 24.0) + 1
        cutoff = now - self._bargainer.window
        history: list[tuple[datetime, str]] = []
        for offset in range(days):
            day = (now.date() - timedelta(days=offset)).isoformat()
            for entry in self._journal_reader.read_journal(day):
                if entry.get("role") != "buyer" or entry.get("buyer_id") != buyer_id:
                    continue
                text = entry.get("text")
                stamp = _parse_journal_ts(entry.get("ts"))
                if not isinstance(text, str) or stamp is None:
                    continue
                if stamp < cutoff or stamp > now:
                    continue
                history.append((stamp, text))
        return history

    def _write(
        self,
        *,
        event: str,
        buyer_id: str,
        msg_id: str,
        result: str,
        summary: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        self._audit.write(
            AuditEntry(
                event=event,
                actor="monitor",
                target=buyer_id,
                msg_id=msg_id,
                summary=summary[:SUMMARY_LIMIT],
                result=result,
                extra=extra or {},
            )
        )
