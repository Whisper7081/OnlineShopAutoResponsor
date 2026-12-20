"""PC 入站：轮询本机微信数据库，把新消息转成 `WechatInboundEvent`。

只读：解密本地库、按会话水位取增量，不注入、不驱动界面。
真实字段映射需真机校准，未跑通前按「取不到就跳过」处理。
"""

from __future__ import annotations

import asyncio
import importlib
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from wechat.models import WechatInboundEvent
from wechat.targets import WechatTarget, WechatTargetKind

_TEXT_TYPES = frozenset({"text", "文本", "1"})


class PcInboundSource:
    def __init__(self, *, targets: tuple[WechatTarget, ...]) -> None:
        self._targets = targets
        self._db: Any = None
        self._watermarks: dict[str, int] = {}
        self._resolved: dict[WechatTarget, str] = {}
        self._self_name: str | None = None

    async def poll(self) -> list[WechatInboundEvent]:
        return await asyncio.to_thread(self._poll_sync)

    def _connect(self) -> Any:
        if self._db is not None:
            return self._db
        module = importlib.import_module("wechatauto")
        self._db = module.WeChatDB()
        return self._db

    def _resolve(self, db: Any, target: WechatTarget) -> str:
        cached = self._resolved.get(target)
        if cached:
            return cached
        try:
            hits = db.search_contact(target.target)
        except Exception:
            return ""
        if not hits:
            return ""
        username = str(hits[0].get("username") or "")
        if username:
            self._resolved[target] = username
        return username

    def _self_nick(self, db: Any) -> str:
        if self._self_name is None:
            try:
                info = db.get_self_info()
                self._self_name = str(info.get("nick_name") or info.get("remark") or "")
            except Exception:
                self._self_name = ""
        return self._self_name

    def _poll_sync(self) -> list[WechatInboundEvent]:
        try:
            db = self._connect()
        except Exception:
            return []
        events: list[WechatInboundEvent] = []
        for target in self._targets:
            username = self._resolve(db, target)
            if not username:
                continue
            since = self._watermarks.get(username, 0)
            try:
                rows = db.get_new_messages(username, since)
            except Exception:
                continue
            for row in rows:
                event = self._to_event(target, username, row, db)
                if event is not None:
                    events.append(event)
                seq = int(row.get("sort_seq") or 0)
                if seq > self._watermarks.get(username, 0):
                    self._watermarks[username] = seq
        return events

    def _to_event(
        self, target: WechatTarget, username: str, row: dict[str, Any], db: Any
    ) -> WechatInboundEvent | None:
        local_id = row.get("local_id")
        seq = row.get("sort_seq")
        if local_id is None or seq is None:
            return None
        if str(row.get("type") or "text").lower() not in _TEXT_TYPES:
            return None
        text = str(row.get("content") or "")
        if not text.strip():
            return None
        nick = self._self_nick(db)
        mentioned = bool(nick) and text.lstrip().startswith("@" + nick)
        kind: Literal["room", "contact"] = (
            "room" if target.kind is WechatTargetKind.ROOM else "contact"
        )
        sender = str(row.get("sender_username") or row.get("sender_id") or username)
        return WechatInboundEvent(
            event_id=f"{username}:{row.get('shard') or 0}:{local_id}:{seq}",
            conversation_kind=kind,
            conversation_id=username,
            conversation_name=target.target,
            conversation_alias=target.target,
            sender_id=sender,
            text=text,
            mentioned_self=mentioned,
            msg_type="text",
        )


class PcInboundPump:
    """轮询源 → 处理回调；单条失败不影响后续。"""

    def __init__(
        self,
        *,
        source: PcInboundSource,
        crawl_interval_seconds: float = 1.0,
        handler: Callable[[WechatInboundEvent], Awaitable[None]] | None = None,
    ) -> None:
        self._source = source
        self._interval = max(crawl_interval_seconds, 0.2)
        self._handler = handler

    def bind(self, handler: Callable[[WechatInboundEvent], Awaitable[None]]) -> None:
        self._handler = handler

    async def run(self) -> None:
        while True:
            try:
                events = await self._source.poll()
            except Exception:
                events = []
            for event in events:
                if self._handler is None:
                    continue
                try:
                    await self._handler(event)
                except Exception:
                    continue
            await asyncio.sleep(self._interval)
