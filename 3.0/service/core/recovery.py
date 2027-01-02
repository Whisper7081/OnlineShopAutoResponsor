"""持久化投递/通知台账。结果未知不自动重发，必须人工核对。

这里是本地业务数据，不是审计；接口只返回控制字段，不返回聊天正文。
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4


class RecoveryStore:
    def __init__(self, path: Path | None = None) -> None:
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path) if path else ":memory:", check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS recovery ("
                "id TEXT PRIMARY KEY, buyer_id TEXT NOT NULL, msg_id TEXT NOT NULL, "
                "kind TEXT NOT NULL, part TEXT NOT NULL, state TEXT NOT NULL, "
                "payload TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, "
                "updated_at TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', "
                "UNIQUE(buyer_id,msg_id,kind,part))"
            )
            self._db.execute("CREATE INDEX IF NOT EXISTS recovery_state ON recovery(state)")

    async def prepare(
        self, buyer_id: str, msg_id: str, kind: str, payload: dict[str, Any], part: str = "0"
    ) -> dict[str, Any]:
        def operation() -> dict[str, Any]:
            with self._lock, self._db:
                self._db.execute(
                    "INSERT OR IGNORE INTO recovery "
                    "(id,buyer_id,msg_id,kind,part,state,payload,updated_at) "
                    "VALUES (?,?,?,?,?,'pending',?,?)",
                    (
                        uuid4().hex,
                        buyer_id,
                        msg_id,
                        kind,
                        part,
                        json.dumps(payload, ensure_ascii=False),
                        self._now(),
                    ),
                )
                row = self._db.execute(
                    "SELECT * FROM recovery WHERE buyer_id=? AND msg_id=? AND kind=? AND part=?",
                    (buyer_id, msg_id, kind, part),
                ).fetchone()
                return self._record(row)

        return await asyncio.to_thread(operation)

    async def update(self, job_id: str, state: str, *, reason: str = "") -> None:
        def operation() -> None:
            with self._lock, self._db:
                self._db.execute(
                    "UPDATE recovery SET state=?, reason=?, updated_at=?, "
                    "attempts=attempts+? WHERE id=?",
                    (state, reason, self._now(), int(state == "sending"), job_id),
                )

        await asyncio.to_thread(operation)

    async def list(self, *, unresolved: bool = True) -> list[dict[str, Any]]:
        def operation() -> list[dict[str, Any]]:
            with self._lock:
                where = (
                    "WHERE state NOT IN ('confirmed','resolved','cancelled')" if unresolved else ""
                )
                return [
                    self._record(row)
                    for row in self._db.execute(
                        f"SELECT * FROM recovery {where} ORDER BY updated_at,id"
                    )
                ]

        return await asyncio.to_thread(operation)

    async def get(self, job_id: str) -> dict[str, Any] | None:
        def operation() -> dict[str, Any] | None:
            with self._lock:
                row = self._db.execute("SELECT * FROM recovery WHERE id=?", (job_id,)).fetchone()
                return self._record(row) if row else None

        return await asyncio.to_thread(operation)

    async def recover_interrupted(self) -> None:
        def operation() -> None:
            with self._lock, self._db:
                self._db.execute(
                    "UPDATE recovery SET state='unknown',reason='interrupted',updated_at=? "
                    "WHERE state IN ('sending','processing')",
                    (self._now(),),
                )

        await asyncio.to_thread(operation)

    async def aclose(self) -> None:
        def operation() -> None:
            with self._lock:
                self._db.close()

        await asyncio.to_thread(operation)

    @staticmethod
    def _record(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["payload"] = json.loads(result["payload"])
        return result

    @staticmethod
    def _now() -> str:
        return datetime.now(UTC).isoformat(timespec="microseconds")


def public_job(job: dict[str, Any]) -> dict[str, Any]:
    return {
        key: job[key]
        for key in ("id", "buyer_id", "kind", "part", "state", "attempts", "updated_at", "reason")
    }
