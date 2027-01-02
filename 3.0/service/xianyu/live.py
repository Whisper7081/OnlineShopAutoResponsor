"""受控 WS 连接。复用 SDK 注册和发送格式，不启动 SDK 后台线程。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping
from types import SimpleNamespace
from typing import Any

LIST_CONVERSATIONS = "/r/Conversation/listNewest"
LIST_MESSAGES = "/r/MessageManager/listUserMessages"


class HistoryTimeout(TimeoutError):
    def __init__(self, path: str) -> None:
        self.stage = "会话列表" if path == LIST_CONVERSATIONS else "历史消息"
        super().__init__(self.stage)


class HistoryRequestError(ConnectionError):
    """只保留本地阶段和数字响应码，不传递平台返回的错误正文。"""

    def __init__(self, path: str, code: object) -> None:
        self.stage = "会话列表" if path == LIST_CONVERSATIONS else "历史消息"
        raw = str(code)
        self.code = int(raw) if len(raw) == 3 and raw.isdecimal() else None
        super().__init__(self.stage, self.code)


class ManagedLive:
    def __init__(
        self,
        apis: Any,
        auth: Callable[[str], Awaitable[Mapping[str, Any]]],
        push: Callable[[Any, Any], Awaitable[None]],
        ready: Callable[[Any], None],
    ) -> None:
        self._apis = apis
        self._auth = auth
        self._push = push
        self._ready = ready
        self._pending: dict[str, tuple[str, asyncio.Future[Any]]] = {}
        self._initialized = asyncio.Event()
        self._ws: Any = None

    async def request(self, path: str, body: list[Any]) -> Any:
        if self._ws is None:
            raise ConnectionError
        from pyxianyu.utils.xianyu_utils import generate_mid

        ws = self._ws
        # 注册应答早于初始同步。等首个 /s/vulcan，空账号最多等两秒。
        if not self._initialized.is_set():
            try:
                await asyncio.wait_for(self._initialized.wait(), 2)
            except TimeoutError:
                pass
        if ws is not self._ws:
            raise ConnectionError
        # 与注册和心跳使用相同的 SDK 格式，避免 UUID 请求没有应答。
        mid = generate_mid()
        future = asyncio.get_running_loop().create_future()
        self._pending[mid] = (path, future)
        try:
            async with asyncio.timeout(12):
                await ws.send(json.dumps({"lwp": path, "headers": {"mid": mid}, "body": body}))
                return await future
        except TimeoutError as exc:
            raise HistoryTimeout(path) from exc
        finally:
            self._pending.pop(mid, None)

    async def _receive(self, ws: Any, registration: str) -> None:
        async for raw in ws:
            frame = json.loads(raw)
            headers = frame.get("headers") or {}
            mid = headers.get("mid")
            ok = str(frame.get("code", 200)) == "200"
            if mid and frame.get("lwp"):
                ack = {k: headers[k] for k in ("mid", "sid", "app-key", "ua", "dt") if k in headers}
                await ws.send(json.dumps({"code": 200, "headers": ack}))
            if mid in self._pending:
                path, future = self._pending[mid]
                if not future.done():
                    if ok:
                        future.set_result(frame.get("body"))
                    else:
                        future.set_exception(HistoryRequestError(path, frame.get("code")))
                continue
            if mid == registration or frame.get("lwp") == "/s/vulcan":
                if not ok:
                    raise ConnectionError
                if frame.get("lwp") == "/s/vulcan":
                    self._initialized.set()
                if self._ws is None:
                    self._ws = ws
                    self._ready(ws)
            if (
                self._ws is not None
                and frame.get("lwp") not in (LIST_MESSAGES, LIST_CONVERSATIONS)
                and isinstance(frame.get("body"), dict)
                and "syncPushPackage" in frame["body"]
            ):
                await self._push(frame, ws)
        raise ConnectionError

    async def _refresh(self) -> None:
        await asyncio.sleep(20)
        if self._ws is None:
            raise TimeoutError
        await asyncio.sleep(580)
        while True:
            await self._auth("refresh_token")
            await asyncio.sleep(600)

    async def main(self) -> None:
        from pyxianyu.utils.xianyu_utils import get_session_cookies_str
        from pyxianyu.xianyu_live import XianyuLive, _ws_connect

        result = await self._auth("get_token")
        if not result.get("data", {}).get("accessToken"):
            raise ConnectionError
        headers = {
            "Cookie": get_session_cookies_str(self._apis.session),
            "Origin": "https://www.goofish.com",
            "User-Agent": self._apis.client.build_json_headers()["user-agent"],
        }
        # 只给 SDK init 提供预取结果，避免在事件循环同步调用 get_token。
        registration = SimpleNamespace(
            device_id=self._apis.device_id, xianyu=SimpleNamespace(get_token=lambda: result)
        )
        async with _ws_connect("wss://wss-goofish.dingtalk.com/", headers) as ws:
            reg_mid = ""

            async def register(raw: str) -> None:
                nonlocal reg_mid
                packet = json.loads(raw)
                if packet["lwp"] == "/reg":
                    reg_mid = packet["headers"]["mid"]
                await ws.send(raw)

            await XianyuLive.init(registration, SimpleNamespace(send=register))
            try:
                async with asyncio.TaskGroup() as group:
                    group.create_task(self._receive(ws, reg_mid))
                    group.create_task(XianyuLive.heart_beat(registration, ws))
                    group.create_task(self._refresh())
            finally:
                self._ws = None
                self._initialized.clear()
                for _, future in self._pending.values():
                    if not future.done():
                        future.set_exception(ConnectionError())

    async def send_msg(self, ws: Any, cid: str, toid: str, message: Mapping[str, Any]) -> None:
        from pyxianyu import XianyuLive

        sender = SimpleNamespace(myid=self._apis.session.cookies.get_dict()["unb"])
        async with asyncio.timeout(12):
            await XianyuLive.send_msg(sender, ws, cid, toid, message)
