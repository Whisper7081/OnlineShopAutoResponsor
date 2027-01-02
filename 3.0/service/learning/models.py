"""学习模块的数据模型（纯 dataclass，便于序列化与测试）。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


def local_time_key(stamp: str) -> datetime:
    """兼容旧档案的本地时间与平台返回的带时区时间。"""
    try:
        dt = datetime.fromisoformat(stamp)
        return dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt
    except (ValueError, OSError, OverflowError):
        return datetime.min


@dataclass(frozen=True, slots=True)
class BuyerOrderRecord:
    """买家关联订单/定制记录（仅来自闲鱼消息与人工标记，不虚构官方订单 API）。"""

    order_id: str
    ts: str
    kind: str
    item_id: str | None = None
    summary: str = ""
    status: str = "recorded"
    image_urls: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "order_id": self.order_id,
            "ts": self.ts,
            "kind": self.kind,
            "item_id": self.item_id,
            "summary": self.summary,
            "status": self.status,
            "image_urls": list(self.image_urls),
        }

    @classmethod
    def from_dict(cls, data: object) -> BuyerOrderRecord | None:
        if not isinstance(data, dict):
            return None
        order_id = str(data.get("order_id") or "").strip()
        if not order_id:
            return None
        item_raw = data.get("item_id")
        images_raw = data.get("image_urls")
        return cls(
            order_id=order_id,
            ts=str(data.get("ts") or ""),
            kind=str(data.get("kind") or "order_message"),
            item_id=str(item_raw) if isinstance(item_raw, str) and item_raw else None,
            summary=str(data.get("summary") or ""),
            status=str(data.get("status") or "recorded"),
            image_urls=(
                tuple(u for u in images_raw if isinstance(u, str) and u)
                if isinstance(images_raw, list)
                else ()
            ),
        )


@dataclass(frozen=True, slots=True)
class BuyerMediaRecord:
    """买家往来图片记录（买家发送的图片或客服发送的商品图/转发图）。"""

    media_id: str
    ts: str
    role: str
    url: str
    item_id: str | None = None
    caption: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "media_id": self.media_id,
            "ts": self.ts,
            "role": self.role,
            "url": self.url,
            "item_id": self.item_id,
            "caption": self.caption,
        }

    @classmethod
    def from_dict(cls, data: object) -> BuyerMediaRecord | None:
        if not isinstance(data, dict):
            return None
        url = str(data.get("url") or "").strip()
        if not url:
            return None
        media_id = str(data.get("media_id") or "").strip() or url[-24:]
        item_raw = data.get("item_id")
        return cls(
            media_id=media_id,
            ts=str(data.get("ts") or ""),
            role=str(data.get("role") or "buyer"),
            url=url,
            item_id=str(item_raw) if isinstance(item_raw, str) and item_raw else None,
            caption=str(data.get("caption") or ""),
        )


@dataclass(frozen=True, slots=True)
class BuyerChatEntry:
    """持久化的一条完整对话记录（用于看板查看完整聊天、关联商品与图片）。"""

    ts: str
    role: str
    text: str
    kind: str
    msg_id: str | None = None
    item_id: str | None = None
    image_urls: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "ts": self.ts,
            "role": self.role,
            "text": self.text,
            "kind": self.kind,
            "msg_id": self.msg_id,
            "item_id": self.item_id,
            "image_urls": list(self.image_urls),
        }

    @classmethod
    def from_dict(cls, data: object) -> BuyerChatEntry | None:
        if not isinstance(data, dict):
            return None
        role = str(data.get("role") or "").strip()
        if not role:
            return None
        msg_raw = data.get("msg_id")
        item_raw = data.get("item_id")
        images_raw = data.get("image_urls")
        return cls(
            ts=str(data.get("ts") or ""),
            role=role,
            text=str(data.get("text") or ""),
            kind=str(data.get("kind") or "message"),
            msg_id=str(msg_raw) if isinstance(msg_raw, str) and msg_raw else None,
            item_id=str(item_raw) if isinstance(item_raw, str) and item_raw else None,
            image_urls=(
                tuple(u for u in images_raw if isinstance(u, str) and u)
                if isinstance(images_raw, list)
                else ()
            ),
        )


@dataclass(frozen=True, slots=True)
class BuyerProfile:
    """客户档案：存业务要点及关联商品/订单/图片索引，不存手机号/地址/身份证等隐私原文。"""

    buyer_id: str
    nick: str = ""
    first_seen: str = ""
    last_seen: str = ""
    message_count: int = 0
    customizations: int = 0
    human_replies: int = 0
    key_points: tuple[str, ...] = ()
    received_at: str | None = None
    item_ids: tuple[str, ...] = ()
    orders: tuple[BuyerOrderRecord, ...] = ()
    images: tuple[BuyerMediaRecord, ...] = ()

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
            "item_ids": list(self.item_ids),
            "orders": [order.to_dict() for order in self.orders],
            "images": [img.to_dict() for img in self.images],
        }

    @classmethod
    def from_dict(cls, data: object) -> BuyerProfile | None:
        if not isinstance(data, dict):
            return None
        buyer_id = data.get("buyer_id")
        if not isinstance(buyer_id, str) or not buyer_id:
            return None
        points = data.get("key_points")
        item_ids_raw = data.get("item_ids")
        orders_raw = data.get("orders")
        images_raw = data.get("images")
        orders = (
            tuple(
                parsed_order
                for item in orders_raw
                if (parsed_order := BuyerOrderRecord.from_dict(item)) is not None
            )
            if isinstance(orders_raw, list)
            else ()
        )
        images = (
            tuple(
                parsed_media
                for item in images_raw
                if (parsed_media := BuyerMediaRecord.from_dict(item)) is not None
            )
            if isinstance(images_raw, list)
            else ()
        )
        return cls(
            buyer_id=buyer_id,
            nick=str(data.get("nick") or ""),
            first_seen=str(data.get("first_seen") or ""),
            last_seen=str(data.get("last_seen") or ""),
            message_count=_as_int(data.get("message_count")),
            customizations=_as_int(data.get("customizations")),
            human_replies=_as_int(data.get("human_replies")),
            key_points=(
                tuple(p for p in points if isinstance(p, str)) if isinstance(points, list) else ()
            ),
            received_at=str(data["received_at"]) if data.get("received_at") else None,
            item_ids=(
                tuple(i for i in item_ids_raw if isinstance(i, str) and i.strip())
                if isinstance(item_ids_raw, list)
                else ()
            ),
            orders=orders,
            images=images,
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
