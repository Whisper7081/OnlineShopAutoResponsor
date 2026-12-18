"""群内 LLM 问答的抽象（QQ 群答疑用，不依赖具体 LLM 实现）。

与 `core/notify` / `core/intent` 一样放在 core：`service/qq/` 只依赖这里的协议，
不直接 import `service/agent/`（AGENTS.md §6 依赖方向）。
"""

from __future__ import annotations

from typing import Protocol


class ChatResponder(Protocol):
    """回答群里的一个问题；实现方负责提示词、护栏与长度控制。"""

    async def answer(self, question: str) -> str: ...
