"""QQ 群指令派发：白名单校验 + 指纹去重 + 调用会话状态机 / 闲鱼通道。

顺序即硬性约束（见 AGENTS.md §5.7）：
1. 幂等：同一条事件（event_id）只处理一次；
2. 白名单：发送者不在 `QQ_ADMIN_USER_IDS` → **忽略指令并告警**，绝不做状态变更；
3. 解析：非法参数只回用法提示，不触碰会话；
4. 执行：
   - pause/resume/status 走 `SessionMachine`（状态切换自带审计）；
   - **reply**：把真人内容经闲鱼通道代发给买家，记为 `human` 回复并暂停自动回复；
   - **note**：真人在闲鱼侧自己发过，只登记 `human` 口径并暂停自动回复。

本模块不直接发 QQ 消息：返回回复文本，由调用方发送（便于单测与替换通道）。
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import Protocol

from core.audit import AuditEntry, AuditSink
from core.notify import AlertNotice, Notifier
from qq.commands import USAGE_TEXT, CommandKind, parse_command
from qq.events import QQCommandEvent
from session.machine import SessionMachine
from session.models import BuyerSession, ChatMessage, SessionState, SessionTransitionError

#: 去重窗口大小（最近 N 条事件 id）。
DEDUPE_LIMIT = 256
#: 摘要/片段长度。
SUMMARY_LIMIT = 80
SNIPPET_LIMIT = 40
#: status 指令最多回显的最近消息条数。
STATUS_MESSAGE_LIMIT = 3


class HumanReplySender(Protocol):
    """把真人回复发到闲鱼买家（`XianyuChannel.send_to` 满足该协议）。"""

    async def send_to(self, buyer_id: str, text: str) -> str: ...


class HumanReplyError(RuntimeError):
    """真人回复代发失败（通道不可用 / 没有该买家会话 / 会话已关闭）。"""


@dataclass(frozen=True, slots=True)
class CommandOutcome:
    """指令处理结果；`reply` 为 None 表示不需要往群里回话。"""

    handled: bool
    reply: str | None = None
    reason: str | None = None


def _clip(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: max(limit - 1, 0)] + "…"


def _format_messages(messages: list[ChatMessage]) -> str:
    role_names = {"buyer": "买家", "agent": "客服(自动)", "human": "客服(真人)"}
    lines: list[str] = []
    for message in messages:
        name = role_names.get(str(message.role), str(message.role))
        lines.append(f"- {name}：{_clip(message.text, SNIPPET_LIMIT)}")
    return "\n".join(lines) if lines else "- （无消息记录）"


def format_status(session: BuyerSession) -> str:
    lines = [
        f"ℹ️ 会话 {session.buyer_id}：{session.state.value}",
        f"暂停原因：{session.pause_reason or '—'}",
        f"最近消息：\n{_format_messages(session.messages[-STATUS_MESSAGE_LIMIT:])}",
    ]
    return "\n".join(lines)


def format_resume(session: BuyerSession, history: list[ChatMessage]) -> str:
    last_human = session.last_human_reply
    baseline = (
        f"最近真人回复「{_clip(last_human.text, SNIPPET_LIMIT)}」"
        if last_human is not None
        else "（无真人回复，按默认回复规则继续）"
    )
    return (
        f"✅ 已恢复 {session.buyer_id} 的自动回复\n"
        f"历史：{len(history)} 条（含 paused 期间消息）\n"
        f"口径基准：{baseline}"
    )


class CommandDispatcher:
    def __init__(
        self,
        *,
        machine: SessionMachine,
        admin_ids: frozenset[str],
        audit: AuditSink,
        notifier: Notifier | None = None,
        sender: HumanReplySender | None = None,
        dedupe_limit: int = DEDUPE_LIMIT,
    ) -> None:
        self._machine = machine
        self._admin_ids = admin_ids
        self._audit = audit
        self._notifier = notifier
        self._sender = sender
        self._dedupe_limit = max(dedupe_limit, 1)
        self._seen: OrderedDict[str, None] = OrderedDict()

    @property
    def admin_count(self) -> int:
        return len(self._admin_ids)

    async def handle(self, event: QQCommandEvent) -> CommandOutcome:
        if self._is_duplicate(event.event_id):
            return CommandOutcome(handled=False, reason="duplicate")

        command = parse_command(event.text)
        if command.kind is CommandKind.NOT_COMMAND:
            return CommandOutcome(handled=False, reason="not_command")

        if not self._is_admin(event.sender_id):
            await self._deny(event)
            return CommandOutcome(handled=False, reason="not_admin")

        if command.kind is CommandKind.INVALID:
            self._write(
                event="qq.command.invalid",
                actor=f"qq:{event.sender_id}",
                target="",
                summary=command.error or "参数非法",
                result="rejected",
            )
            return CommandOutcome(
                handled=False,
                reply=f"❌ {command.error or '指令无法解析'}\n{USAGE_TEXT}",
                reason="invalid",
            )

        if command.kind is CommandKind.HELP:
            return CommandOutcome(handled=False, reply=USAGE_TEXT, reason="help")

        buyer_id = command.buyer_id or ""
        try:
            if command.kind is CommandKind.PAUSE:
                reply = await self._pause(event, buyer_id)
            elif command.kind is CommandKind.RESUME:
                reply = await self._resume(event, buyer_id)
            elif command.kind is CommandKind.REPLY:
                reply = await self._reply(event, buyer_id, command.content or "")
            elif command.kind is CommandKind.NOTE:
                reply = await self._note(event, buyer_id, command.content or "")
            else:
                reply = await self._status(buyer_id)
        except (SessionTransitionError, HumanReplyError) as exc:
            message = str(exc)
            self._write(
                event="qq.command.failed",
                actor=f"qq:{event.sender_id}",
                target=buyer_id,
                summary=message,
                result="failed",
            )
            return CommandOutcome(
                handled=True,
                reply=f"❌ {command.kind.value} {buyer_id} 失败：{message}",
                reason="failed",
            )

        self._write(
            event="qq.command",
            actor=f"qq:{event.sender_id}",
            target=buyer_id,
            summary=f"{command.kind.value} {buyer_id}",
            result="ok",
            extra={"command": command.kind.value},
        )
        return CommandOutcome(handled=True, reply=reply, reason="ok")

    # ------------------------------------------------------------------ 具体指令
    async def _pause(self, event: QQCommandEvent, buyer_id: str) -> str:
        session = await self._machine.pause(
            buyer_id, reason="qq_command", actor=f"qq:{event.sender_id}"
        )
        return f"✅ 已暂停 {session.buyer_id} 的自动回复（原因：qq_command）"

    async def _resume(self, event: QQCommandEvent, buyer_id: str) -> str:
        session, history = await self._machine.resume(
            buyer_id, actor=f"qq:{event.sender_id}"
        )
        return format_resume(session, history)

    async def _status(self, buyer_id: str) -> str:
        session = await self._machine.get(buyer_id)
        return format_status(session)

    async def _reply(self, event: QQCommandEvent, buyer_id: str, content: str) -> str:
        """真人接管代发：先发闲鱼，成功后才写历史并暂停（避免出现"记了但没发"）。"""
        actor = f"qq:{event.sender_id}"
        session = await self._machine.get(buyer_id)
        if session.state is SessionState.CLOSED:
            raise HumanReplyError("会话已关闭，不再发送")
        if self._sender is None:
            raise HumanReplyError("未接入闲鱼发送通道（XIANYU_BACKEND 未就绪）")
        try:
            remote_id = await self._sender.send_to(buyer_id, content)
        except Exception as exc:  # 通道侧失败一律转为可读错误，不把异常抛给 webhook/worker
            raise HumanReplyError(f"发送到闲鱼失败：{exc}") from exc

        await self._machine.record_human_reply(buyer_id, content, actor=actor)
        await self._machine.pause(buyer_id, reason="qq_human_reply", actor=actor)
        return (
            f"✅ 已代发给 {buyer_id}（消息ID：{remote_id}）并暂停自动回复\n"
            f"内容：{_clip(content, SNIPPET_LIMIT)}\n"
            f"处理完继续自动回复：resume {buyer_id}"
        )

    async def _note(self, event: QQCommandEvent, buyer_id: str, content: str) -> str:
        """只登记真人口径（真人在闲鱼侧自己回复过），并暂停自动回复。"""
        actor = f"qq:{event.sender_id}"
        session = await self._machine.get(buyer_id)
        if session.state is SessionState.CLOSED:
            raise HumanReplyError("会话已关闭，不再登记口径")
        await self._machine.record_human_reply(buyer_id, content, actor=actor)
        await self._machine.pause(buyer_id, reason="qq_human_note", actor=actor)
        return (
            f"✅ 已登记真人口径（{buyer_id}）并暂停自动回复\n"
            f"内容：{_clip(content, SNIPPET_LIMIT)}\n"
            f"Agent 恢复后将按这段内容保持口径：resume {buyer_id}"
        )

    # ------------------------------------------------------------------ 白名单
    def _is_admin(self, sender_id: str) -> bool:
        return sender_id in self._admin_ids

    async def _deny(self, event: QQCommandEvent) -> None:
        self._write(
            event="qq.command.denied",
            actor=f"qq:{event.sender_id}",
            target="",
            summary=_clip(event.text, SUMMARY_LIMIT),
            result="denied",
            extra={"sender_id": event.sender_id, "event_id": event.event_id},
        )
        if self._notifier is None:
            return
        await self._notifier.send_alert(
            AlertNotice(
                kind="command.denied",
                title="群指令被拒绝：发送者不在 QQ_ADMIN_USER_IDS 白名单",
                detail=(
                    f"发送者：{event.sender_id}\n"
                    f"指令：{_clip(event.text, SUMMARY_LIMIT)}\n"
                    "已忽略该指令，未做任何状态变更。"
                ),
                target=event.sender_id,
            )
        )

    # ------------------------------------------------------------------ 工具
    def _is_duplicate(self, event_id: str) -> bool:
        if not event_id:
            return False
        if event_id in self._seen:
            self._seen.move_to_end(event_id)
            self._write(
                event="qq.command.duplicate",
                actor="qq",
                target="",
                summary=event_id,
                result="skipped",
            )
            return True
        self._seen[event_id] = None
        while len(self._seen) > self._dedupe_limit:
            self._seen.popitem(last=False)
        return False

    def _write(
        self,
        *,
        event: str,
        actor: str,
        target: str,
        summary: str,
        result: str,
        extra: dict[str, str] | None = None,
    ) -> None:
        self._audit.write(
            AuditEntry(
                event=event,
                actor=actor,
                target=target,
                summary=summary[:SUMMARY_LIMIT],
                result=result,
                extra=extra or {},
            )
        )