"""互动流水 + 客户档案的写入端（pipeline / QQ 指令共用）。

只记录**业务要点**：文本先脱敏（手机号/邮箱/长数字）再截断；
档案只保留最近 N 条要点，避免无限增长；档案总数也有上限。
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime

from agent.context import redact
from core.learning import JournalSink
from learning.models import (
    BuyerChatEntry,
    BuyerMediaRecord,
    BuyerOrderRecord,
    BuyerProfile,
    local_time_key,
)
from learning.store import LearningStore

#: 单条流水/要点的字符上限（写入前截断）。
JOURNAL_TEXT_CHARS = 80
#: 每个客户档案保留的要点条数。
MAX_KEY_POINTS = 6
#: 客户档案总数上限；超过时淘汰最久未活跃的。
MAX_PROFILES = 1024
#: 每个客户档案保留的关联商品/订单/图片上限。
MAX_ITEM_IDS = 20
MAX_ORDERS = 50
MAX_IMAGES = 100
#: 触发订单记录归档的消息关键词（仅记录消息线索，不虚构官方订单 API）。
ORDER_KEYWORDS: tuple[str, ...] = (
    "下单",
    "已拍",
    "拍下",
    "付款",
    "订单",
    "单号",
    "发货",
    "快递",
    "签收",
    "收货",
    "退款",
    "售后",
)


def _clip(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: max(limit - 1, 0)] + "…"


class LearningRecorder(JournalSink):
    """把一次互动同时写进当日流水、完整聊天记录和客户档案。"""

    def __init__(
        self,
        store: LearningStore,
        *,
        max_key_points: int = MAX_KEY_POINTS,
        max_profiles: int = MAX_PROFILES,
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._store = store
        self._max_key_points = max(max_key_points, 1)
        self._max_profiles = max(max_profiles, 1)
        self._clock = clock

    def record(
        self,
        *,
        buyer_id: str,
        role: str,
        text: str,
        kind: str,
        buyer_nick: str = "",
        item_id: str | None = None,
        image_urls: tuple[str, ...] = (),
        msg_id: str | None = None,
        recorded_at: datetime | None = None,
    ) -> None:
        if not buyer_id:
            return
        now = recorded_at or self._clock()
        if recorded_at is not None and now.tzinfo is not None:
            now = now.astimezone()
        stamp = now.isoformat(timespec="seconds")
        clean = redact(_clip(text, JOURNAL_TEXT_CHARS))
        self._store.append_journal(
            now.date().isoformat(),
            {"ts": stamp, "buyer_id": buyer_id, "role": role, "kind": kind, "text": clean},
        )
        self._store.append_chat(
            buyer_id,
            BuyerChatEntry(
                ts=stamp,
                role=role,
                text=redact(text),
                kind=kind,
                msg_id=msg_id,
                item_id=item_id,
                image_urls=tuple(u for u in image_urls if u),
            ),
        )
        self._update_profile(
            buyer_id=buyer_id,
            role=role,
            kind=kind,
            text=clean,
            stamp=stamp,
            buyer_nick=buyer_nick,
            item_id=item_id,
            image_urls=image_urls,
            msg_id=msg_id,
        )

    # ------------------------------------------------------------------ 内部
    def _update_profile(
        self,
        *,
        buyer_id: str,
        role: str,
        kind: str,
        text: str,
        stamp: str,
        buyer_nick: str = "",
        item_id: str | None = None,
        image_urls: tuple[str, ...] = (),
        msg_id: str | None = None,
    ) -> None:
        profiles = self._store.load_profiles()
        profile = profiles.get(buyer_id) or BuyerProfile(buyer_id=buyer_id, first_seen=stamp)
        older = kind == "history" and local_time_key(stamp) < local_time_key(profile.last_seen)
        points = list(profile.key_points)
        if role in ("buyer", "human") and text and text not in points:
            points.insert(0 if older else len(points), text)

        item_ids = list(profile.item_ids)
        cleaned_item = (item_id or "").strip()
        if cleaned_item and not (older and cleaned_item in item_ids):
            if cleaned_item in item_ids:
                item_ids.remove(cleaned_item)
            item_ids.insert(0 if older else len(item_ids), cleaned_item)

        images = list(profile.images)
        seen_urls = {img.url for img in images}
        for idx, url in enumerate(image_urls):
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            digest = hashlib.sha1(f"{stamp}:{url}".encode(), usedforsecurity=False).hexdigest()[:10]
            images.append(
                BuyerMediaRecord(
                    media_id=f"img-{digest}-{idx}",
                    ts=stamp,
                    role=role,
                    url=url,
                    item_id=cleaned_item or None,
                    caption=text,
                )
            )

        orders = list(profile.orders)
        is_order_signal = kind == "customization" or (
            role == "buyer" and any(keyword in text for keyword in ORDER_KEYWORDS)
        )
        if is_order_signal:
            digest = hashlib.sha1(
                f"{stamp}:{kind}:{text}".encode(), usedforsecurity=False
            ).hexdigest()[:10]
            order_id = f"ord-{msg_id}" if msg_id else f"ord-{digest}"
            if not any(existing.order_id == order_id for existing in orders):
                orders.append(
                    BuyerOrderRecord(
                        order_id=order_id,
                        ts=stamp,
                        kind=kind if kind == "customization" else "order_message",
                        item_id=cleaned_item or (item_ids[-1] if item_ids and not older else None),
                        summary=text,
                        status="pending" if kind == "customization" else "recorded",
                        image_urls=tuple(u for u in image_urls if u),
                    )
                )

        if older:
            orders.sort(key=lambda order: local_time_key(order.ts))
            images.sort(key=lambda image: local_time_key(image.ts))
        updated = BuyerProfile(
            buyer_id=profile.buyer_id,
            nick=(profile.nick if older else "") or buyer_nick.strip() or profile.nick,
            first_seen=min(profile.first_seen or stamp, stamp, key=local_time_key),
            last_seen=max(profile.last_seen or stamp, stamp, key=local_time_key),
            message_count=profile.message_count + (1 if role == "buyer" else 0),
            customizations=profile.customizations + (1 if kind == "customization" else 0),
            human_replies=profile.human_replies + (1 if role == "human" else 0),
            key_points=tuple(points[-self._max_key_points :]),
            received_at=profile.received_at,
            item_ids=tuple(item_ids[-MAX_ITEM_IDS:]),
            orders=tuple(orders[-MAX_ORDERS:]),
            images=tuple(images[-MAX_IMAGES:]),
        )
        profiles[buyer_id] = updated
        if len(profiles) > self._max_profiles:
            # 淘汰最久未活跃的档案
            keep = sorted(profiles.values(), key=lambda item: item.last_seen, reverse=True)[
                : self._max_profiles
            ]
            profiles = {item.buyer_id: item for item in keep}
        self._store.save_profiles(profiles)
