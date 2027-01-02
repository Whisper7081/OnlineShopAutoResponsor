"""JSONL 的增量 SQLite 查询索引；只重放新增字节，损坏行保留原文件。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


class AuditIndex:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.index_path = path.with_suffix(path.suffix + ".index.sqlite3")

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
    ) -> tuple[int, list[dict[str, Any]], int]:
        if not self.path.exists():
            return 0, [], 0
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.index_path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS entries "
                "(id INTEGER PRIMARY KEY, event TEXT, actor TEXT, target TEXT, "
                "ts TEXT, payload TEXT)"
            )
            columns = {row[1] for row in db.execute("PRAGMA table_info(entries)")}
            if "alert_kind" not in columns:
                db.execute("ALTER TABLE entries ADD COLUMN alert_kind TEXT")
                # 旧索引可重建；源审计始终保留。
                db.execute("DELETE FROM entries")
                db.execute("DROP TABLE IF EXISTS cursor")
            db.execute("CREATE INDEX IF NOT EXISTS audit_alert ON entries(alert_kind)")
            for field in ("event", "actor", "target", "ts"):
                db.execute(f"CREATE INDEX IF NOT EXISTS audit_{field} ON entries({field})")
            db.execute(
                "CREATE TABLE IF NOT EXISTS cursor "
                "(id INTEGER PRIMARY KEY, offset INTEGER, identity TEXT, bad INTEGER)"
            )
            stat = self.path.stat()
            identity = f"{stat.st_dev}:{stat.st_ino}"
            row = db.execute("SELECT offset,identity,bad FROM cursor WHERE id=1").fetchone()
            offset, bad = (int(row[0]), int(row[2])) if row else (0, 0)
            if row and (row[1] != identity or stat.st_size < offset):
                db.execute("DELETE FROM entries")
                offset, bad = 0, 0
            with self.path.open("rb") as file:
                incomplete = False
                file.seek(offset)
                while line := file.readline():
                    # 正在写入的半行留待下次重读，既不吞记录，也不让合法行失败。
                    if not line.endswith(b"\n"):
                        incomplete = True
                        break
                    offset = file.tell()
                    if not line.strip():
                        continue
                    try:
                        raw = json.loads(line)
                        if not isinstance(raw, dict):
                            raise ValueError("invalid_entry")
                        extra = raw.get("extra")
                        if extra is not None and not isinstance(extra, dict):
                            raise ValueError("invalid_extra")
                    except (ValueError, UnicodeError):
                        bad += 1
                        continue
                    # 只索引脱敏内容，兼容旧日志。延迟导入以避免循环依赖。
                    from alerts import classify
                    from core.audit import _entry_from_dict

                    entry = _entry_from_dict(raw)
                    safe = entry.to_dict()
                    category = classify(entry)
                    db.execute(
                        "INSERT INTO entries(event,actor,target,ts,payload,alert_kind) "
                        "VALUES (?,?,?,?,?,?)",
                        (
                            safe["event"],
                            safe["actor"],
                            safe["target"],
                            safe["ts"],
                            json.dumps(safe, ensure_ascii=False),
                            category.value if category else None,
                        ),
                    )
            db.execute("INSERT OR REPLACE INTO cursor VALUES (1,?,?,?)", (offset, identity, bad))
            clauses: list[str] = []
            args: list[Any] = []
            if alerts_only:
                clauses.append("alert_kind IS NOT NULL")
                if alert_kind:
                    clauses.append("alert_kind=?")
                    args.append(alert_kind)
                if not include_system:
                    clauses.append("alert_kind!='system'")
            if event:
                clauses.append("event=?")
                args.append(event)
            if events is not None:
                clauses.append("event IN (" + ",".join("?" for _ in events) + ")")
                args.extend(events)
            if buyer_id:
                clauses.append("(target=? OR actor=?)")
                args.extend((buyer_id, buyer_id))
            if since:
                clauses.append("ts>=?")
                args.append(since)
            where = " WHERE " + " AND ".join(clauses) if clauses else ""
            count = int(db.execute("SELECT count(*) FROM entries" + where, args).fetchone()[0])
            sql = (
                "SELECT payload FROM entries"
                + where
                + (" ORDER BY id DESC" if descending else " ORDER BY id")
            )
            if limit is not None:
                sql += " LIMIT ?"
                args.append(max(1, limit))
            rows = [json.loads(item[0]) for item in db.execute(sql, args)]
            return count, rows, bad + int(incomplete)
