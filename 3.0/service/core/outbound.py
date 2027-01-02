"""统一出站策略：授权、状态门禁、护栏、幂等、审计与结果未知语义。

各出口（跨渠道自动回复、人工代发、定时任务）共用这一套判定，避免每条链路
各自实现导致口径漂移。仅依赖 `core/` 协议，不依赖 `agent/`。

- `send()`：网关自行经 `AdapterManager` 发送（自动回复、定时任务）；
- `precheck()` + `record()`：调用方使用自有发送端口（人工代发需要远端消息 ID），
  但判定与审计仍走同一套策略。
"""

from __future__ import annotations

import inspect
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from core.adapters import AdapterManager
from core.audit import AuditEntry, AuditSink
from core.channel import parse_umo

__all__ = [
    "OutboundGate",
    "OutboundRequest",
    "OutboundResult",
    "OutboundStatus",
    "StateChecker",
    "automatic_reply_allowed",
]


class OutboundStatus(StrEnum):
    SENT = "sent"
    BLOCKED = "blocked"
    DUPLICATE = "duplicate"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class OutboundRequest:
    """一次对外发送请求。`audience` 区分买家自动回复与运营侧消息。"""

    umo: str
    text: str
    actor: str
    event_id: str = ""
    audience: str = "buyer"  # buyer | operator
    require_guard: bool = True
    require_auto_state: bool = False  # 自动回复：paused/closed 均不得发送
    deny_closed: bool = True  # 人工/运营：closed 不得发送，paused 允许
    part: str = "0"


@dataclass(frozen=True, slots=True)
class OutboundResult:
    status: OutboundStatus
    umo: str
    reason: str = ""

    @property
    def sent(self) -> bool:
        return self.status is OutboundStatus.SENT


StateChecker = Callable[[str], "str | Awaitable[str]"]


class GuardChecker(Protocol):
    def __call__(self, text: str) -> object: ...


def automatic_reply_allowed(
    state: str,
    control_version: int,
    expected_version: int | None = None,
) -> bool:
    """自动回复的统一状态门禁：仅 AUTO 且控制版本未变化时允许。"""
    return state == "auto" and (expected_version is None or control_version == expected_version)


class OutboundGate:
    """所有出站路径共用的发送门禁与审计。"""

    def __init__(
        self,
        *,
        adapters: AdapterManager,
        guard_check: GuardChecker | None = None,
        audit: AuditSink | None = None,
        get_session_state: StateChecker | None = None,
        dedupe_window: int = 512,
    ) -> None:
        self._adapters = adapters
        self._guard_check = guard_check
        self._audit = audit
        self._get_session_state = get_session_state
        self._seen: deque[tuple[str, str, str]] = deque(maxlen=max(1, dedupe_window))
        self._seen_set: set[tuple[str, str, str]] = set()

    async def send(self, request: OutboundRequest) -> OutboundResult:
        """先判定，再经 AdapterManager 发送；任何异常按结果未知处理。"""
        checked = await self.precheck(request)
        if checked.status is not OutboundStatus.SENT:
            return checked
        try:
            await self._adapters.send_by_umo(request.umo, request.text)
        except Exception:
            return self.record(request, OutboundStatus.UNKNOWN, "send_unconfirmed")
        return self.record(request, OutboundStatus.SENT)

    async def precheck(self, request: OutboundRequest) -> OutboundResult:
        """授权、状态与护栏判定；通过时返回 SENT（表示允许发送，尚未发送）。"""
        key = (request.umo, request.event_id, request.part)
        if request.event_id and key in self._seen_set:
            return self.record(request, OutboundStatus.DUPLICATE, "duplicate")

        # 授权：适配器必须已注册且处于运行状态（与 AdapterManager 同一口径）。
        try:
            instance_id, _target_type, _target_id = parse_umo(request.umo)
        except ValueError:
            return self.record(request, OutboundStatus.BLOCKED, "invalid_umo")
        if self._adapters.get(instance_id) is None:
            return self.record(request, OutboundStatus.BLOCKED, "adapter_not_registered")
        if not self._adapters.is_running(instance_id):
            return self.record(request, OutboundStatus.BLOCKED, "adapter_stopped")

        # 状态门禁：自动回复 paused/closed 一律不发；人工/运营只拒绝 closed。
        if self._get_session_state is not None:
            state = self._get_session_state(request.umo)
            if inspect.isawaitable(state):
                state = await state
            if request.require_auto_state and state != "auto":
                return self.record(request, OutboundStatus.BLOCKED, f"session_{state}")
            if request.deny_closed and state == "closed":
                return self.record(request, OutboundStatus.BLOCKED, "session_closed")

        # 护栏：所有面向买家的文本必须过 guard_check。
        if request.require_guard and self._guard_check is not None:
            guard = self._guard_check(request.text)
            if not getattr(guard, "ok", False):
                return self.record(request, OutboundStatus.BLOCKED, "guard_blocked")
        return OutboundResult(status=OutboundStatus.SENT, umo=request.umo)

    def record(
        self, request: OutboundRequest, status: OutboundStatus, reason: str = ""
    ) -> OutboundResult:
        # 只有真正发送（已发送/结果未知）才占用幂等键；被拦截的请求不得阻塞后续合法发送。
        if request.event_id and status in (OutboundStatus.SENT, OutboundStatus.UNKNOWN):
            self._remember((request.umo, request.event_id, request.part))
        if self._audit is not None:
            event = {
                OutboundStatus.SENT: "outbound.sent",
                OutboundStatus.BLOCKED: "outbound.blocked",
                OutboundStatus.DUPLICATE: "outbound.duplicate",
                OutboundStatus.UNKNOWN: "outbound.unknown",
            }[status]
            self._audit.write(
                AuditEntry(
                    event=event,
                    actor=request.actor,
                    target=request.umo,
                    msg_id=request.event_id or None,
                    summary=f"{request.audience} 出站 {status.value}"
                    + (f"：{reason}" if reason else ""),
                    result="ok" if status is OutboundStatus.SENT else status.value,
                    extra={
                        "audience": request.audience,
                        "part": request.part,
                        "reason": reason,
                    },
                )
            )
        return OutboundResult(status=status, umo=request.umo, reason=reason)

    def _remember(self, key: tuple[str, str, str]) -> None:
        if key in self._seen_set:
            return
        if len(self._seen) == self._seen.maxlen:
            oldest = self._seen.popleft()
            self._seen_set.discard(oldest)
        self._seen.append(key)
        self._seen_set.add(key)
