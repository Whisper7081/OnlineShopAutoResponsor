"""话术库：沉淀每日总结里提炼出的套路化回复，并在生成时注入提示词。

安全边界：
- 入库前过滤：只保留短回复（≤ `max_reply_chars`），且**必须**通过 `agent.guard.check_reply`
  （价格/交期/绝对化/隐私/线下交易一律丢弃）；
- 去重：按「归一化回复文本」去重，避免同义重复占满额度；
- 注入前再截断字符数，且明确告诉模型「以商品详情为准」。
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from datetime import datetime

from agent.guard import check_reply
from learning.models import PlaybookEntry
from learning.store import LearningStore

#: 话术库总条数上限。
DEFAULT_MAX_ENTRIES = 60
#: 单次注入提示词的额外字数上限。
DEFAULT_INJECT_CHARS = 700
#: 单次注入最多条数。
DEFAULT_INJECT_ENTRIES = 5
#: 单条回复/场景的入库长度上限。
MAX_REPLY_CHARS = 200
MAX_TRIGGER_CHARS = 30


def _normalize(text: str) -> str:
    return " ".join(text.split()).strip()


def _entry_id(reply: str) -> str:
    return hashlib.sha256(_normalize(reply).encode("utf-8")).hexdigest()[:12]


def _keywords(text: str) -> set[str]:
    """极简关键词：中文按 2-gram、英文/数字按词，用于场景匹配。"""
    cleaned = _normalize(text).lower()
    if not cleaned:
        return set()
    tokens: set[str] = set()
    for word in cleaned.replace("，", " ").replace("。", " ").split():
        if len(word) >= 2:
            tokens.add(word)
    cjk = "".join(ch for ch in cleaned if "\u4e00" <= ch <= "\u9fff")
    for index in range(len(cjk) - 1):
        tokens.add(cjk[index : index + 2])
    return tokens


class Playbook:
    """话术库门面；`add()` 负责过滤入库，`prompt_section()` 负责注入。"""

    def __init__(
        self,
        store: LearningStore,
        *,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        inject_chars: int = DEFAULT_INJECT_CHARS,
        inject_entries: int = DEFAULT_INJECT_ENTRIES,
        max_reply_chars: int = MAX_REPLY_CHARS,
    ) -> None:
        self._store = store
        self._max_entries = max(max_entries, 1)
        self._inject_chars = max(inject_chars, 0)
        self._inject_entries = max(inject_entries, 1)
        self._max_reply_chars = max(max_reply_chars, 20)

    # ------------------------------------------------------------------ 读写
    def entries(self) -> list[PlaybookEntry]:
        return self._store.load_playbook()

    def add(
        self,
        candidates: Iterable[tuple[str, str]],
        *,
        source: str = "daily_summary",
        now: datetime | None = None,
    ) -> int:
        """入库候选话术，返回实际新增条数（重复/不合格的丢弃）。"""
        existing = self._store.load_playbook()
        seen = {_normalize(entry.reply) for entry in existing}
        created_at = (now or datetime.now()).isoformat(timespec="seconds")
        added = 0
        for trigger, reply in candidates:
            clean_reply = _normalize(reply)
            clean_trigger = _normalize(trigger)[:MAX_TRIGGER_CHARS]
            if not clean_reply or clean_reply in seen:
                continue
            guard = check_reply(clean_reply, max_chars=self._max_reply_chars)
            if not guard.ok:
                continue
            existing.append(
                PlaybookEntry(
                    entry_id=_entry_id(clean_reply),
                    trigger=clean_trigger or "通用",
                    reply=clean_reply,
                    source=source,
                    created_at=created_at,
                )
            )
            seen.add(clean_reply)
            added += 1
        if added:
            self._store.save_playbook(existing[-self._max_entries :])
        return added

    # ------------------------------------------------------------------ 注入
    def select(
        self, text: str, *, item_title: str = "", limit: int | None = None
    ) -> list[PlaybookEntry]:
        """按关键词重合度挑最相关的几条；没有命中就取最近的条目。"""
        entries = self._store.load_playbook()
        if not entries:
            return []
        wanted = _keywords(text) | _keywords(item_title)
        scored: list[tuple[int, PlaybookEntry]] = []
        for entry in entries:
            score = len(wanted & _keywords(f"{entry.trigger} {entry.reply}"))
            scored.append((score, entry))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        ranked = [entry for score, entry in scored if score > 0] or [
            entry for _, entry in scored
        ]
        return ranked[: (limit or self._inject_entries)]

    def prompt_section(
        self, text: str, *, item_title: str = "", limit: int | None = None
    ) -> str:
        """生成可直接拼到 system prompt 末尾的话术库片段；没有条目返回空串。"""
        if self._inject_chars <= 0:
            return ""
        selected = self.select(text, item_title=item_title, limit=limit)
        if not selected:
            return ""
        lines = [
            "[历史话术库]（运营沉淀的高频回复，可参考语气与常见问题处理方式；"
            "与商品详情或下方规则冲突时，一律以商品详情与规则为准，不得照抄承诺价格/交期）"
        ]
        for entry in selected:
            lines.append(f"- 场景：{entry.trigger}")
            lines.append(f"  参考回复：{entry.reply}")
        section = "\n".join(lines)
        if len(section) > self._inject_chars:
            section = section[: max(self._inject_chars - 1, 0)] + "…"
        return section
