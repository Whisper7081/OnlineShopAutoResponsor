"""运营总览只读聚合（纯函数，不触网、不写盘、不依赖 agent/）。

数据来源边界：
- 仅基于本地审计日志、会话状态机、客户档案、话术库与商品资料库；
- 不包含也不声称来自闲鱼官方成交/物流/流量 API。
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from core.audit import AuditEntry
from items_kb import ItemKnowledgeRecord
from learning.models import BuyerProfile, PlaybookEntry
from session.models import BuyerSession, SessionState

DATA_NOTE = "以下统计均来自本地审计日志、会话记录与学习档案，不含闲鱼官方交易/物流数据。"
OVERVIEW_MIN_DAYS = 1
OVERVIEW_MAX_DAYS = 30
TOP_REASONS_LIMIT = 8
TOP_ITEMS_LIMIT = 8
DELETABLE_AFTER_DAYS = 30

_REASON_LABELS: dict[str, str] = {
    "price": "价格承诺拦截",
    "delivery": "交期承诺拦截",
    "absolute": "绝对化用语拦截",
    "privacy": "隐私信息拦截",
    "off_platform": "线下交易引导拦截",
    "refund": "退款责任拦截",
    "too_long": "回复超长拦截",
    "empty": "空回复拦截",
    "llm_error": "LLM 调用失败",
    "rate_limit": "回复频率上限",
    "uncertain": "需人工确认",
}


@dataclass(frozen=True, slots=True)
class DailyStat:
    date: str
    inbound_messages: int = 0
    auto_replies: int = 0
    customizations: int = 0
    escalations: int = 0
    rate_limited: int = 0
    alerts: int = 0


@dataclass(frozen=True, slots=True)
class ReasonCount:
    reason: str
    count: int


@dataclass(frozen=True, slots=True)
class ChannelMetrics:
    channel: str
    notify_ok: int = 0
    notify_failed: int = 0
    commands: int = 0
    chat_answers: int = 0
    nl_confirmed: int = 0
    conflicts: int = 0


@dataclass(frozen=True, slots=True)
class HotItemStat:
    item_id: str
    title: str
    buyer_count: int
    has_notes: bool
    image_count: int


@dataclass(frozen=True, slots=True)
class SessionSummary:
    total: int
    auto: int
    paused: int
    closed: int


@dataclass(frozen=True, slots=True)
class CustomerSummary:
    total_profiles: int
    with_customization: int
    received: int
    deletable: int
    playbook_entries: int
    total_playbook_hits: int


@dataclass(frozen=True, slots=True)
class OverviewSnapshot:
    days: int
    generated_at: str
    data_note: str
    sessions: SessionSummary
    customers: CustomerSummary
    today: DailyStat
    window_totals: DailyStat
    auto_reply_rate: float
    daily: tuple[DailyStat, ...]
    escalation_reasons: tuple[ReasonCount, ...]
    channels: tuple[ChannelMetrics, ...]
    hot_items: tuple[HotItemStat, ...]


def _parse_local_date(raw: str) -> date | None:
    if not raw or not raw.strip():
        return None
    try:
        stamp = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is not None:
        return stamp.astimezone().date()
    return stamp.date()


def _normalize_reason(entry: AuditEntry) -> str:
    raw = str(entry.extra.get("reason") or entry.summary or "").strip()
    if not raw:
        return "其他"
    lowered = raw.lower()
    if lowered.startswith("guard:"):
        first = lowered.split(":", 1)[1].split(",", 1)[0].strip()
        return _REASON_LABELS.get(first, f"护栏：{first or '其他'}")
    if "llm_error" in lowered or "llm" in lowered:
        return _REASON_LABELS["llm_error"]
    if "rate_limit" in lowered:
        return _REASON_LABELS["rate_limit"]
    for key, label in _REASON_LABELS.items():
        if key in lowered:
            return label
    return raw[:24]


def _make_daily(day_key: str, bucket: dict[str, int]) -> DailyStat:
    return DailyStat(
        date=day_key,
        inbound_messages=bucket["inbound_messages"],
        auto_replies=bucket["auto_replies"],
        customizations=bucket["customizations"],
        escalations=bucket["escalations"],
        rate_limited=bucket["rate_limited"],
        alerts=bucket["alerts"],
    )


def build_overview_snapshot(
    *,
    entries: Sequence[AuditEntry],
    sessions: Sequence[BuyerSession],
    profiles: Sequence[BuyerProfile],
    playbook_entries: Sequence[PlaybookEntry],
    items: Sequence[ItemKnowledgeRecord],
    days: int = 7,
    today: date | None = None,
) -> OverviewSnapshot:
    window_days = max(OVERVIEW_MIN_DAYS, min(days, OVERVIEW_MAX_DAYS))
    ref_today = today or datetime.now().date()
    date_keys = [
        (ref_today - timedelta(days=offset)).isoformat()
        for offset in range(window_days - 1, -1, -1)
    ]
    buckets: dict[str, dict[str, int]] = {
        key: {
            "inbound_messages": 0,
            "auto_replies": 0,
            "customizations": 0,
            "escalations": 0,
            "rate_limited": 0,
            "alerts": 0,
        }
        for key in date_keys
    }
    reasons: Counter[str] = Counter()
    ch_stats: dict[str, dict[str, int]] = {
        "qq": {
            "notify_ok": 0,
            "notify_failed": 0,
            "commands": 0,
            "chat_answers": 0,
            "nl_confirmed": 0,
            "conflicts": 0,
        },
        "wecom": {
            "notify_ok": 0,
            "notify_failed": 0,
            "commands": 0,
            "chat_answers": 0,
            "nl_confirmed": 0,
            "conflicts": 0,
        },
        "wechat": {
            "notify_ok": 0,
            "notify_failed": 0,
            "commands": 0,
            "chat_answers": 0,
            "nl_confirmed": 0,
            "conflicts": 0,
        },
    }

    for entry in entries:
        entry_date = _parse_local_date(entry.ts)
        if entry_date is None:
            continue
        key = entry_date.isoformat()
        bucket = buckets.get(key)
        if bucket is None:
            continue

        event = entry.event
        if event == "message.recorded":
            bucket["inbound_messages"] += 1
        elif event == "reply.sent":
            bucket["auto_replies"] += 1
            if str(entry.extra.get("status") or "") == "customization_forwarded":
                bucket["customizations"] += 1
        elif event == "agent.escalated":
            bucket["escalations"] += 1
            reasons[_normalize_reason(entry)] += 1
        elif event == "reply.skipped" and entry.result == "rate_limited":
            bucket["rate_limited"] += 1
        elif event == "monitor.alert":
            bucket["alerts"] += 1

        if event in {"qq.notify", "qq.notify.image"}:
            if entry.result == "ok":
                ch_stats["qq"]["notify_ok"] += 1
            else:
                ch_stats["qq"]["notify_failed"] += 1
        elif event == "qq.send.failed":
            ch_stats["qq"]["notify_failed"] += 1
        elif event == "qq.command":
            ch_stats["qq"]["commands"] += 1
        elif event == "qq.chat":
            ch_stats["qq"]["chat_answers"] += 1
        elif event == "qq.nl.confirmed":
            ch_stats["qq"]["nl_confirmed"] += 1
        elif event in {"wecom.notify", "wecom.notify.image"}:
            ch_stats["wecom"]["notify_ok"] += 1
        elif event in {"wecom.notify.failed", "wecom.send.failed"}:
            ch_stats["wecom"]["notify_failed"] += 1
        elif event == "wecom.command":
            ch_stats["wecom"]["commands"] += 1
        elif event == "wecom.chat":
            ch_stats["wecom"]["chat_answers"] += 1
        elif event == "wecom.nl.confirmed":
            ch_stats["wecom"]["nl_confirmed"] += 1
        elif event == "wechat.notify":
            if entry.result == "ok":
                ch_stats["wechat"]["notify_ok"] += 1
            else:
                ch_stats["wechat"]["notify_failed"] += 1
        elif event == "wechat.notify.failed":
            ch_stats["wechat"]["notify_failed"] += 1
        elif event == "wechat.command":
            ch_stats["wechat"]["commands"] += 1

        for channel in ch_stats:
            if event == f"{channel}.channel.conflict":
                ch_stats[channel]["conflicts"] += 1

    daily_list = tuple(_make_daily(key, buckets[key]) for key in date_keys)
    today_stat = daily_list[-1]
    totals = DailyStat(
        date=f"{date_keys[0]}~{date_keys[-1]}",
        inbound_messages=sum(item.inbound_messages for item in daily_list),
        auto_replies=sum(item.auto_replies for item in daily_list),
        customizations=sum(item.customizations for item in daily_list),
        escalations=sum(item.escalations for item in daily_list),
        rate_limited=sum(item.rate_limited for item in daily_list),
        alerts=sum(item.alerts for item in daily_list),
    )
    denom = totals.auto_replies + totals.escalations
    auto_reply_rate = round(totals.auto_replies / denom, 4) if denom > 0 else 0.0

    auto_count = sum(1 for s in sessions if s.state is SessionState.AUTO)
    paused_count = sum(1 for s in sessions if s.state is SessionState.PAUSED)
    closed_count = sum(1 for s in sessions if s.state is SessionState.CLOSED)

    now_dt = datetime.now(UTC)
    with_customization = sum(1 for p in profiles if p.customizations > 0 or bool(p.orders))
    received_count = sum(1 for p in profiles if bool(p.received_at))
    deletable_count = sum(
        1
        for p in profiles
        if (days_since := p.days_since_received(now_dt)) is not None
        and days_since >= DELETABLE_AFTER_DAYS
    )

    item_map = {record.item_id: record for record in items}
    item_buyers: dict[str, set[str]] = defaultdict(set)
    for profile in profiles:
        for item_id in profile.item_ids:
            if item_id.strip():
                item_buyers[item_id.strip()].add(profile.buyer_id)
    hot_items = tuple(
        sorted(
            (
                HotItemStat(
                    item_id=item_id,
                    title=(item_map[item_id].title if item_id in item_map else "") or item_id,
                    buyer_count=len(buyer_ids),
                    has_notes=(
                        bool(item_map[item_id].notes.strip()) if item_id in item_map else False
                    ),
                    image_count=len(item_map[item_id].images) if item_id in item_map else 0,
                )
                for item_id, buyer_ids in item_buyers.items()
            ),
            key=lambda row: (-row.buyer_count, row.item_id),
        )[:TOP_ITEMS_LIMIT]
    )

    return OverviewSnapshot(
        days=window_days,
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        data_note=DATA_NOTE,
        sessions=SessionSummary(
            total=len(sessions),
            auto=auto_count,
            paused=paused_count,
            closed=closed_count,
        ),
        customers=CustomerSummary(
            total_profiles=len(profiles),
            with_customization=with_customization,
            received=received_count,
            deletable=deletable_count,
            playbook_entries=len(playbook_entries),
            total_playbook_hits=sum(entry.hits for entry in playbook_entries),
        ),
        today=today_stat,
        window_totals=totals,
        auto_reply_rate=auto_reply_rate,
        daily=daily_list,
        escalation_reasons=tuple(
            ReasonCount(reason=label, count=count)
            for label, count in reasons.most_common(TOP_REASONS_LIMIT)
        ),
        channels=tuple(
            ChannelMetrics(
                channel=name,
                notify_ok=stats["notify_ok"],
                notify_failed=stats["notify_failed"],
                commands=stats["commands"],
                chat_answers=stats["chat_answers"],
                nl_confirmed=stats["nl_confirmed"],
                conflicts=stats["conflicts"],
            )
            for name, stats in ch_stats.items()
        ),
        hot_items=hot_items,
    )
