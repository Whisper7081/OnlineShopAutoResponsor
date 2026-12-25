"""AdapterManager 真实出站与入站生命周期装配（P0-1）。

属于运行期装配层（与 `pipeline.py` 同级），严禁依赖 `agent/`。
所有出站发送函数均先做白名单校验；异常/日志信息不回显目标 ID 原文。
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any

from core.channel_adapters import SendFn
from qq.client import QQBotClient
from wechat.ports import WechatClient
from wechat.targets import WechatTarget, WechatTargetKind
from wecom.client import WecomClient

__all__ = [
    "BackgroundTaskSlot",
    "OutboundNotAllowedError",
    "StartFactory",
    "make_qq_send",
    "make_wechat_send",
    "make_wecom_send",
]

StartFactory = Callable[[], tuple[Coroutine[Any, Any, None], Callable[[], None] | None]]


class OutboundNotAllowedError(ValueError):
    """出站目标不在配置白名单内。"""


def make_qq_send(client: QQBotClient, group_openid: str) -> SendFn:
    """构造 QQ 主动群发函数；仅允许配置的目标群。"""

    allowed_group = group_openid.strip()

    async def _send(target_id: str, text: str, target_type: str) -> None:
        if target_type != "group" or not allowed_group or target_id.strip() != allowed_group:
            raise OutboundNotAllowedError("QQ 目标不在白名单")
        outcome = await client.send_group_message(text, group_openid=allowed_group)
        if not outcome.ok:
            raise RuntimeError(f"QQ 发送失败: {outcome.error or 'unknown'}")

    return _send


def make_wecom_send(
    client: WecomClient | None,
    target_chat_id: str,
    admin_ids: frozenset[str],
) -> SendFn:
    """构造企业微信主动发送函数；仅允许目标群或管理员单聊。"""

    allowed_chat = target_chat_id.strip()

    async def _send(target_id: str, text: str, target_type: str) -> None:
        if client is None:
            raise RuntimeError("企业微信未启用智能机器人 WS 长连接，无法按 UMO 主动发送")
        tid = target_id.strip()
        if target_type == "group" and allowed_chat and tid == allowed_chat:
            chat_type = 2
        elif target_type == "user" and tid in admin_ids:
            chat_type = 1
        else:
            raise OutboundNotAllowedError("企业微信目标不在白名单")
        outcome = await client.send_markdown(tid, text, chat_type=chat_type)
        if not outcome.ok:
            raise RuntimeError(f"企业微信发送失败: {outcome.error or 'unknown'}")

    return _send


def make_wechat_send(client: WechatClient, targets: tuple[WechatTarget, ...]) -> SendFn:
    """构造个人微信主动发送函数；严格受 `WECHAT_NOTIFY_TARGETS` 白名单约束。

    局限：仅按配置原文匹配（ID 或群名），不做联系人/群别名解析。
    """

    async def _send(target_id: str, text: str, target_type: str) -> None:
        if target_type in ("group", "room"):
            kind = WechatTargetKind.ROOM
        elif target_type in ("user", "contact"):
            kind = WechatTargetKind.CONTACT
        else:
            raise OutboundNotAllowedError("个人微信目标类型不支持")
        tid = target_id.strip()
        matched = next((t for t in targets if t.kind is kind and t.target == tid), None)
        if matched is None:
            raise OutboundNotAllowedError("个人微信目标不在白名单")
        result = await client.send(matched, text)
        if not result.ok:
            raise RuntimeError(f"个人微信发送失败: {result.error or 'unknown'}")

    return _send


class BackgroundTaskSlot:
    """可反复启停的后台 asyncio 任务槽。

    每次 `start()` 都调用 `factory()` 构造新的协程与可选停止钩子，
    确保 worker 在停止并重启后获得全新实例。
    """

    def __init__(self, factory: StartFactory, *, name: str) -> None:
        self._factory = factory
        self._name = name
        self._task: asyncio.Task[None] | None = None
        self._on_stop: Callable[[], None] | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def task(self) -> asyncio.Task[None] | None:
        return self._task

    async def start(self) -> None:
        if self.running:
            return
        coro, on_stop = self._factory()
        self._on_stop = on_stop
        self._task = asyncio.create_task(coro, name=self._name)

    async def stop(self) -> None:
        task = self._task
        on_stop = self._on_stop
        self._task = None
        self._on_stop = None
        if task is None:
            return
        if on_stop is not None:
            on_stop()
        if not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
