"""群消息自然语言意图解析的抽象（不依赖具体 LLM，也不依赖 QQ/闲鱼实现）。

用途：管理员在群里 @机器人 说人话（如「帮我把 12345 暂停一下」），
由 `IntentParser` 解析成 `ProposedAction`，再由指令派发层**回显并要求确认**后执行。

安全设计：
- 解析结果只是「提议」，**绝不直接执行**；
- 只有 `QQ_ADMIN_USER_IDS` 白名单成员触发解析；
- 执行前必须在群里二次确认（yes/no），有 TTL，过期作废；
- `buyer_id` 必须能在原话里原样出现，禁止模型编造。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

#: buyer_id 允许的传统 ASCII 字符集与长度。
BUYER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")

#: QQ 指令目标（买家昵称或 buyer_id）允许的非空白字符集与长度（禁止斜杠与控制字符）。
BUYER_TARGET_PATTERN = re.compile(r"^[^\s/\\\x00-\x1f\x7f]{1,64}$")

#: 引号包裹的买家昵称允许的字符集与长度（允许空格，禁止斜杠与控制字符）。
QUOTED_BUYER_TARGET_PATTERN = re.compile(r"^[^/\\\x00-\x1f\x7f]{1,64}$")

#: reply/note 内容上限（QQ 群消息与闲鱼消息都不适合过长）。
MAX_CONTENT_CHARS = 500


class IntentKind(StrEnum):
    """模型允许输出的动作类型；`none` 表示无法映射成操作。"""

    PAUSE = "pause"
    RESUME = "resume"
    STATUS = "status"
    REPLY = "reply"
    NOTE = "note"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class ProposedAction:
    """一条待确认的动作提议。"""

    kind: IntentKind
    buyer_id: str | None = None
    content: str | None = None
    reason: str = ""


class IntentParser(Protocol):
    """把一句群消息解析成动作提议；实现方不得直接执行任何操作。"""

    async def parse(self, text: str) -> ProposedAction: ...
