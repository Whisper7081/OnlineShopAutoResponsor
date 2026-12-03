"""互动流水 + 客户档案的写入端（pipeline / QQ 指令共用）。

只记录**业务要点**：文本先脱敏（手机号/邮箱/长数字）再截断；
档案只保留最近 N 条要点，避免无限增长；档案总数也有上限。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from agent.context import redact
from core.learning import JournalSink
from learning.models import BuyerProfile
from learning.store import LearningStore

#: 单条流水/要点的字符上限（写入前截断）。
JOURNAL_TEXT_CHARS = 80
#: 每个客户档案保留的要点条数。
MAX_KEY_POINTS = 6
#: 客户档案总数上限；超过时淘汰最久未活跃的。
MAX_PROFILES = 1024


def _clip(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: max(limit - 1, 0)] + "…"


class LearningRecorder(JournalSink):
    """把一次互动同时写进当日流水和客户档案。"""

    def __init__(
        self,
        store: LearningStore,
        *,
        max_key_points: int = MAX_KEY_POINTS,
        max_profiles: int = MAX_PROFILES,
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._store = store
        self._max_key_points = max(max_key_points, 1)
        self._max_profiles = max(max_profiles, 1)
        self._clock = clock

    def record(self, *, buyer_id: str, role: str, text: str, kind: str) -> None:
        if not buyer_id:
            return
        now = self._clock()
        stamp = now.isoformat(timespec="seconds")
        clean = redact(_clip(text, JOURNAL_TEXT_CHARS))
        self._store.append_journal(
            now.date().isoformat(),
            {"ts": stamp, "buyer_id": buyer_id, "role": role, "kind": kind, "text": clean},
        )
        self._update_profile(buyer_id=buyer_id, role=role, kind=kind, text=clean, stamp=stamp)

    # ------------------------------------------------------------------ 内部
    def _update_profile(
        self, *, buyer_id: str, role: str, kind: str, text: str, stamp: str
    ) -> None:
        profiles = self._store.load_profiles()
        profile = profiles.get(buyer_id) or BuyerProfile(buyer_id=buyer_id, first_seen=stamp)
        points = list(profile.key_points)
        if role in ("buyer", "human") and text and text not in points:
            points.append(text)
        updated = BuyerProfile(
            buyer_id=profile.buyer_id,
            nick=profile.nick,
            first_seen=profile.first_seen or stamp,
            last_seen=stamp,
            message_count=profile.message_count + (1 if role == "buyer" else 0),
            customizations=profile.customizations + (1 if kind == "customization" else 0),
            human_replies=profile.human_replies + (1 if role == "human" else 0),
            key_points=tuple(points[-self._max_key_points :]),
            received_at=profile.received_at,
        )
        profiles[buyer_id] = updated
        if len(profiles) > self._max_profiles:
            # 淘汰最久未活跃的档案
            keep = sorted(profiles.values(), key=lambda item: item.last_seen, reverse=True)[
                : self._max_profiles
            ]
            profiles = {item.buyer_id: item for item in keep}
        self._store.save_profiles(profiles)
