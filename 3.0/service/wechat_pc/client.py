"""把本机 PC 驱动适配成 `wechat.bridge.WechatBridge` 协议。

后端其余部分（通知器、运行时、审计）不需要知道消息是走 HTTP 桥接还是
本机客户端，只依赖这个协议。
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Iterable

from wechat.ports import WechatSendResult, WechatStatus
from wechat.targets import WechatTarget
from wechat_pc.driver import PcDriver, PcImageSave
from wechat_pc.guard import SendGuard
from wechat_pc.pacing import HumanPacer


class PcWechatClient:
    def __init__(
        self,
        *,
        driver: PcDriver,
        targets: Iterable[WechatTarget],
        guard: SendGuard | None = None,
        pacer: HumanPacer | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._driver = driver
        self._allowed = frozenset(targets)
        self._guard = guard
        self._pacer = pacer
        self._sleep = sleep

    async def send(
        self,
        target: WechatTarget,
        text: str,
        *,
        request_id: str | None = None,
        urgent: bool = False,
    ) -> WechatSendResult:
        rid = request_id or uuid.uuid4().hex
        if target not in self._allowed:
            return WechatSendResult(
                ok=False, attempts=0, request_id=rid, error="target_not_allowed"
            )
        if self._guard is not None:
            blocked = self._guard.check(target, text, urgent=urgent)
            if blocked is not None:
                return WechatSendResult(
                    ok=False, attempts=0, request_id=rid, error=blocked
                )
        if self._pacer is not None and not urgent:
            if not self._pacer.in_active_hours():
                return WechatSendResult(
                    ok=False, attempts=0, request_id=rid, error="outside_active_hours"
                )
            if self._pacer.should_skip():
                return WechatSendResult(
                    ok=False, attempts=0, request_id=rid, error="pacer_skip"
                )
            delay = self._pacer.delay_for(text)
            if delay > 0:
                await self._sleep(delay)
        outcome = await self._driver.send_text(who=target.target, text=text)
        if self._guard is not None:
            if outcome.ok:
                self._guard.record_success(target, text)
            else:
                self._guard.record_failure()
        return WechatSendResult(ok=outcome.ok, attempts=1, request_id=rid, error=outcome.error)

    async def status(self) -> WechatStatus:
        probe = await self._driver.probe()
        return WechatStatus(
            ok=probe.ok,
            logged_in=probe.logged_in,
            ready=probe.ready,
            error=probe.error,
        )

    async def send_image(
        self,
        target: WechatTarget,
        path: str,
        *,
        request_id: str | None = None,
    ) -> WechatSendResult:
        rid = request_id or uuid.uuid4().hex
        if target not in self._allowed:
            return WechatSendResult(
                ok=False, attempts=0, request_id=rid, error="target_not_allowed"
            )
        if self._guard is not None:
            blocked = self._guard.check(target, f"image:{path}")
            if blocked is not None:
                return WechatSendResult(
                    ok=False, attempts=0, request_id=rid, error=blocked
                )
        if self._pacer is not None:
            if not self._pacer.in_active_hours():
                return WechatSendResult(
                    ok=False, attempts=0, request_id=rid, error="outside_active_hours"
                )
            delay = self._pacer.delay_for(path.rsplit("\\", 1)[-1])
            if delay > 0:
                await self._sleep(delay)
        outcome = await self._driver.send_image(who=target.target, path=path)
        if self._guard is not None:
            if outcome.ok:
                self._guard.record_success(target, f"image:{path}")
            else:
                self._guard.record_failure()
        return WechatSendResult(ok=outcome.ok, attempts=1, request_id=rid, error=outcome.error)

    async def save_image(
        self, target: WechatTarget, local_id: int, save_dir: str
    ) -> PcImageSave:
        if target not in self._allowed:
            return PcImageSave(ok=False, error="target_not_allowed")
        return await self._driver.save_image(
            who=target.target, local_id=local_id, save_dir=save_dir
        )

    async def aclose(self) -> None:
        await self._driver.aclose()
