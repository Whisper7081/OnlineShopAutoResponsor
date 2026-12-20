"""个人微信通道的传输无关契约。

网页版桥接已删除；当前唯一实现是 `wechat_pc`（本机微信 4.x 客户端）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from wechat.targets import WechatTarget


@dataclass(frozen=True, slots=True)
class WechatSendResult:
    ok: bool
    attempts: int
    request_id: str
    error: str | None = None
    deduplicated: bool = False


@dataclass(frozen=True, slots=True)
class WechatStatus:
    ok: bool
    logged_in: bool
    ready: bool
    error: str | None = None


class WechatClient(Protocol):
    async def send(
        self,
        target: WechatTarget,
        text: str,
        *,
        request_id: str | None = None,
        urgent: bool = False,
    ) -> WechatSendResult: ...

    async def status(self) -> WechatStatus: ...

    async def aclose(self) -> None: ...
