"""学习/记忆相关的跨层协议。

`service/learning/` 负责落盘与提炼，`qq/` 与 `pipeline` 只依赖本文件的协议，
避免适配层反向依赖实现（与 `core/notify.py`、`core/chat.py` 的做法一致）。
"""

from __future__ import annotations

from typing import Protocol


class JournalSink(Protocol):
    """记录一条发生过的互动（买家消息 / 自动回复 / 真人回复 / 定制 / 捞人）。

    `role`: `buyer` / `agent` / `human`
    `kind`: `message` / `reply` / `escalation` / `customization` / `human_reply` /
            `human_note` / `copysend` / `state`
    实现方负责脱敏与截断，调用方不要传密钥/隐私原文以外的内容。
    """

    def record(
        self,
        *,
        buyer_id: str,
        role: str,
        text: str,
        kind: str,
        buyer_nick: str = "",
        item_id: str | None = None,
        image_urls: tuple[str, ...] = (),
        msg_id: str | None = None,
    ) -> None: ...
