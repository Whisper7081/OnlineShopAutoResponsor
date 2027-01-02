"""审计日志。

所有写操作（自动回复、QQ 群发送、会话状态切换、告警）都必须落审计，
记录时间、msg_id、内容摘要与结果。
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from core.audit_index import AuditIndex
from core.privacy import safe_fields, safe_text


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True, slots=True)
class AuditEntry:
    """一条审计记录。event 建议用 `session.pause` / `reply.sent` / `qq.notify` 这类命名。"""

    event: str
    actor: str
    target: str = ""
    msg_id: str | None = None
    summary: str = ""
    result: str = "ok"
    extra: Mapping[str, Any] = field(default_factory=dict)
    ts: str = field(default_factory=_now_iso)

    def __post_init__(self) -> None:
        summary = self.summary
        if self.event.startswith("message.") or self.event in {"reply.sent", "reply.human"}:
            summary = f"{self.event}（正文保存在业务记录）"
        object.__setattr__(self, "summary", safe_text(summary))
        object.__setattr__(self, "extra", safe_fields(self.extra))

    def to_dict(self) -> dict[str, Any]:
        return {
            "ts": self.ts,
            "event": self.event,
            "actor": self.actor,
            "target": self.target,
            "msg_id": self.msg_id,
            "summary": self.summary,
            "result": self.result,
            "extra": dict(self.extra),
        }


class AuditSink(Protocol):
    def write(self, entry: AuditEntry) -> None:
        """落一条审计记录；实现方不得吞掉异常。"""
        ...


class InMemoryAuditLog:
    """测试与本地调试用。"""

    def __init__(self) -> None:
        self.entries: list[AuditEntry] = []

    def write(self, entry: AuditEntry) -> None:
        self.entries.append(entry)

    def read_all(self) -> list[AuditEntry]:
        """按写入顺序返回快照副本；与 `JsonlAuditLog.read_all` 同一读取口径."""
        return list(self.entries)

    def events(self) -> list[str]:
        return [entry.event for entry in self.entries]


class JsonlAuditLog:
    """按行追加 JSON 的审计日志，文件写入失败直接抛出（不允许静默丢审计）。"""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._index = AuditIndex(path)
        self.invalid_lines = 0

    @property
    def path(self) -> Path:
        return self._path

    def write(self, entry: AuditEntry) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(entry.to_dict(), ensure_ascii=False)
        with self._lock, self._path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")

    def read_all(self) -> list[AuditEntry]:
        return self.query()[1]

    def query(
        self,
        *,
        limit: int | None = None,
        event: str | None = None,
        buyer_id: str | None = None,
        since: str | None = None,
        events: tuple[str, ...] | None = None,
        descending: bool = False,
        alert_kind: str | None = None,
        alerts_only: bool = False,
        include_system: bool = False,
    ) -> tuple[int, list[AuditEntry]]:
        with self._lock:
            count, rows, self.invalid_lines = self._index.query(
                limit=limit,
                event=event,
                buyer_id=buyer_id,
                since=since,
                events=events,
                descending=descending,
                alert_kind=alert_kind, alerts_only=alerts_only, include_system=include_system,
            )
            return count, [_entry_from_dict(row) for row in rows]


def _entry_from_dict(raw: Mapping[str, Any]) -> AuditEntry:
    return AuditEntry(
        event=str(raw.get("event", "")),
        actor=str(raw.get("actor", "")),
        target=str(raw.get("target", "")),
        msg_id=str(raw["msg_id"]) if raw.get("msg_id") is not None else None,
        summary=str(raw.get("summary", "")),
        result=str(raw.get("result", "")),
        extra=dict(raw.get("extra") or {}),
        ts=str(raw.get("ts", "")),
    )
