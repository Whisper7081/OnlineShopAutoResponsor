"""学习数据的本地文件存储（不依赖数据库、不进仓库）。

目录结构（默认 `service/data/learning/`，已被 `.gitignore` 忽略）：
- `profiles.json`        客户档案（只存业务要点）
- `playbook.json`        话术库
- `journal/YYYY-MM-DD.jsonl`  当日互动流水（供每日总结使用）
- `summaries/YYYY-MM-DD.md`   每日总结

写入用「临时文件 + os.replace」保证原子性；单进程使用，不引入文件锁。
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import urllib.parse
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import cast

from core.atomic import replace_with_retry
from learning.models import (
    BuyerChatEntry,
    BuyerOrderRecord,
    BuyerProfile,
    DailySummary,
    PlaybookEntry,
    local_time_key,
)


class LearningStore:
    def __init__(self, root: Path) -> None:
        self._root = Path(root)
        self._journal_dir = self._root / "journal"
        self._summary_dir = self._root / "summaries"
        self._chats_dir = self._root / "chats"
        for directory in (self._root, self._journal_dir, self._summary_dir, self._chats_dir):
            directory.mkdir(parents=True, exist_ok=True)

    @property
    def root(self) -> Path:
        return self._root

    @property
    def profiles_path(self) -> Path:
        return self._root / "profiles.json"

    @property
    def playbook_path(self) -> Path:
        return self._root / "playbook.json"

    # ------------------------------------------------------------------ 档案
    def load_profiles(self) -> dict[str, BuyerProfile]:
        raw = self._read_json(self.profiles_path)
        profiles: dict[str, BuyerProfile] = {}
        if isinstance(raw, dict):
            for value in raw.values():
                profile = BuyerProfile.from_dict(value)
                if profile is not None:
                    profiles[profile.buyer_id] = profile
        return profiles

    def save_profiles(self, profiles: Mapping[str, BuyerProfile]) -> None:
        payload = {buyer_id: profile.to_dict() for buyer_id, profile in profiles.items()}
        self._write_json(self.profiles_path, payload)

    def delete_profile(self, buyer_id: str) -> bool:
        profiles = self.load_profiles()
        if buyer_id not in profiles:
            return False
        del profiles[buyer_id]
        self.save_profiles(profiles)
        with contextlib.suppress(OSError):
            self.chat_path(buyer_id).unlink(missing_ok=True)
        return True

    def mark_received(
        self, buyer_id: str, *, received_at: str | None = None
    ) -> BuyerProfile | None:
        """人工标记「确认收货」时间；返回更新后的档案（不存在则 None）。"""
        profiles = self.load_profiles()
        profile = profiles.get(buyer_id)
        if profile is None:
            return None
        stamp = received_at or datetime.now().isoformat(timespec="seconds")
        orders = list(profile.orders)
        if not any(order.kind == "received" for order in orders):
            orders.append(
                BuyerOrderRecord(
                    order_id=f"received-{stamp}",
                    ts=stamp,
                    kind="received",
                    item_id=profile.item_ids[-1] if profile.item_ids else None,
                    summary="人工标记已确认收货",
                    status="received",
                )
            )
        updated = BuyerProfile(
            buyer_id=profile.buyer_id,
            nick=profile.nick,
            first_seen=profile.first_seen,
            last_seen=profile.last_seen,
            message_count=profile.message_count,
            customizations=profile.customizations,
            human_replies=profile.human_replies,
            key_points=profile.key_points,
            received_at=stamp,
            item_ids=profile.item_ids,
            orders=tuple(orders[-50:]),
            images=profile.images,
        )
        profiles[buyer_id] = updated
        self.save_profiles(profiles)
        return updated

    # ------------------------------------------------------------------ 完整聊天记录
    def chat_path(self, buyer_id: str) -> Path:
        safe_name = urllib.parse.quote(buyer_id, safe="._-")
        return self._chats_dir / f"{safe_name}.jsonl"

    def append_chat(self, buyer_id: str, entry: BuyerChatEntry) -> None:
        path = self.chat_path(buyer_id)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry.to_dict(), ensure_ascii=False) + "\n")

    def read_chat(self, buyer_id: str, limit: int = 200) -> list[BuyerChatEntry]:
        path = self.chat_path(buyer_id)
        if not path.is_file():
            return []
        entries: list[BuyerChatEntry] = []
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    parsed = json.loads(line)
                except json.JSONDecodeError:
                    continue
                entry = BuyerChatEntry.from_dict(parsed)
                if entry is not None:
                    entries.append(entry)
        if limit > 0:
            # 历史回填晚于实时消息落盘，先按消息时间排序再取最近 N 条。
            entries.sort(key=lambda entry: local_time_key(entry.ts))
        if limit > 0 and len(entries) > limit:
            return entries[-limit:]
        return entries

    # ------------------------------------------------------------------ 话术库
    def load_playbook(self) -> list[PlaybookEntry]:
        raw = self._read_json(self.playbook_path)
        entries: list[PlaybookEntry] = []
        if isinstance(raw, list):
            for value in raw:
                entry = PlaybookEntry.from_dict(value)
                if entry is not None:
                    entries.append(entry)
        return entries

    def save_playbook(self, entries: Sequence[PlaybookEntry]) -> None:
        self._write_json(self.playbook_path, [entry.to_dict() for entry in entries])

    # ------------------------------------------------------------------ 流水
    @staticmethod
    def _validated_day(day: str) -> str:
        """日期只允许 YYYY-MM-DD；拒绝路径分隔符、`..` 与绝对路径。"""
        import re
        from datetime import date

        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            raise ValueError("day 必须为 YYYY-MM-DD 格式")
        try:
            date.fromisoformat(day)
        except ValueError as exc:
            raise ValueError("day 不是合法日期") from exc
        return day

    def _safe_path(self, directory: Path, day: str, suffix: str) -> Path:
        safe_day = self._validated_day(day)
        root = directory.resolve()
        target = (root / f"{safe_day}{suffix}").resolve()
        if target.parent != root:
            raise ValueError("日期路径越出学习数据目录")
        return target

    def journal_path(self, day: str) -> Path:
        return self._safe_path(self._journal_dir, day, ".jsonl")

    def append_journal(self, day: str, entry: Mapping[str, object]) -> None:
        path = self.journal_path(day)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(dict(entry), ensure_ascii=False) + "\n")

    def read_journal(self, day: str) -> list[dict[str, object]]:
        path = self.journal_path(day)
        if not path.is_file():
            return []
        entries: list[dict[str, object]] = []
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    parsed = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    entries.append(parsed)
        return entries

    # ------------------------------------------------------------------ 总结
    def summary_path(self, day: str) -> Path:
        return self._safe_path(self._summary_dir, day, ".md")

    def save_summary(self, summary: DailySummary) -> Path:
        path = self.summary_path(summary.date)
        self._write_text(path, summary.to_markdown())
        return path

    def read_summary(self, day: str) -> str | None:
        path = self.summary_path(day)
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8")

    def list_summaries(self, limit: int = 30) -> list[tuple[str, str]]:
        files = sorted(self._summary_dir.glob("*.md"), reverse=True)[: max(limit, 1)]
        return [(path.stem, path.read_text(encoding="utf-8")) for path in files]

    # ------------------------------------------------------------------ 工具
    def _read_json(self, path: Path) -> object | None:
        if not path.is_file():
            return None
        try:
            return cast("object", json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            return None

    def _write_json(self, path: Path, payload: object) -> None:
        self._write_text(path, json.dumps(payload, ensure_ascii=False, indent=2))

    def _write_text(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, tmp_name = tempfile.mkstemp(
            dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
        )
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as tmp:
                tmp.write(text)
            replace_with_retry(tmp_name, path)
        except Exception:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
            raise
