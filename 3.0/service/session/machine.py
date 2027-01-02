"""会话状态机: auto / paused / closed.

硬性约束 (见 AGENTS.md):
- 每次生成回复前必须检查会话状态, `paused` 直接跳过 (由调用方按 state 判断);
- 状态切换必须落审计: 触发原因, 操作人, 时间戳;
- 入站消息按 `msg_id` 幂等, 重复到达不得重复记录或重复回复.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from core.audit import AuditEntry, AuditSink
from session.models import (
    BuyerSession,
    ChatMessage,
    ChatRole,
    SessionState,
    SessionTransitionError,
)
from session.store import SessionStore
from xianyu.protocol import InboundMessage

#: 单会话历史保留上限 (按条数丢弃最旧消息).
MESSAGE_HISTORY_LIMIT = 60

#: 审计摘要截断长度.
_SUMMARY_LIMIT = 80


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _summarize(text: str) -> str:
    compact = " ".join(text.split())
    if len(compact) <= _SUMMARY_LIMIT:
        return compact
    return compact[: _SUMMARY_LIMIT - 1] + "…"


def _to_chat_message(inbound: InboundMessage) -> ChatMessage:
    received_at = inbound.received_at
    if received_at.tzinfo is None:
        received_at = received_at.replace(tzinfo=UTC)
    return ChatMessage(
        role=ChatRole.BUYER,
        text=inbound.text,
        msg_id=inbound.msg_id,
        ts=received_at.astimezone(UTC).isoformat(timespec="seconds"),
        image_urls=inbound.image_urls,
        item_id=inbound.item_id,
    )


class SessionMachine:
    """会话状态机; 所有状态切换都会同步写审计."""

    def __init__(self, store: SessionStore, audit: AuditSink, *, history_limit: int = 10) -> None:
        if history_limit <= 0:
            raise ValueError("history_limit 必须大于 0")
        self._store = store
        self._audit = audit
        self._history_limit = history_limit
        self._buyer_locks: dict[str, asyncio.Lock] = {}

    def buyer_lock(self, buyer_id: str) -> asyncio.Lock:
        """同一买家会话的进程内互斥锁：发送、暂停、恢复、指令共用。"""
        lock = self._buyer_locks.get(buyer_id)
        if lock is None:
            lock = asyncio.Lock()
            self._buyer_locks[buyer_id] = lock
        return lock

    @property
    def history_limit(self) -> int:
        return self._history_limit

    async def get(self, buyer_id: str) -> BuyerSession:
        """读取会话; 不存在则以 AUTO 状态创建并持久化."""
        session = await self._store.get(buyer_id)
        if session is None:
            session = BuyerSession(buyer_id=buyer_id)
            await self._store.save(session)
        return session

    async def list_sessions(self) -> list[BuyerSession]:
        """列出全部会话（列表页只读；不像 `get` 那样自动创建会话）."""
        return await self._store.list_sessions()

    async def import_history(self, buyer_id: str, nick: str, messages: list[ChatMessage]) -> int:
        """只合并历史，不触发状态流转、通知、工具或回复。"""
        async with self.buyer_lock(buyer_id):
            session = await self.get(buyer_id)
            count = 0
            for message in messages:
                if not message.msg_id or self._is_duplicate(session, message.msg_id):
                    continue
                session.remember_inbound_id(message.msg_id)
                session.messages.append(message)
                count += 1
            if count:

                def message_time(message: ChatMessage) -> datetime:
                    try:
                        stamp = datetime.fromisoformat(message.ts)
                    except ValueError:
                        return datetime.min.replace(tzinfo=UTC)
                    if stamp.tzinfo is None:
                        stamp = stamp.replace(tzinfo=UTC)
                    return stamp.astimezone(UTC)

                session.messages.sort(key=message_time)
                session.messages = session.messages[-MESSAGE_HISTORY_LIMIT:]
                session.buyer_nick = session.buyer_nick or nick
                for msg in session.messages:
                    session.remember_item(msg.item_id)
                session.updated_at = session.messages[-1].ts
                await self._store.save(session)
            return count

    async def record_inbound(self, inbound: InboundMessage) -> BuyerSession:
        """记录一条买家入站消息.

        - `msg_id` 幂等: 重复到达只记录一次, 返回原会话;
        - CLOSED: 不记录, 不改状态, 写一条 `message.ignored` 审计;
        - PAUSED: 只记消息, 不自动回复;
        - AUTO: 记消息, 是否回复由调用方决定.
        """
        session = await self.get(inbound.buyer_id)
        if session.state is SessionState.CLOSED:
            self._write(
                event="message.ignored",
                actor=inbound.buyer_id,
                target=inbound.buyer_id,
                msg_id=inbound.msg_id,
                summary=_summarize(inbound.text),
                result="skipped",
                extra={"reason": SessionState.CLOSED.value},
            )
            return session

        if self._is_duplicate(session, inbound.msg_id):
            self._write(
                event="message.duplicate",
                actor=inbound.buyer_id,
                target=inbound.buyer_id,
                msg_id=inbound.msg_id,
                summary=_summarize(inbound.text),
                result="skipped",
                extra={"reason": "duplicate msg_id"},
            )
            return session

        if inbound.buyer_nick.strip():
            session.buyer_nick = inbound.buyer_nick.strip()
        if inbound.item_id:
            session.remember_item(inbound.item_id)
        session.append(_to_chat_message(inbound), limit=MESSAGE_HISTORY_LIMIT)
        session.remember_inbound_id(inbound.msg_id)
        session.updated_at = _now_iso()
        await self._store.save(session)
        self._write(
            event="message.recorded",
            actor=inbound.buyer_id,
            target=inbound.buyer_id,
            msg_id=inbound.msg_id,
            summary=_summarize(inbound.text),
            extra={"state": session.state.value},
        )
        return session

    async def record_human_reply(
        self,
        buyer_id: str,
        text: str,
        *,
        actor: str,
        image_urls: tuple[str, ...] = (),
    ) -> BuyerSession:
        """记录一条真人回复 (paused 期间由人工在闲鱼侧发出)."""
        session = await self.get(buyer_id)
        session.append(
            ChatMessage(role=ChatRole.HUMAN, text=text, image_urls=image_urls),
            limit=MESSAGE_HISTORY_LIMIT,
        )
        session.updated_at = _now_iso()
        await self._store.save(session)
        self._write(
            event="reply.human",
            actor=actor,
            target=buyer_id,
            summary=_summarize(text),
            extra={"state": session.state.value},
        )
        return session

    async def pause(
        self, buyer_id: str, *, reason: str, actor: str, event_id: str | None = None
    ) -> BuyerSession:
        """暂停自动回复; CLOSED 会话不允许再暂停."""
        session = await self.get(buyer_id)
        if session.state is SessionState.CLOSED:
            raise SessionTransitionError(f"会话 {buyer_id} 已关闭, 无法暂停")
        session.state = SessionState.PAUSED
        session.pause_reason = reason
        session.paused_by = actor
        session.control_version += 1
        session.pause_event_id = event_id
        session.updated_at = _now_iso()
        await self._store.save(session)
        self._write(
            event="session.pause",
            actor=actor,
            target=buyer_id,
            summary=reason,
            extra={"reason": reason, "actor": actor, "message_count": len(session.messages)},
        )
        return session

    async def resume(self, buyer_id: str, *, actor: str) -> tuple[BuyerSession, list[ChatMessage]]:
        """恢复自动回复; 仅 PAUSED 可恢复.

        返回最近 `history_limit` 条历史 (含 paused 期间的买家消息与真人回复),
        供 Agent 生成回复时作为上下文与口径基准.
        """
        session = await self.get(buyer_id)
        if session.state is not SessionState.PAUSED:
            raise SessionTransitionError(
                f"会话 {buyer_id} 当前状态为 {session.state.value}, 只有 paused 可恢复"
            )
        previous_pause_reason = session.pause_reason
        previous_paused_by = session.paused_by
        session.state = SessionState.AUTO
        session.pause_reason = None
        session.paused_by = None
        session.control_version += 1
        session.pause_event_id = None
        session.updated_at = _now_iso()
        await self._store.save(session)
        history = session.recent(self._history_limit)
        last_human = session.last_human_reply
        self._write(
            event="session.resume",
            actor=actor,
            target=buyer_id,
            summary=f"恢复自动回复 (原暂停原因: {previous_pause_reason or '未记录'})",
            extra={
                "reason": previous_pause_reason,
                "actor": actor,
                "paused_by": previous_paused_by,
                "history_size": len(history),
                "last_human_reply": last_human.text if last_human is not None else None,
            },
        )
        return session, history

    async def close(self, buyer_id: str, *, actor: str, reason: str) -> BuyerSession:
        """结束会话; 此后入站消息只审计不记录."""
        session = await self.get(buyer_id)
        session.state = SessionState.CLOSED
        session.control_version += 1
        session.pause_event_id = None
        session.pause_reason = None
        session.paused_by = None
        session.updated_at = _now_iso()
        await self._store.save(session)
        self._write(
            event="session.close",
            actor=actor,
            target=buyer_id,
            summary=reason,
            extra={"reason": reason, "actor": actor},
        )
        return session

    @staticmethod
    def _is_duplicate(session: BuyerSession, msg_id: str) -> bool:
        return session.has_inbound_id(msg_id) or any(
            message.msg_id == msg_id for message in session.messages
        )

    def _write(
        self,
        *,
        event: str,
        actor: str,
        target: str,
        summary: str = "",
        msg_id: str | None = None,
        result: str = "ok",
        extra: Mapping[str, Any] | None = None,
    ) -> None:
        self._audit.write(
            AuditEntry(
                event=event,
                actor=actor,
                target=target,
                msg_id=msg_id,
                summary=summary,
                result=result,
                extra=extra or {},
            )
        )
