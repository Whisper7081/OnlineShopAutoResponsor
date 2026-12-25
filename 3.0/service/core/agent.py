"""跨层 Agent 工具与运行轨迹协议（core/）。

所有平台适配层与统一管线仅依赖本模块协议，不直接 import `agent/`。
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

__all__ = [
    "AgentResult",
    "AgentRunner",
    "AgentTool",
    "AgentTrace",
    "InMemoryTraceStore",
    "JsonlTraceStore",
    "ToolAccess",
    "ToolCall",
    "ToolResult",
    "ToolSpec",
    "TraceStep",
    "TraceStore",
]


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class ToolAccess(StrEnum):
    READ = "read"
    WRITE = "write"


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """工具元数据；用于白名单校验与向模型声明参数。"""

    name: str
    description: str
    access: ToolAccess = ToolAccess.READ
    parameters: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ToolCall:
    """模型请求的一次工具调用。"""

    name: str
    arguments: Mapping[str, Any] = field(default_factory=dict)
    call_id: str = ""


@dataclass(frozen=True, slots=True)
class ToolResult:
    """工具执行返回的结果；触发人工接管时设 `escalate=True`。"""

    ok: bool
    output: str
    escalate: bool = False
    escalation_reason: str = ""
    summary: str = ""


class AgentTool(Protocol):
    """白名单工具协议。"""

    @property
    def spec(self) -> ToolSpec: ...

    async def run(
        self,
        arguments: Mapping[str, Any],
        *,
        umo: str,
        buyer_id: str,
    ) -> ToolResult: ...


@dataclass(frozen=True, slots=True)
class TraceStep:
    """Agent 循环中的单步轨迹。"""

    step: int
    kind: str  # tool_call / tool_rejected / final_reply / error / max_steps
    tool_name: str = ""
    access: str = ""
    summary: str = ""
    ok: bool = True
    duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "kind": self.kind,
            "tool_name": self.tool_name,
            "access": self.access,
            "summary": self.summary,
            "ok": self.ok,
            "duration_ms": self.duration_ms,
        }


@dataclass(slots=True)
class AgentTrace:
    """单次 Agent 推理的完整运行轨迹（供桌面端排障与审计面板展示）。"""

    umo: str
    event_id: str = ""
    matched_rules: list[str] = field(default_factory=list)
    steps: list[TraceStep] = field(default_factory=list)
    guard_blocked: bool = False
    guard_reasons: list[str] = field(default_factory=list)
    escalated: bool = False
    escalation_reason: str = ""
    total_ms: int = 0
    ts: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ts": self.ts,
            "umo": self.umo,
            "event_id": self.event_id,
            "matched_rules": list(self.matched_rules),
            "steps": [s.to_dict() for s in self.steps],
            "guard_blocked": self.guard_blocked,
            "guard_reasons": list(self.guard_reasons),
            "escalated": self.escalated,
            "escalation_reason": self.escalation_reason,
            "total_ms": self.total_ms,
        }


class TraceStore(Protocol):
    """运行轨迹存储协议。"""

    def record(self, trace: AgentTrace) -> None: ...

    def list_by_umo(self, umo: str, *, limit: int = 50) -> list[AgentTrace]: ...

    def list_recent(self, *, limit: int = 50) -> list[AgentTrace]: ...


class InMemoryTraceStore:
    """离线测试与默认内存轨迹存储。"""

    def __init__(self, max_per_umo: int = 100) -> None:
        self._max_per_umo = max(1, max_per_umo)
        self._data: dict[str, list[AgentTrace]] = {}

    def record(self, trace: AgentTrace) -> None:
        bucket = self._data.setdefault(trace.umo, [])
        bucket.append(trace)
        if len(bucket) > self._max_per_umo:
            del bucket[: len(bucket) - self._max_per_umo]

    def list_by_umo(self, umo: str, *, limit: int = 50) -> list[AgentTrace]:
        bucket = self._data.get(umo, [])
        return list(bucket[-max(1, limit) :])

    def list_recent(self, *, limit: int = 50) -> list[AgentTrace]:
        """合并各 UMO 桶，按时间戳倒序返回最近若干条。"""
        merged = [trace for bucket in self._data.values() for trace in bucket]
        merged.sort(key=lambda trace: trace.ts, reverse=True)
        return merged[: max(1, limit)]


def _step_from_dict(raw: Mapping[str, Any]) -> TraceStep:
    return TraceStep(
        step=int(raw.get("step", 0) or 0),
        kind=str(raw.get("kind", "")),
        tool_name=str(raw.get("tool_name", "")),
        access=str(raw.get("access", "")),
        summary=str(raw.get("summary", "")),
        ok=bool(raw.get("ok", True)),
        duration_ms=int(raw.get("duration_ms", 0) or 0),
    )


def _trace_from_dict(raw: Mapping[str, Any]) -> AgentTrace:
    raw_steps = raw.get("steps")
    steps = (
        [_step_from_dict(s) for s in raw_steps if isinstance(s, Mapping)]
        if isinstance(raw_steps, list)
        else []
    )
    raw_rules = raw.get("matched_rules")
    matched_rules = (
        [str(r) for r in raw_rules] if isinstance(raw_rules, list) else []
    )
    raw_guard = raw.get("guard_reasons")
    guard_reasons = (
        [str(r) for r in raw_guard] if isinstance(raw_guard, list) else []
    )
    return AgentTrace(
        umo=str(raw.get("umo", "")),
        event_id=str(raw.get("event_id", "")),
        matched_rules=matched_rules,
        steps=steps,
        guard_blocked=bool(raw.get("guard_blocked", False)),
        guard_reasons=guard_reasons,
        escalated=bool(raw.get("escalated", False)),
        escalation_reason=str(raw.get("escalation_reason", "")),
        total_ms=int(raw.get("total_ms", 0) or 0),
        ts=str(raw.get("ts") or _now_iso()),
    )


class JsonlTraceStore:
    """按行追加 JSON 的 Agent 运行轨迹存储，支持进程重启后按 `umo` 恢复。"""

    def __init__(self, path: Path, *, max_per_umo: int = 200) -> None:
        self._path = path
        self._max_per_umo = max(1, max_per_umo)
        self._lock = threading.Lock()
        self._loaded = False
        self._data: dict[str, list[AgentTrace]] = {}

    @property
    def path(self) -> Path:
        return self._path

    def _ensure_loaded_locked(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if not self._path.exists():
            return
        with self._path.open("r", encoding="utf-8") as fh:
            for line in fh:
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    raw = json.loads(stripped)
                except ValueError:
                    continue
                if not isinstance(raw, Mapping):
                    continue
                trace = _trace_from_dict(raw)
                if not trace.umo:
                    continue
                bucket = self._data.setdefault(trace.umo, [])
                bucket.append(trace)
                if len(bucket) > self._max_per_umo:
                    del bucket[: len(bucket) - self._max_per_umo]

    def record(self, trace: AgentTrace) -> None:
        line = json.dumps(trace.to_dict(), ensure_ascii=False)
        with self._lock:
            self._ensure_loaded_locked()
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(line + "\n")
            bucket = self._data.setdefault(trace.umo, [])
            bucket.append(trace)
            if len(bucket) > self._max_per_umo:
                del bucket[: len(bucket) - self._max_per_umo]

    def list_by_umo(self, umo: str, *, limit: int = 50) -> list[AgentTrace]:
        with self._lock:
            self._ensure_loaded_locked()
            bucket = self._data.get(umo, [])
            return list(bucket[-max(1, limit) :])

    def list_recent(self, *, limit: int = 50) -> list[AgentTrace]:
        """合并各 UMO 桶，按时间戳倒序返回最近若干条。"""
        with self._lock:
            self._ensure_loaded_locked()
            merged = [trace for bucket in self._data.values() for trace in bucket]
        merged.sort(key=lambda trace: trace.ts, reverse=True)
        return merged[: max(1, limit)]


@dataclass(frozen=True, slots=True)
class AgentResult:
    """Agent 运行器返回给统一管线的结果（尚未经过最终输出护栏）。"""

    reply: str
    trace: AgentTrace
    escalated: bool = False
    escalation_reason: str = ""


class AgentRunner(Protocol):
    """受控 Agent 运行器协议。"""

    async def run(
        self,
        *,
        umo: str,
        event_id: str,
        buyer_id: str,
        user_text: str,
        history: tuple[tuple[str, str], ...] = (),
        item_context: str = "",
        image_urls: tuple[str, ...] = (),
    ) -> AgentResult: ...
