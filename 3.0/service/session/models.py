"""会话状态机数据模型.

状态口径 (见 AGENTS.md):
- `auto`   - Agent 可自动回复;
- `paused` - 真人接管, 禁止任何自动回复, 消息只写历史;
- `closed` - 会话结束, 不再记录新消息.

本模块只放纯数据与序列化逻辑, 不依赖 Redis / 审计实现.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

_LONG_DIGITS_RE = re.compile(r"\b\d{11,}\b")
_SUMMARY_ITEM_LIMIT = 60
_SUMMARY_MAX_CHARS = 400
_SUMMARY_ROLE_LABEL = {
    "buyer": "买家",
    "agent": "客服",
    "human": "真人",
}


def compress_messages_to_summary(
    existing_summary: str,
    evicted: Sequence[ChatMessage],
    *,
    max_chars: int = _SUMMARY_MAX_CHARS,
) -> str:
    """将溢出滑窗的旧消息压缩为脱敏摘要要点，保留最新上下文。"""
    lines: list[str] = [line.strip() for line in existing_summary.splitlines() if line.strip()]
    seen = set(lines)
    for msg in evicted:
        flat = " ".join(msg.text.split())
        if not flat:
            continue
        masked = _LONG_DIGITS_RE.sub(lambda m: m.group(0)[:3] + "****" + m.group(0)[-2:], flat)
        if len(masked) > _SUMMARY_ITEM_LIMIT:
            masked = masked[:_SUMMARY_ITEM_LIMIT] + "…"
        role_label = _SUMMARY_ROLE_LABEL.get(str(msg.role), str(msg.role))
        bullet = f"{role_label}: {masked}"
        if bullet not in seen:
            lines.append(bullet)
            seen.add(bullet)
    if not lines:
        return ""
    budget = max(40, max_chars)
    kept: list[str] = []
    total = 0
    for line in reversed(lines):
        cost = len(line) + (1 if kept else 0)
        if kept and total + cost > budget:
            break
        kept.append(line)
        total += cost
    kept.reverse()
    return "\n".join(kept)


def _now_iso() -> str:
    """UTC ISO 时间戳, 精确到秒."""
    return datetime.now(UTC).isoformat(timespec="seconds")


class SessionState(StrEnum):
    AUTO = "auto"
    PAUSED = "paused"
    CLOSED = "closed"


class ChatRole(StrEnum):
    BUYER = "buyer"
    AGENT = "agent"
    HUMAN = "human"


class SessionTransitionError(RuntimeError):
    """非法状态流转 (例: AUTO 直接 resume, CLOSED 再 pause)."""


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """一条会话历史消息."""

    role: ChatRole
    text: str
    msg_id: str | None = None
    ts: str = field(default_factory=_now_iso)
    image_urls: tuple[str, ...] = ()
    item_id: str | None = None

    def to_json_dict(self) -> dict[str, Any]:
        return {
            "role": str(self.role),
            "text": self.text,
            "msg_id": self.msg_id,
            "ts": self.ts,
            "image_urls": list(self.image_urls),
            "item_id": self.item_id,
        }

    @classmethod
    def from_json_dict(cls, raw: Mapping[str, Any]) -> ChatMessage:
        msg_id_raw = raw.get("msg_id")
        item_id_raw = raw.get("item_id")
        images_raw = raw.get("image_urls")
        image_urls = (
            tuple(str(item) for item in images_raw if isinstance(item, str) and item)
            if isinstance(images_raw, list)
            else ()
        )
        return cls(
            role=ChatRole(str(raw["role"])),
            text=str(raw["text"]),
            msg_id=str(msg_id_raw) if msg_id_raw is not None else None,
            ts=str(raw.get("ts") or "") or _now_iso(),
            image_urls=image_urls,
            item_id=str(item_id_raw) if item_id_raw is not None else None,
        )


@dataclass(slots=True)
class BuyerSession:
    """单个买家会话的完整状态; `messages` 为时间正序的历史."""

    buyer_id: str
    state: SessionState = SessionState.AUTO
    messages: list[ChatMessage] = field(default_factory=list)
    pause_reason: str | None = None
    paused_by: str | None = None
    control_version: int = 0
    pause_event_id: str | None = None
    updated_at: str = field(default_factory=_now_iso)
    buyer_nick: str = ""
    item_ids: list[str] = field(default_factory=list)
    summary: str = ""
    #: 最近处理过的买家入站 msg_id（独立于会被滑窗淘汰的 messages，用于长期幂等）
    inbound_msg_ids: list[str] = field(default_factory=list)

    def remember_item(self, item_id: str | None, *, limit: int = 20) -> None:
        """记录关联商品 ID（去重保序，最多保留最近 N 个）."""
        cleaned = (item_id or "").strip()
        if not cleaned:
            return
        if cleaned in self.item_ids:
            self.item_ids.remove(cleaned)
        self.item_ids.append(cleaned)
        if len(self.item_ids) > limit:
            del self.item_ids[: len(self.item_ids) - limit]

    def append(self, message: ChatMessage, *, limit: int = 50) -> None:
        """追加消息并按 `limit` 丢弃最旧的（溢出消息先压缩进 `summary`）."""
        if limit <= 0:
            raise ValueError("limit 必须大于 0")
        self.messages.append(message)
        overflow = len(self.messages) - limit
        if overflow > 0:
            evicted = self.messages[:overflow]
            self.summary = compress_messages_to_summary(self.summary, evicted)
            del self.messages[:overflow]
        self.updated_at = _now_iso()

    def has_inbound_id(self, msg_id: str) -> bool:
        return bool(msg_id) and msg_id in self.inbound_msg_ids

    def remember_inbound_id(self, msg_id: str, *, limit: int = 512) -> None:
        """记录已处理的买家 msg_id；滑窗淘汰旧消息后仍能识别重复入站。"""
        if not msg_id or msg_id in self.inbound_msg_ids:
            return
        self.inbound_msg_ids.append(msg_id)
        if len(self.inbound_msg_ids) > limit:
            del self.inbound_msg_ids[: len(self.inbound_msg_ids) - limit]

    def recent(self, limit: int = 10) -> list[ChatMessage]:
        """最近 `limit` 条消息, 时间正序; `limit<=0` 返回空列表."""
        if limit <= 0:
            return []
        return list(self.messages[-limit:])

    @property
    def last_human_reply(self) -> ChatMessage | None:
        """最近一条真人回复; resume 后 Agent 以此为口径基准."""
        for message in reversed(self.messages):
            if message.role is ChatRole.HUMAN:
                return message
        return None

    def to_json_dict(self) -> dict[str, Any]:
        """Redis 存储用; 字段与 `from_json_dict` 严格对称."""
        return {
            "buyer_id": self.buyer_id,
            "buyer_nick": self.buyer_nick,
            "item_ids": list(self.item_ids),
            "state": str(self.state),
            "messages": [message.to_json_dict() for message in self.messages],
            "summary": self.summary,
            "inbound_msg_ids": list(self.inbound_msg_ids),
            "pause_reason": self.pause_reason,
            "paused_by": self.paused_by,
            "control_version": self.control_version,
            "pause_event_id": self.pause_event_id,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_json_dict(cls, raw: Mapping[str, Any]) -> BuyerSession:
        pause_reason_raw = raw.get("pause_reason")
        paused_by_raw = raw.get("paused_by")
        messages_raw = raw.get("messages") or []
        inbound_ids_raw = raw.get("inbound_msg_ids")
        inbound_msg_ids = (
            [str(item) for item in inbound_ids_raw if isinstance(item, str) and item.strip()]
            if isinstance(inbound_ids_raw, list)
            else []
        )
        item_ids_raw = raw.get("item_ids")
        item_ids = (
            [str(item) for item in item_ids_raw if isinstance(item, str) and item.strip()]
            if isinstance(item_ids_raw, list)
            else []
        )
        return cls(
            buyer_id=str(raw["buyer_id"]),
            buyer_nick=str(raw.get("buyer_nick") or ""),
            item_ids=item_ids,
            state=SessionState(str(raw.get("state") or SessionState.AUTO)),
            messages=[ChatMessage.from_json_dict(item) for item in messages_raw],
            summary=str(raw.get("summary") or ""),
            inbound_msg_ids=inbound_msg_ids,
            pause_reason=str(pause_reason_raw) if pause_reason_raw is not None else None,
            paused_by=str(paused_by_raw) if paused_by_raw is not None else None,
            control_version=int(raw.get("control_version") or 0),
            pause_event_id=str(raw["pause_event_id"]) if raw.get("pause_event_id") else None,
            updated_at=str(raw.get("updated_at") or "") or _now_iso(),
        )
