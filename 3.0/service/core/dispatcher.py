"""QQ 群指令派发：白名单校验 + 指纹去重 + 调用会话状态机 / 闲鱼通道。

顺序即硬性约束（见 AGENTS.md §5.7）：
1. 幂等：同一条事件（event_id）只处理一次；
2. 白名单：发送者不在 `QQ_ADMIN_USER_IDS` → **忽略指令并告警**，绝不做状态变更；
3. 解析：非法参数只回用法提示，不触碰会话；
4. 执行：
   - pause/resume/status 走 `SessionMachine`（状态切换自带审计）；
   - **reply**：把真人内容经闲鱼通道代发给买家，记为 `human` 回复并暂停自动回复；
   - **note**：真人在闲鱼侧自己发过，只登记 `human` 口径并暂停自动回复。

自然语言指令（可选，`QQ_NL_ENABLED=true`）：
- 白名单成员 @机器人 说人话 → `IntentParser` 解析成 `ProposedAction`；
- **先回显提议、不执行**，等同一发送者回 `yes` 才执行（TTL 内有效），回 `no` 取消；
- 非白名单成员的闲聊既不解析也不告警，避免刷屏；解析失败一律不执行。

群内问答（可选，`QQ_CHAT_ENABLED=true`）：
- 白名单成员 @机器人 提问（且不是可执行的指令/动作）→ 调 LLM 回答到群里；
- 只回答：不写买家会话历史、不改会话状态；按人限频 + 按群限流，防刷 token。

本模块不直接发 QQ 消息：返回回复文本，由调用方发送（便于单测与替换通道）。
"""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from core.audit import AuditEntry, AuditSink
from core.channel import QQ_PROFILE, WECHAT_PROFILE, WECOM_PROFILE, ChannelProfile
from core.channel import CommandEvent as ChannelEvent
from core.chat import ChatResponder
from core.commands import USAGE_TEXT, Command, CommandKind, parse_command
from core.intent import BUYER_ID_PATTERN, IntentKind, IntentParser, ProposedAction
from core.learning import JournalSink
from core.notify import AlertNotice, Notifier, ReplyReporter, ReplyReportNotice
from core.outbound import OutboundGate, OutboundRequest, OutboundStatus
from session.machine import SessionMachine
from session.models import BuyerSession, ChatMessage, SessionState, SessionTransitionError

#: 去重窗口大小（最近 N 条事件 id）。
DEDUPE_LIMIT = 256
#: 摘要/片段长度。
SUMMARY_LIMIT = 80
SNIPPET_LIMIT = 40
#: status 指令最多回显的最近消息条数。
STATUS_MESSAGE_LIMIT = 3
#: 自然语言提议的默认确认有效期（秒）。
DEFAULT_CONFIRM_TTL_SECONDS = 120.0
#: 同时挂起的提议上限（每个 (群, 发送者) 一条）。
PENDING_LIMIT = 64
#: 群内问答默认限频：同一个人两次提问的最小间隔 / 单个群每分钟上限。
DEFAULT_CHAT_MIN_INTERVAL_SECONDS = 5.0
DEFAULT_CHAT_GROUP_PER_MINUTE = 20
DEFAULT_CHAT_MAX_CHARS = 300

#: 确认 / 取消词（大小写不敏感，允许尾随标点）。
CONFIRM_WORDS = frozenset({"yes", "y", "确认", "确定", "是", "执行", "ok", "好的", "好"})
CANCEL_WORDS = frozenset({"no", "n", "取消", "不用", "算了", "否", "不"})

#: 自然语言动作 → 明确指令（复用同一套执行逻辑）。
_INTENT_TO_COMMAND: dict[IntentKind, CommandKind] = {
    IntentKind.PAUSE: CommandKind.PAUSE,
    IntentKind.RESUME: CommandKind.RESUME,
    IntentKind.STATUS: CommandKind.STATUS,
    IntentKind.REPLY: CommandKind.REPLY,
    IntentKind.NOTE: CommandKind.NOTE,
}

#: 回显提议时用的中文动作说明。
_ACTION_LABELS: dict[CommandKind, str] = {
    CommandKind.PAUSE: "暂停该会话的自动回复",
    CommandKind.RESUME: "恢复该会话的自动回复",
    CommandKind.STATUS: "查询该会话状态",
    CommandKind.REPLY: "把内容代发到闲鱼该买家",
    CommandKind.NOTE: "登记该买家的真人口径",
    CommandKind.COPY_SEND: "把群里的内容原样转发给该买家",
    CommandKind.TAKEOVER: "切换当前渠道接管该买家",
}

#: 参与多渠道互斥锁的已知人工渠道展示名（避免多个渠道同时回同一买家）。
#: 统一从 ChannelProfile 派生，避免新增渠道时漏掉跨渠道接管识别。
_CHANNEL_DISPLAY_NAMES: dict[str, str] = {
    profile.name: profile.display_name
    for profile in (QQ_PROFILE, WECOM_PROFILE, WECHAT_PROFILE)
}

def _buyer_lock(machine: SessionMachine, buyer_id: str) -> asyncio.Lock:
    """兼容旧调用：锁统一放在 SessionMachine 上，供发送/暂停/指令共用。"""
    return machine.buyer_lock(buyer_id)


def _owner_channel(session: BuyerSession) -> str | None:
    """若会话当前处于 paused 且由某个已知人工渠道接管，返回该渠道名，否则返回 None。"""
    if session.state is not SessionState.PAUSED:
        return None
    paused_by = (session.paused_by or "").strip()
    if ":" in paused_by:
        prefix = paused_by.split(":", 1)[0].strip().lower()
        if prefix in _CHANNEL_DISPLAY_NAMES:
            return prefix
    reason = (session.pause_reason or "").strip().lower()
    for channel in _CHANNEL_DISPLAY_NAMES:
        if reason.startswith(f"{channel}_"):
            return channel
    return None


def _channel_display(channel: str) -> str:
    return _CHANNEL_DISPLAY_NAMES.get(channel, channel)


class HumanReplySender(Protocol):
    """把真人回复发到闲鱼买家（`XianyuChannel.send_to` / `send_image_to` 满足该协议）。"""

    async def send_to(self, buyer_id: str, text: str) -> str: ...

    async def send_image_to(
        self, buyer_id: str, image_url: str, *, width: int = 0, height: int = 0
    ) -> str: ...


class HumanReplyError(RuntimeError):
    """真人回复代发失败（通道不可用 / 没有该买家会话 / 会话已关闭）。"""


class ChannelConflictError(HumanReplyError):
    """会话当前正由其他渠道接管，为避免多渠道回复冲突而暂停当前渠道操作。"""


class BuyerResolutionError(HumanReplyError):
    """按昵称/ID 解析买家会话失败（未找到或存在重名买家）。"""


@dataclass(frozen=True, slots=True)
class CommandOutcome:
    """指令处理结果；`reply` 为 None 表示不需要往群里回话。"""

    handled: bool
    reply: str | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class _PendingAction:
    action: ProposedAction
    expires_at: float


def _clip(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: max(limit - 1, 0)] + "…"


def _normalize_word(text: str) -> str:
    """把确认/取消词归一化：去空白、小写、去尾随标点。"""
    word = " ".join(text.split()).strip().lower()
    return word.rstrip("。.!！?？,，~ ")


def _format_messages(messages: list[ChatMessage]) -> str:
    role_names = {"buyer": "买家", "agent": "客服(自动)", "human": "客服(真人)"}
    lines: list[str] = []
    for message in messages:
        name = role_names.get(str(message.role), str(message.role))
        lines.append(f"- {name}：{_clip(message.text, SNIPPET_LIMIT)}")
    return "\n".join(lines) if lines else "- （无消息记录）"


def _format_buyer_label(buyer_nick: str, buyer_id: str) -> str:
    nick = buyer_nick.strip()
    return f"{nick}（{buyer_id}）" if nick else buyer_id


def _resume_hint(buyer_nick: str, buyer_id: str) -> str:
    nick = buyer_nick.strip()
    if nick:
        target = f'"{nick}"' if " " in nick else nick
        return f"resume {target}（或 resume {buyer_id}）"
    return f"resume {buyer_id}"


def format_status(session: BuyerSession) -> str:
    label = _format_buyer_label(session.buyer_nick, session.buyer_id)
    lines = [
        f"ℹ️ 会话 {label}：{session.state.value}",
        f"暂停原因：{session.pause_reason or '—'}",
    ]
    owner = _owner_channel(session)
    if owner is not None:
        owner_label = _channel_display(owner)
        actor_suffix = f"（{session.paused_by}）" if session.paused_by else ""
        lines.append(f"接管渠道：{owner_label}{actor_suffix}")
    lines.append(f"最近消息：\n{_format_messages(session.messages[-STATUS_MESSAGE_LIMIT:])}")
    return "\n".join(lines)


def format_resume(session: BuyerSession, history: list[ChatMessage]) -> str:
    label = _format_buyer_label(session.buyer_nick, session.buyer_id)
    last_human = session.last_human_reply
    baseline = (
        f"最近真人回复「{_clip(last_human.text, SNIPPET_LIMIT)}」"
        if last_human is not None
        else "（无真人回复，按默认回复规则继续）"
    )
    return (
        f"✅ 已恢复 {label} 的自动回复\n"
        f"历史：{len(history)} 条（含 paused 期间消息）\n"
        f"口径基准：{baseline}"
    )


def format_proposal(action: ProposedAction, ttl_seconds: float) -> str:
    """把动作提议回显到群里；明确要求二次确认。"""
    command_kind = _INTENT_TO_COMMAND[action.kind]
    lines = [f"🤔 我理解为：{_ACTION_LABELS[command_kind]}（{action.buyer_id}）"]
    if action.content:
        lines.append(f"内容：{_clip(action.content, SNIPPET_LIMIT)}")
    if action.reason:
        lines.append(f"理由：{action.reason}")
    lines.append(f"回复 yes 确认执行 / no 取消（{ttl_seconds:.0f}s 内有效，仅你本人可确认）")
    lines.append("也可以直接用 /pause /resume /status /reply /note 指令。")
    return "\n".join(lines)


class CommandDispatcher:
    def __init__(
        self,
        *,
        machine: SessionMachine,
        admin_ids: frozenset[str],
        audit: AuditSink,
        allow_all_members: bool = False,
        notifier: Notifier | None = None,
        sender: HumanReplySender | None = None,
        intent_parser: IntentParser | None = None,
        nl_enabled: bool = False,
        confirm_ttl_seconds: float = DEFAULT_CONFIRM_TTL_SECONDS,
        chat_responder: ChatResponder | None = None,
        chat_enabled: bool = False,
        chat_max_chars: int = DEFAULT_CHAT_MAX_CHARS,
        chat_min_interval_seconds: float = DEFAULT_CHAT_MIN_INTERVAL_SECONDS,
        chat_group_per_minute: int = DEFAULT_CHAT_GROUP_PER_MINUTE,
        journal: JournalSink | None = None,
        dedupe_limit: int = DEDUPE_LIMIT,
        clock: Callable[[], float] = time.monotonic,
        profile: ChannelProfile = QQ_PROFILE,
        outbound_gate: OutboundGate | None = None,
    ) -> None:
        self._profile = profile
        self._machine = machine
        self._admin_ids = admin_ids
        self._allow_all_members = allow_all_members
        self._audit = audit
        self._notifier = notifier
        self._reporter: ReplyReporter | None = None
        self._sender = sender
        self._intent_parser = intent_parser
        self._nl_enabled = nl_enabled and intent_parser is not None
        self._confirm_ttl = max(confirm_ttl_seconds, 1.0)
        self._chat_responder = chat_responder
        self._chat_enabled = chat_enabled and chat_responder is not None
        self._chat_max_chars = max(chat_max_chars, 20)
        self._chat_min_interval = max(chat_min_interval_seconds, 0.0)
        self._chat_group_per_minute = max(chat_group_per_minute, 1)
        self._journal = journal
        self._clock = clock
        self._dedupe_limit = max(dedupe_limit, 1)
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._pending: dict[tuple[str, str], _PendingAction] = {}
        self._last_chat_at: dict[str, float] = {}
        self._group_chat_times: dict[str, deque[float]] = {}
        self._outbound = outbound_gate

    def set_reporter(self, reporter: ReplyReporter | None) -> None:
        """注入回复汇报旁路；失败不影响指令本身。"""
        self._reporter = reporter

    def set_outbound_gate(self, gate: OutboundGate | None) -> None:
        """注入统一出站网关；装配晚于 runtime 构造时使用。"""
        self._outbound = gate

    @property
    def admin_count(self) -> int:
        return len(self._admin_ids)

    @property
    def allow_all_members(self) -> bool:
        return self._allow_all_members

    @property
    def natural_language_enabled(self) -> bool:
        return self._nl_enabled

    @property
    def chat_enabled(self) -> bool:
        return self._chat_enabled

    async def handle(self, event: ChannelEvent) -> CommandOutcome:
        if self._is_duplicate(event.event_id):
            return CommandOutcome(handled=False, reason="duplicate")

        command = parse_command(event.text)
        if command.kind is CommandKind.NOT_COMMAND:
            return await self._handle_natural_language(event)

        if not self._is_admin(event.sender_id):
            await self._deny(event)
            return CommandOutcome(handled=False, reason="not_admin")

        if command.kind is CommandKind.INVALID:
            self._write(
                event=f"{self._profile.audit_prefix}.command.invalid",
                actor=f"{self._profile.actor_prefix}:{event.sender_id}",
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

        return await self._run_command(event, command, source="explicit")

    # ------------------------------------------------------------ 自然语言指令
    async def _handle_natural_language(self, event: ChannelEvent) -> CommandOutcome:
        key = (event.group_openid, event.sender_id)
        pending = self._pop_pending(key)
        if pending is not None:
            word = _normalize_word(event.text)
            if word in CONFIRM_WORDS:
                return await self._confirm(event, pending.action)
            if word in CANCEL_WORDS:
                self._write(
                    event=f"{self._profile.audit_prefix}.nl.cancelled",
                    actor=f"{self._profile.actor_prefix}:{event.sender_id}",
                    target=pending.action.buyer_id or "",
                    summary=_clip(event.text, SUMMARY_LIMIT),
                    result="ok",
                )
                return CommandOutcome(
                    handled=False, reply="好的，已取消，未执行任何操作。", reason="nl_cancelled"
                )
            # 其他内容视为新请求，旧提议作废（继续往下解析）

        if not self._nl_enabled or self._intent_parser is None:
            return await self._fallback_chat(event)
        if not self._is_admin(event.sender_id):
            # 非白名单成员的闲聊：不解析、不告警（避免群里每句话都刷告警）
            return CommandOutcome(handled=False, reason="not_command")

        try:
            action = await self._intent_parser.parse(event.text)
        except Exception as exc:  # 模型不可用/超时：不执行任何操作
            self._write(
                event=f"{self._profile.audit_prefix}.nl.failed",
                actor=f"{self._profile.actor_prefix}:{event.sender_id}",
                target="",
                summary=f"{type(exc).__name__}: {exc}"[:SUMMARY_LIMIT],
                result="error",
            )
            return CommandOutcome(
                handled=False,
                reply="🤔 我暂时理解不了这句（模型不可用或超时），请直接用明确指令：\n"
                + USAGE_TEXT,
                reason="nl_failed",
            )

        if action.kind is IntentKind.NONE or not action.buyer_id:
            # 不是对买家执行的动作 → 若开了群内问答，就当普通提问来答
            if self._chat_enabled:
                return await self._handle_chat(event)
            self._write(
                event=f"{self._profile.audit_prefix}.nl.none",
                actor=f"{self._profile.actor_prefix}:{event.sender_id}",
                target="",
                summary=_clip(action.reason or event.text, SUMMARY_LIMIT),
                result="ok",
            )
            return CommandOutcome(
                handled=False,
                reply="🤔 没识别出要对哪个买家做什么操作。\n" + USAGE_TEXT,
                reason="nl_none",
            )

        if action.kind is IntentKind.STATUS:
            # 只读查询不二次确认，直接回答；写操作仍要确认
            raw_target = action.buyer_id.strip()
            target_arg = f'"{raw_target}"' if " " in raw_target else raw_target
            command = parse_command(f"status {target_arg}")
            return await self._run_command(event, command, source="nl")

        self._remember_pending(key, action)
        self._write(
            event=f"{self._profile.audit_prefix}.nl.proposed",
            actor=f"{self._profile.actor_prefix}:{event.sender_id}",
            target=action.buyer_id,
            summary=f"{action.kind.value} {action.buyer_id}",
            result="ok",
            extra={"kind": action.kind.value, "buyer_id": action.buyer_id},
        )
        return CommandOutcome(
            handled=False,
            reply=format_proposal(action, self._confirm_ttl),
            reason="nl_proposed",
        )

    async def _confirm(self, event: ChannelEvent, action: ProposedAction) -> CommandOutcome:
        self._write(
            event=f"{self._profile.audit_prefix}.nl.confirmed",
            actor=f"{self._profile.actor_prefix}:{event.sender_id}",
            target=action.buyer_id or "",
            summary=f"{action.kind.value} {action.buyer_id}",
            result="ok",
        )
        raw_target = (action.buyer_id or "").strip()
        target_arg = f'"{raw_target}"' if " " in raw_target else raw_target
        command = parse_command(f"{action.kind.value} {target_arg} {action.content or ''}".strip())
        if command.kind is CommandKind.INVALID:
            return CommandOutcome(
                handled=False,
                reply=f"❌ 提议已确认但参数不合法：{command.error}\n{USAGE_TEXT}",
                reason="nl_invalid",
            )
        return await self._run_command(event, command, source="natural_language")

    # ---------------------------------------------------------------- 群内问答
    async def _fallback_chat(self, event: ChannelEvent) -> CommandOutcome:
        """未开启自然语言指令时：只有开了群内问答、且发送者在白名单，才回答。"""
        if not self._chat_enabled or not self._is_admin(event.sender_id):
            return CommandOutcome(handled=False, reason="not_command")
        return await self._handle_chat(event)

    async def _handle_chat(self, event: ChannelEvent) -> CommandOutcome:
        """白名单成员 @机器人 提问 → LLM 回答；只回答，不碰买家会话状态。"""
        if self._chat_responder is None:
            return CommandOutcome(handled=False, reason="not_command")
        now = self._clock()
        last = self._last_chat_at.get(event.sender_id)
        if last is not None and now - last < self._chat_min_interval:
            self._write(
                event=f"{self._profile.audit_prefix}.chat",
                actor=f"{self._profile.actor_prefix}:{event.sender_id}",
                target="",
                summary="提问过于频繁，已限流",
                result="rate_limited",
            )
            return CommandOutcome(
                handled=False,
                reply="⏳ 你问得有点快，稍等几秒再问。",
                reason="chat_rate_limited",
            )

        window = self._group_chat_times.setdefault(event.group_openid, deque())
        while window and window[0] < now - 60.0:
            window.popleft()
        if len(window) >= self._chat_group_per_minute:
            self._write(
                event=f"{self._profile.audit_prefix}.chat",
                actor=f"{self._profile.actor_prefix}:{event.sender_id}",
                target=event.group_openid,
                summary="本群提问过于频繁，已限流",
                result="rate_limited",
            )
            return CommandOutcome(
                handled=False,
                reply="⏳ 本群问得有点频繁，稍后再问。",
                reason="chat_rate_limited",
            )

        self._last_chat_at[event.sender_id] = now
        window.append(now)
        try:
            answer = await self._chat_responder.answer(event.text)
        except Exception as exc:  # 模型不可用：不重试轰炸，回兜底话术
            self._write(
                event=f"{self._profile.audit_prefix}.chat",
                actor=f"{self._profile.actor_prefix}:{event.sender_id}",
                target="",
                summary=f"{type(exc).__name__}: {exc}"[:SUMMARY_LIMIT],
                result="error",
            )
            return CommandOutcome(
                handled=False,
                reply="😵 我现在答不了（模型不可用），请稍后再问或直接用指令。",
                reason="chat_failed",
            )

        answer = _clip(answer, self._chat_max_chars)
        self._write(
            event=f"{self._profile.audit_prefix}.chat",
            actor=f"{self._profile.actor_prefix}:{event.sender_id}",
            target="",
            summary=_clip(event.text, SUMMARY_LIMIT),
            result="ok",
            extra={"answer_chars": str(len(answer))},
        )
        return CommandOutcome(handled=False, reply=answer, reason="chat")

    # ------------------------------------------------------------------ 执行
    async def _resolve_target(self, raw_target: str, *, is_quoted: bool = False) -> str:
        """把用户输入的昵称或 buyer_id 精确解析为底层 buyer_id。"""
        sessions = await self._machine.list_sessions()
        for session in sessions:
            if session.buyer_id == raw_target:
                return session.buyer_id

        normalized = raw_target.strip().lower()
        nick_matches = [
            session
            for session in sessions
            if session.buyer_nick.strip() and session.buyer_nick.strip().lower() == normalized
        ]
        if len(nick_matches) == 1:
            return nick_matches[0].buyer_id
        if len(nick_matches) > 1:
            candidates: list[str] = []
            for session in nick_matches[:5]:
                last = session.messages[-1].text if session.messages else "（无消息）"
                candidates.append(
                    f"- {session.buyer_nick}（{session.buyer_id}）｜{_clip(last, 24)}"
                )
            raise BuyerResolutionError(
                f"存在 {len(nick_matches)} 个名为「{raw_target}」的买家，"
                "请改用对应 buyer_id 执行：\n" + "\n".join(candidates)
            )

        if not is_quoted and BUYER_ID_PATTERN.match(raw_target):
            return raw_target
        raise BuyerResolutionError(
            f"未找到闲鱼昵称为「{raw_target}」的买家会话，请核对用户名或使用 buyer_id"
        )

    async def _run_command(
        self, event: ChannelEvent, command: Command, *, source: str
    ) -> CommandOutcome:
        raw_target = command.buyer_id or ""
        kind = command.kind
        resolved_buyer_id = raw_target
        try:
            resolved_buyer_id = await self._resolve_target(
                raw_target, is_quoted=command.target_is_quoted
            )
            if kind is CommandKind.PAUSE:
                reply = await self._pause(event, resolved_buyer_id)
            elif kind is CommandKind.RESUME:
                reply = await self._resume(event, resolved_buyer_id)
            elif kind is CommandKind.REPLY:
                reply = await self._reply(event, resolved_buyer_id, command.content or "")
            elif kind is CommandKind.NOTE:
                reply = await self._note(event, resolved_buyer_id, command.content or "")
            elif kind is CommandKind.COPY_SEND:
                reply = await self._copy_send(event, resolved_buyer_id, command.content or "")
            elif kind is CommandKind.TAKEOVER:
                reply = await self._takeover(event, resolved_buyer_id)
            else:
                reply = await self._status(resolved_buyer_id)
        except (SessionTransitionError, HumanReplyError) as exc:
            message = str(exc)
            self._write(
                event=f"{self._profile.audit_prefix}.command.failed",
                actor=f"{self._profile.actor_prefix}:{event.sender_id}",
                target=resolved_buyer_id,
                summary=message,
                result="failed",
                extra={"source": source, "raw_target": raw_target},
            )
            return CommandOutcome(
                handled=True,
                reply=f"❌ {kind.value} {raw_target} 失败：{message}",
                reason="failed",
            )

        self._write(
            event=f"{self._profile.audit_prefix}.command",
            actor=f"{self._profile.actor_prefix}:{event.sender_id}",
            target=resolved_buyer_id,
            summary=f"{kind.value} {resolved_buyer_id}",
            result="ok",
            extra={"command": kind.value, "source": source},
        )
        return CommandOutcome(handled=True, reply=reply, reason="ok")

    def _ensure_channel_available(
        self, session: BuyerSession, *, buyer_id: str, actor: str, action: str
    ) -> None:
        """跨渠道互斥保护：若另一渠道正在接管该买家，拒绝当前渠道写入并审计。"""
        owner = _owner_channel(session)
        if owner is None or owner == self._profile.name:
            return
        owner_display = _channel_display(owner)
        owner_actor = session.paused_by or owner
        self._write(
            event=f"{self._profile.audit_prefix}.channel.conflict",
            actor=actor,
            target=buyer_id,
            summary=f"{self._profile.name} 的 {action} 被拦截：当前由 {owner} 接管",
            result="blocked",
            extra={
                "action": action,
                "owner_channel": owner,
                "owner_actor": owner_actor,
            },
        )
        raise ChannelConflictError(
            f"该买家当前正由 {owner_display} 通道接管中（操作者：{owner_actor}），"
            f"为避免多渠道回复冲突已暂停{self._profile.display_name}操作；"
            f"如需切换接管请发送：takeover {buyer_id}"
        )

    # ------------------------------------------------------------------ 具体指令
    async def _pause(self, event: ChannelEvent, buyer_id: str) -> str:
        actor = f"{self._profile.actor_prefix}:{event.sender_id}"
        async with _buyer_lock(self._machine, buyer_id):
            session = await self._machine.get(buyer_id)
            self._ensure_channel_available(
                session, buyer_id=buyer_id, actor=actor, action="pause"
            )
            session = await self._machine.pause(
                buyer_id,
                reason=f"{self._profile.pause_reason_prefix}command",
                actor=actor,
            )
        label = _format_buyer_label(session.buyer_nick, session.buyer_id)
        return f"✅ 已暂停 {label} 的自动回复（原因：{self._profile.pause_reason_prefix}command）"

    async def _takeover(self, event: ChannelEvent, buyer_id: str) -> str:
        """显式切换接管渠道：将当前渠道设为该买家的唯一接管方并保持自动回复暂停。"""
        actor = f"{self._profile.actor_prefix}:{event.sender_id}"
        async with _buyer_lock(self._machine, buyer_id):
            session = await self._machine.get(buyer_id)
            previous_owner = _owner_channel(session)
            session = await self._machine.pause(
                buyer_id,
                reason=f"{self._profile.pause_reason_prefix}takeover",
                actor=actor,
            )
        label = _format_buyer_label(session.buyer_nick, session.buyer_id)
        if previous_owner and previous_owner != self._profile.name:
            prev_display = _channel_display(previous_owner)
            return (
                f"✅ 已由 {self._profile.display_name} 接管 {label}"
                f"（原接管渠道：{prev_display} 已暂停）\n"
                f"处理完继续自动回复：{_resume_hint(session.buyer_nick, buyer_id)}"
            )
        return (
            f"✅ 已由 {self._profile.display_name} 接管 {label} 并暂停自动回复\n"
            f"处理完继续自动回复：{_resume_hint(session.buyer_nick, buyer_id)}"
        )

    async def _resume(self, event: ChannelEvent, buyer_id: str) -> str:
        async with _buyer_lock(self._machine, buyer_id):
            session, history = await self._machine.resume(
                buyer_id, actor=f"{self._profile.actor_prefix}:{event.sender_id}"
            )
        return format_resume(session, history)

    async def _status(self, buyer_id: str) -> str:
        session = await self._machine.get(buyer_id)
        return format_status(session)

    async def _reply(self, event: ChannelEvent, buyer_id: str, content: str) -> str:
        """真人接管代发：先发闲鱼，成功后才写历史并暂停（避免出现"记了但没发"）。"""
        actor = f"{self._profile.actor_prefix}:{event.sender_id}"
        async with _buyer_lock(self._machine, buyer_id):
            session = await self._machine.get(buyer_id)
            if session.state is SessionState.CLOSED:
                raise HumanReplyError("会话已关闭，不再发送")
            self._ensure_channel_available(
                session, buyer_id=buyer_id, actor=actor, action="reply"
            )
            if self._sender is None:
                raise HumanReplyError("未接入闲鱼发送通道（XIANYU_BACKEND 未就绪）")
            gate = self._outbound
            request: OutboundRequest | None = None
            if gate is not None:
                request = OutboundRequest(
                    umo=f"xianyu_default:buyer:{buyer_id}",
                    text=content,
                    actor=actor,
                    event_id=f"{event.event_id}:reply",
                    audience="operator",
                    require_guard=True,
                    require_auto_state=False,
                )
                gate_result = await gate.precheck(request)
                if gate_result.status is not OutboundStatus.SENT:
                    raise HumanReplyError(f"发送被统一出站策略拒绝：{gate_result.reason}")
            try:
                remote_id = await self._sender.send_to(buyer_id, content)
            except Exception as exc:  # 通道侧失败一律转为可读错误，不把异常抛给 webhook/worker
                if gate is not None and request is not None:
                    gate.record(request, OutboundStatus.UNKNOWN, "send_unconfirmed")
                raise HumanReplyError(f"发送到闲鱼失败：{exc}") from exc
            if gate is not None and request is not None:
                gate.record(request, OutboundStatus.SENT)

            await self._machine.record_human_reply(buyer_id, content, actor=actor)
            session = await self._machine.pause(
                buyer_id, reason=f"{self._profile.pause_reason_prefix}human_reply", actor=actor
            )
            self._journal_human(buyer_id, content, "human_reply", buyer_nick=session.buyer_nick)
        await self._report_reply(
            text=content, buyer_id=buyer_id, mode="human", actor=actor
        )
        label = _format_buyer_label(session.buyer_nick, buyer_id)
        return (
            f"✅ 已代发给 {label}（消息ID：{remote_id}）并暂停自动回复\n"
            f"内容：{_clip(content, SNIPPET_LIMIT)}\n"
            f"处理完继续自动回复：{_resume_hint(session.buyer_nick, buyer_id)}"
        )

    async def _note(self, event: ChannelEvent, buyer_id: str, content: str) -> str:
        """只登记真人口径（真人在闲鱼侧自己回复过），并暂停自动回复。"""
        actor = f"{self._profile.actor_prefix}:{event.sender_id}"
        async with _buyer_lock(self._machine, buyer_id):
            session = await self._machine.get(buyer_id)
            if session.state is SessionState.CLOSED:
                raise HumanReplyError("会话已关闭，不再登记口径")
            self._ensure_channel_available(
                session, buyer_id=buyer_id, actor=actor, action="note"
            )
            await self._machine.record_human_reply(buyer_id, content, actor=actor)
            session = await self._machine.pause(
                buyer_id, reason=f"{self._profile.pause_reason_prefix}human_note", actor=actor
            )
            self._journal_human(buyer_id, content, "human_note", buyer_nick=session.buyer_nick)
        label = _format_buyer_label(session.buyer_nick, buyer_id)
        return (
            f"✅ 已登记真人口径（{label}）并暂停自动回复\n"
            f"内容：{_clip(content, SNIPPET_LIMIT)}\n"
            f"Agent 恢复后将按这段内容保持口径：{_resume_hint(session.buyer_nick, buyer_id)}"
        )

    async def _copy_send(self, event: ChannelEvent, buyer_id: str, content: str) -> str:
        """copysend：群里这条消息的文字+图片原样转发给闲鱼买家，并暂停自动回复。

        文字与图片分别发送；图片失败不回滚已发文字，但会把失败原因回显到群里，
        避免“以为发了实际没发”。图片按 URL 发送（pyxianyu 直接透传 URL）。
        """
        actor = f"{self._profile.actor_prefix}:{event.sender_id}"
        images = event.image_attachments
        text = content.strip()
        if not text and not images:
            raise HumanReplyError("copysend 需要文字或图片，例如：copysend 123456 你好")
        async with _buyer_lock(self._machine, buyer_id):
            session = await self._machine.get(buyer_id)
            if session.state is SessionState.CLOSED:
                raise HumanReplyError("会话已关闭，不再发送")
            self._ensure_channel_available(
                session, buyer_id=buyer_id, actor=actor, action="copysend"
            )
            if self._sender is None:
                raise HumanReplyError("未接入闲鱼发送通道（XIANYU_BACKEND 未就绪）")

            if text:
                if self._outbound is not None:
                    text_request = OutboundRequest(
                        umo=f"xianyu_default:buyer:{buyer_id}",
                        text=text,
                        actor=actor,
                        event_id=f"{event.event_id}:copysend:text",
                        audience="operator",
                        require_guard=True,
                        require_auto_state=False,
                    )
                    gate_result = await self._outbound.precheck(text_request)
                    if gate_result.status is not OutboundStatus.SENT:
                        raise HumanReplyError(
                            f"文字发送被统一出站策略拒绝：{gate_result.reason}"
                        )
                    try:
                        await self._sender.send_to(buyer_id, text)
                    except Exception as exc:  # 文字都发不出去就整体失败，不记录口径
                        self._outbound.record(
                            text_request, OutboundStatus.UNKNOWN, "send_unconfirmed"
                        )
                        raise HumanReplyError(f"发送文字到闲鱼失败：{exc}") from exc
                    self._outbound.record(text_request, OutboundStatus.SENT)
                else:
                    try:
                        await self._sender.send_to(buyer_id, text)
                    except Exception as exc:  # 文字都发不出去就整体失败，不记录口径
                        raise HumanReplyError(f"发送文字到闲鱼失败：{exc}") from exc

            sent_image_urls: list[str] = []
            image_errors: list[str] = []
            for image in images:
                try:
                    await self._sender.send_image_to(
                        buyer_id, image.url, width=image.width, height=image.height
                    )
                except Exception as exc:  # 单张失败继续发下一张
                    image_errors.append(str(exc))
                    continue
                sent_image_urls.append(image.url)

            sent_images = len(sent_image_urls)
            summary = text if text else f"[图片 x{len(images)}]"
            await self._machine.record_human_reply(
                buyer_id, summary, actor=actor, image_urls=tuple(sent_image_urls)
            )
            session = await self._machine.pause(
                buyer_id, reason=f"{self._profile.pause_reason_prefix}human_copy", actor=actor
            )
            self._journal_human(
                buyer_id,
                summary,
                "copysend",
                buyer_nick=session.buyer_nick,
                image_urls=tuple(sent_image_urls),
            )
            self._write(
                event=f"{self._profile.audit_prefix}.copysend",
                actor=actor,
                target=buyer_id,
                summary=_clip(summary, SUMMARY_LIMIT),
                result="ok",
                extra={
                    "images_sent": str(sent_images),
                    "images_failed": str(len(image_errors)),
                    "has_text": "1" if text else "0",
                },
            )
        await self._report_reply(
            text=summary, buyer_id=buyer_id, mode="human", actor=actor
        )
        label = _format_buyer_label(session.buyer_nick, buyer_id)
        lines = [f"✅ 已原样转发给 {label}，并暂停自动回复"]
        if text:
            lines.append(f"文字：{_clip(text, SNIPPET_LIMIT)}")
        if images:
            lines.append(f"图片：成功 {sent_images}/{len(images)} 张")
        if image_errors:
            lines.append(
                f"⚠️ 部分图片发送失败（{self._profile.display_name} 图片链接可能已过期）："
                + _clip("；".join(image_errors), SNIPPET_LIMIT)
            )
        lines.append(f"处理完继续自动回复：{_resume_hint(session.buyer_nick, buyer_id)}")
        return "\n".join(lines)

    # ------------------------------------------------------------------ 待确认提议
    def _remember_pending(self, key: tuple[str, str], action: ProposedAction) -> None:
        if len(self._pending) >= PENDING_LIMIT:
            self._pending.pop(next(iter(self._pending)), None)
        self._pending[key] = _PendingAction(
            action=action, expires_at=self._clock() + self._confirm_ttl
        )

    def _pop_pending(self, key: tuple[str, str]) -> _PendingAction | None:
        pending = self._pending.pop(key, None)
        if pending is None:
            return None
        if self._clock() >= pending.expires_at:
            return None
        return pending

    # ------------------------------------------------------------------ 白名单
    def _is_admin(self, sender_id: str) -> bool:
        if self._allow_all_members:
            return bool(sender_id.strip())
        return sender_id in self._admin_ids

    async def _deny(self, event: ChannelEvent) -> None:
        self._write(
            event=f"{self._profile.audit_prefix}.command.denied",
            actor=f"{self._profile.actor_prefix}:{event.sender_id}",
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
                title=f"群指令被拒绝：发送者不在 {self._profile.admin_setting} 白名单",
                detail=(
                    f"发送者：{event.sender_id}\n"
                    f"指令：{_clip(event.text, SUMMARY_LIMIT)}\n"
                    "已忽略该指令，未做任何状态变更。"
                ),
                target=event.sender_id,
            )
        )

    # ------------------------------------------------------------------ 工具
    def _journal_human(
        self,
        buyer_id: str,
        text: str,
        kind: str,
        *,
        buyer_nick: str = "",
        image_urls: tuple[str, ...] = (),
    ) -> None:
        """把真人回复写进学习流水；失败只记审计，不影响指令结果。"""
        if self._journal is None:
            return
        try:
            self._journal.record(
                buyer_id=buyer_id,
                role="human",
                text=text,
                kind=kind,
                buyer_nick=buyer_nick,
                image_urls=image_urls,
            )
        except Exception as exc:  # 学习落盘失败不得影响已完成的指令
            self._write(
                event=f"{self._profile.audit_prefix}.command.failed",
                actor=self._profile.actor_prefix,
                target=buyer_id,
                summary=f"journal: {type(exc).__name__}: {exc}"[:SUMMARY_LIMIT],
                result="error",
            )

    def _is_duplicate(self, event_id: str) -> bool:
        if not event_id:
            return False
        if event_id in self._seen:
            self._seen.move_to_end(event_id)
            self._write(
                event=f"{self._profile.audit_prefix}.command.duplicate",
                actor=self._profile.actor_prefix,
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

    async def _report_reply(
        self, *, text: str, buyer_id: str, mode: str, actor: str
    ) -> None:
        """把本渠道发出的回复摘要汇报到旁路（QQ 群）；失败静默，不影响指令。"""
        # QQ 群自己发起的回复不再回灌到同一个群，避免刷屏
        if self._reporter is None or self._profile.name == "qq":
            return
        try:
            await self._reporter.send_reply_report(
                ReplyReportNotice(
                    channel=self._profile.name,
                    target_ref=buyer_id,
                    text=_clip(text, SNIPPET_LIMIT),
                    actor=actor,
                    mode=mode,
                )
            )
        except Exception:
            return
