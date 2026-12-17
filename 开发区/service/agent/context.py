"""买家上下文提供者：把会话状态机里的只读信息交给群答疑 LLM。

数据来源（全部只读）：
- `SessionStore`：会话状态、暂停原因、最近消息、最近真人回复；
- `ItemTracker`：buyer_id → 最近一次入站消息携带的商品 ID（由 pipeline 登记，
  进程内内存，重启后需等该买家再次发消息才会补齐）；
- `item_lookup`：按商品 ID 取标题（通常接 `XianyuChannel.get_item_info`，失败降级 None）。

隐私：消息文本、真人回复都会做脱敏（手机号/邮箱/长数字），避免群里截图外流。
"""

from __future__ import annotations

import re
from collections import OrderedDict
from collections.abc import Awaitable, Callable

from core.context import BuyerContext
from session.models import BuyerSession
from session.store import SessionStore
from xianyu.protocol import ItemInfo

#: 脱敏规则：手机号、邮箱、长数字串（订单号/身份证等）。
_PHONE = re.compile(r"1[3-9]\d{9}")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_LONG_DIGITS = re.compile(r"\d{11,}")

MASK = "***"

#: 单条消息、真人回复的截断长度。
MESSAGE_CHARS = 120
HUMAN_REPLY_CHARS = 200
#: ItemTracker 的容量上限。
TRACKER_LIMIT = 512


def redact(text: str) -> str:
    """把可能的个人信息替换成 ***（保留可读结构）。"""
    masked = _PHONE.sub(MASK, text)
    masked = _EMAIL.sub(MASK, masked)
    return _LONG_DIGITS.sub(MASK, masked)


def _clip(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: max(limit - 1, 0)] + "…"


class ItemTracker:
    """buyer_id → 最近一次入站消息的商品 ID（进程内，够用且不写库）。"""

    def __init__(self, limit: int = TRACKER_LIMIT) -> None:
        self._limit = max(limit, 1)
        self._items: OrderedDict[str, str] = OrderedDict()

    def remember(self, buyer_id: str, item_id: str) -> None:
        if not buyer_id or not item_id:
            return
        self._items[buyer_id] = item_id
        self._items.move_to_end(buyer_id)
        while len(self._items) > self._limit:
            self._items.popitem(last=False)

    def get(self, buyer_id: str) -> str | None:
        return self._items.get(buyer_id)


class SessionContextProvider:
    """`core.context.BuyerContextProvider` 的实现。"""

    def __init__(
        self,
        *,
        store: SessionStore,
        tracker: ItemTracker | None = None,
        item_lookup: Callable[[str], Awaitable[ItemInfo | None]] | None = None,
        message_limit: int = 5,
        message_chars: int = MESSAGE_CHARS,
    ) -> None:
        self._store = store
        self._tracker = tracker or ItemTracker()
        self._item_lookup = item_lookup
        self._message_limit = max(message_limit, 1)
        self._message_chars = max(message_chars, 10)

    async def load(self, buyer_id: str) -> BuyerContext | None:
        session = await self._store.get(buyer_id)
        if session is None:
            return None
        item_id = self._tracker.get(buyer_id)
        title = await self._load_item_title(item_id)
        return BuyerContext(
            buyer_id=session.buyer_id,
            state=session.state.value,
            pause_reason=session.pause_reason,
            recent_messages=self._recent(session),
            last_human_reply=self._human_reply(session),
            item_id=item_id,
            item_title=title,
        )

    def _recent(self, session: BuyerSession) -> tuple[tuple[str, str], ...]:
        messages = session.recent(self._message_limit)
        return tuple(
            (str(message.role), redact(_clip(message.text, self._message_chars)))
            for message in messages
        )

    @staticmethod
    def _human_reply(session: BuyerSession) -> str | None:
        last_human = session.last_human_reply
        if last_human is None:
            return None
        return redact(_clip(last_human.text, HUMAN_REPLY_CHARS))

    async def _load_item_title(self, item_id: str | None) -> str | None:
        if not item_id or self._item_lookup is None:
            return None
        try:
            item = await self._item_lookup(item_id)
        except Exception:  # 商品详情拿不到就降级，不影响问答
            return None
        if item is None or not item.title:
            return None
        return _clip(item.title, 80)
