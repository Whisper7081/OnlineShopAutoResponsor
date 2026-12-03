"""学习模块的数据模型（纯 dataclass，便于序列化与测试）。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class BuyerProfile:
    """客户档案：只存**业务要点**，不存手机号/地址/身份证等隐私原文。"""

    buyer_id: str
    nick: str = ""
    first_seen: str = ""
    last_seen: str = ""
    message_count: int = 0
    customizations: int = 0
    human_replies: int = 0
    key_points: tuple[str, ...] = ()
    received_at: str | None = None

    def days_since_received(self, now: datetime) -> int | None:
        if not self.received_at:
            return None
        try:
            received = datetime.fromisoformat(self.received_at)
        except ValueError:
            return None
        return max((now - received).days, 0)

    def to_dict(self) -> dict[str, object]:
        return {
            "buyer_id": self.buyer_id,
            "nick": self.nick,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "message_count": self.message_count,
            "customizations": self.customizations,
            "human_replies": self.human_replies,
            "key_points": list(self.key_points),
            "received_at": self.received_at,
        }

    @classmethod
    def from_dict(cls, data: object) -> BuyerProfile | None:
        if not isinstance(data, dict):
            return None
        buyer_id = data.get("buyer_id")
        if not isinstance(buyer_id, str) or not buyer_id:
            return None
        points = data.get("key_points")
        return cls(
            buyer_id=buyer_id,
            nick=str(data.get("nick") or ""),
            first_seen=str(data.get("first_seen") or ""),
            last_seen=str(data.get("last_seen") or ""),
            message_count=_as_int(data.get("message_count")),
            customizations=_as_int(data.get("customizations")),
            human_replies=_as_int(data.get("human_replies")),
            key_points=(
                tuple(p for p in points if isinstance(p, str))
                if isinstance(points, list)
                else ()
            ),
            received_at=str(data["received_at"]) if data.get("received_at") else None,
        )


@dataclass(frozen=True, slots=True)
class PlaybookEntry:
    """沉淀下来的一条套路化回复；`trigger` 是适用场景，`reply` 是参考回复。"""

    entry_id: str
    trigger: str
    reply: str
    source: str = "daily_summary"
    created_at: str = ""
    hits: int = 0

    def to_dict(self) -> dict[str, object]:
        return {
            "entry_id": self.entry_id,
            "trigger": self.trigger,
            "reply": self.reply,
            "source": self.source,
            "created_at": self.created_at,
            "hits": self.hits,
        }

    @classmethod
    def from_dict(cls, data: object) -> PlaybookEntry | None:
        if not isinstance(data, dict):
            return None
        entry_id = data.get("entry_id")
        reply = data.get("reply")
        if not isinstance(entry_id, str) or not entry_id:
            return None
        if not isinstance(reply, str) or not reply.strip():
            return None
        return cls(
            entry_id=entry_id,
            trigger=str(data.get("trigger") or ""),
            reply=reply.strip(),
            source=str(data.get("source") or "daily_summary"),
            created_at=str(data.get("created_at") or ""),
            hits=_as_int(data.get("hits")),
        )


@dataclass(frozen=True, slots=True)
class DailySummary:
    date: str
    summary: str
    counts: dict[str, int]
    profile_count: int = 0
    playbook_added: int = 0

    def to_markdown(self) -> str:
        lines = [f"# 每日总结 {self.date}", "", self.summary.strip(), "", "## 统计"]
        lines.extend(f"- {name}: {value}" for name, value in sorted(self.counts.items()))
        lines.append(f"- 涉及客户数: {self.profile_count}")
        lines.append(f"- 新增话术: {self.playbook_added}")
        return "\n".join(lines).rstrip() + "\n"


def _as_int(value: object) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return max(value, 0)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return 0
