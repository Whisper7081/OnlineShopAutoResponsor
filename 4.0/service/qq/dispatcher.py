"""QQ 兼容导出；通用通道指令派发实现位于 core.dispatcher。"""

from core.dispatcher import (
    BuyerResolutionError,
    CommandDispatcher,
    CommandOutcome,
    HumanReplyError,
    HumanReplySender,
    format_proposal,
    format_resume,
    format_status,
)

__all__ = [
    "BuyerResolutionError",
    "CommandDispatcher",
    "CommandOutcome",
    "HumanReplyError",
    "HumanReplySender",
    "format_proposal",
    "format_resume",
    "format_status",
]
