"""每日总结 + 话术学习。

流程（每天 `DAILY_SUMMARY_AT` 触发一次，也可手动 `POST /api/learning/summarize`）：
1. 读当日流水（买家消息 / 自动回复 / 真人回复 / 捞人 / 定制）；
2. 结合客户档案，让 LLM 产出：`summary`（当天情况总结）+ `playbook`（套路化回复候选）；
3. 总结写 `summaries/YYYY-MM-DD.md`；话术经护栏过滤后**直接入库**（用户选择自动生效）；
4. 全部落审计：`learning.summary` / `learning.failed`。

安全边界：
- 总结不编造销售额/订单数据（流水里没有的就不写）；
- 话术入库前必须过 `check_reply`（价格/交期/绝对化/隐私/线下交易一律丢弃）；
- 提示词只用脱敏后的摘要，不把手机号/地址带进模型。
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date

from agent.llm import ChatTurn, LLMClient, LLMError
from core.audit import AuditEntry, AuditSink
from learning.models import DailySummary
from learning.playbook import Playbook
from learning.store import LearningStore

#: 单日流水最多送进模型的条数 / 字符数，避免提示词爆炸。
MAX_JOURNAL_LINES = 200
MAX_PROMPT_CHARS = 8000

SUMMARY_SYSTEM_PROMPT = """你是网店运营分析助手。根据给定的当日客服互动流水与客户档案，做两件事：
1. 写一段中文总结：当天买家主要问了什么、自动回复处理得如何、哪些地方触发了人工接管/纠错、
   有什么需要运营注意或补充规则的地方。只描述流水里出现的事实，**禁止编造销售额、订单数、物流等流水里没有的数据**。
2. 提炼「套路化回复」：从真人回复和成功的自动回复里归纳出可复用的高频问答，
   每条给一个适用场景和一个参考回复。
要求：
- 参考回复 30~120 字，语气与真人一致；**不得包含价格承诺、交期承诺、退款责任、
  绝对化用语、隐私索取、站外交易引导**；
- 不复制买家隐私原文（手机号/地址/身份证等）；
- 场景不超过 20 字；
- 最多 8 条；没有可提炼的就给空数组。
只输出严格 JSON，不要 markdown 代码块，不要多余文字：
{"summary": "...", "playbook": [{"trigger": "...", "reply": "..."}]}
"""

_JSON_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def _clip(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: max(limit - 1, 0)] + "…"


def _entry_str(entry: dict[str, object], key: str) -> str:
    value = entry.get(key)
    return value if isinstance(value, str) else ""


def build_digest(
    day: str,
    journal: list[dict[str, object]],
    profiles_lines: list[str],
    limits: dict[str, int] | None = None,
) -> str:
    """把流水与档案压成提示词；超长截断，保持可读行格式。"""
    counts = Counter(
        f"{_entry_str(entry, 'role')}:{_entry_str(entry, 'kind')}" for entry in journal
    )
    lines = [f"日期：{day}", f"统计：{dict(sorted(counts.items()))}"]
    if profiles_lines:
        lines.append("客户档案：")
        lines.extend(f"- {line}" for line in profiles_lines[:30])
    lines.append("互动流水：")
    for entry in journal[:MAX_JOURNAL_LINES]:
        stamp = _entry_str(entry, "ts")[11:19]
        buyer = _entry_str(entry, "buyer_id")
        role = _entry_str(entry, "role")
        kind = _entry_str(entry, "kind")
        text = _entry_str(entry, "text")
        lines.append(f"[{stamp}] {buyer} {role}/{kind}: {text}")
    digest = "\n".join(lines)
    limit = (limits or {}).get("prompt_chars", MAX_PROMPT_CHARS)
    return digest[:limit]


def parse_learning_response(raw: str) -> tuple[str, list[tuple[str, str]]]:
    """解析 LLM 的严格 JSON；坏输出不抛异常，降级为「只有总结、没有话术」。"""
    text = raw.strip()
    text = _JSON_FENCE.sub("", text).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return _clip(raw, 600), []
    if not isinstance(parsed, dict):
        return _clip(raw, 600), []
    summary = parsed.get("summary")
    summary_text = summary.strip() if isinstance(summary, str) else ""
    candidates: list[tuple[str, str]] = []
    playbook = parsed.get("playbook")
    if isinstance(playbook, list):
        for item in playbook:
            if not isinstance(item, dict):
                continue
            trigger = item.get("trigger")
            reply = item.get("reply")
            if isinstance(trigger, str) and isinstance(reply, str) and reply.strip():
                candidates.append((trigger.strip(), reply.strip()))
    return summary_text or _clip(raw, 600), candidates


class DailySummarizer:
    def __init__(
        self,
        *,
        llm: LLMClient,
        store: LearningStore,
        playbook: Playbook,
        audit: AuditSink,
        max_reply_chars: int = 200,
    ) -> None:
        self._llm = llm
        self._store = store
        self._playbook = playbook
        self._audit = audit
        self._max_reply_chars = max_reply_chars

    async def run(self, day: str | None = None) -> DailySummary:
        day = day or date.today().isoformat()
        journal = self._store.read_journal(day)
        profiles = self._store.load_profiles()
        touched = {str(entry.get("buyer_id") or "") for entry in journal}
        touched.discard("")
        profile_lines = [
            f"{buyer_id}（{profiles[buyer_id].nick or '昵称未知'}）："
            + "；".join(profiles[buyer_id].key_points[-3:])
            for buyer_id in sorted(touched)
            if buyer_id in profiles
        ]
        counts = Counter(
            str(entry.get("kind") or "unknown") for entry in journal
        )

        if not journal:
            summary = DailySummary(
                date=day,
                summary="今日没有客服互动记录（或服务未运行）。",
                counts={},
                profile_count=0,
                playbook_added=0,
            )
            self._store.save_summary(summary)
            self._audit_summary(day, summary, used_llm=False)
            return summary

        digest = build_digest(day, journal, profile_lines)
        try:
            raw = await self._llm.complete(
                system=SUMMARY_SYSTEM_PROMPT,
                turns=[ChatTurn(role="user", content=digest)],
            )
        except LLMError as exc:
            self._audit.write(
                AuditEntry(
                    event="learning.failed",
                    actor="learning",
                    target=day,
                    summary=f"{type(exc).__name__}: {exc}"[:120],
                    result="error",
                )
            )
            raise

        summary_text, candidates = parse_learning_response(raw)
        added = self._playbook.add(candidates, source=f"summary:{day}")
        summary = DailySummary(
            date=day,
            summary=summary_text,
            counts=dict(sorted(counts.items())),
            profile_count=len(touched),
            playbook_added=added,
        )
        self._store.save_summary(summary)
        self._audit_summary(day, summary, used_llm=True)
        return summary

    def _audit_summary(self, day: str, summary: DailySummary, *, used_llm: bool) -> None:
        self._audit.write(
            AuditEntry(
                event="learning.summary",
                actor="learning",
                target=day,
                summary=_clip(summary.summary, 120),
                result="ok" if used_llm else "skipped",
                extra={
                    "profiles": str(summary.profile_count),
                    "playbook_added": str(summary.playbook_added),
                    "used_llm": "1" if used_llm else "0",
                },
            )
        )
