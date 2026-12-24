"""AstrBot 侧的闲鱼通道。旧版 protobuf 及其 SDK 只在独立解释器中加载。"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_WORKER = Path(__file__).with_name("_xianyu_worker.py").resolve()


@dataclass(frozen=True, slots=True, repr=False)
class Incoming:
    buyer_id: str
    conversation_id: str
    msg_id: str
    text: str
    item_id: str = ""
    images: tuple[str, ...] = ()
    nickname: str = ""


class TransportError(RuntimeError):
    """固定错误文案，避免将第三方异常或原始消息传入宿主日志。"""


class MockTransport:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []
        self.items: dict[str, dict[str, str]] = {}
        self._queue: asyncio.Queue[Incoming | None] = asyncio.Queue(256)
        self._open = False

    async def connect(self) -> None:
        if not self._open:
            self._queue = asyncio.Queue(256)
            self._open = True

    async def close(self) -> None:
        if self._open:
            self._open = False
            while not self._queue.empty():
                self._queue.get_nowait()
            self._queue.put_nowait(None)

    async def inject(self, message: Incoming) -> None:
        if not self._open:
            raise TransportError("模拟通道未启动")
        await self._queue.put(message)

    async def inbound(self) -> AsyncIterator[Incoming]:
        queue = self._queue
        while self._open and self._queue is queue:
            message = await queue.get()
            if message is None:
                break
            yield message

    async def send(self, conversation_id: str, buyer_id: str, text: str) -> None:
        if not self._open or not (conversation_id and buyer_id and text.strip()):
            raise TransportError("模拟通道未启动或发送参数为空")
        self.sent.append((conversation_id, buyer_id, text))

    async def item_info(self, item_id: str) -> dict[str, str]:
        return self.items.get(item_id, {}).copy()


class XianyuTransport:
    """按需从子进程拉取消息。请求号区分同时进行的收件、商品查询和发送。"""

    def __init__(self, cookie: str) -> None:
        self._cookie = cookie
        self._proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._sequence = 0
        self._lifecycle = asyncio.Lock()
        self._writer = asyncio.Lock()
        self._receiving = asyncio.Lock()
        self._receive: asyncio.Task[Any] | None = None

    async def connect(self) -> None:
        async with self._lifecycle:
            if self._reader and not self._reader.done():
                return
            await self._stop()
            python = os.environ.get("XIANYU_PYTHON") or sys.executable
            if not Path(python).is_absolute():
                raise TransportError("XIANYU_PYTHON 必须指向独立环境的 Python 可执行文件")
            # 不继承宿主模型密钥等环境变量，Cookie 只通过匿名管道传递。
            copied = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"}
            env = {k: v for k, v in os.environ.items() if k.upper() in copied}
            try:
                self._proc = await asyncio.create_subprocess_exec(
                    python,
                    "-I",
                    "-B",
                    "-u",
                    str(_WORKER),
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    env=env,
                    limit=2**22,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
                self._reader = asyncio.create_task(self._read(self._proc))
                await self._call("open", cookie=self._cookie)
            except asyncio.CancelledError:
                await self._stop()
                raise
            except Exception:
                await self._stop()
                raise TransportError("闲鱼通道启动失败，请检查独立解释器、SDK 和登录态") from None

    async def _read(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        try:
            while line := await proc.stdout.readline():
                frame = json.loads(line)
                future = self._pending.get(frame["id"])
                if future is not None and not future.done():
                    future.set_result(frame)
        except (OSError, TypeError, KeyError, ValueError):
            pass
        finally:
            for future in self._pending.values():
                if not future.done():
                    future.set_result(None)

    async def _call(self, op: str, **params: str) -> Any:
        proc = self._proc
        if not proc or not proc.stdin or not self._reader or self._reader.done():
            raise TransportError("闲鱼通道已退出")
        self._sequence += 1
        key = self._sequence
        future = self._pending[key] = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(None if op == "receive" else 20):
                async with self._writer:
                    if self._proc is not proc:
                        raise TransportError("闲鱼连接已变更")
                    line = json.dumps({"op": op, "id": key, **params}, ensure_ascii=False)
                    proc.stdin.write(line.encode() + b"\n")
                    await proc.stdin.drain()
                frame = await future
            if frame and frame.get("ok"):
                return frame["data"]
        except (TimeoutError, OSError, KeyError, UnicodeError):
            pass
        finally:
            self._pending.pop(key, None)
        if op == "send":
            raise TransportError("未确认写入，请在闲鱼核对，勿自动补发")
        raise TransportError("闲鱼请求失败，请检查通道状态")

    async def inbound(self) -> AsyncIterator[Incoming]:
        proc = self._proc
        while proc and self._proc is proc:
            try:
                # 轮询超时只取消调用者的等待，下一次收件继续使用同一请求。
                async with self._receiving:
                    if self._proc is not proc:
                        return
                    if self._receive is None:
                        self._receive = asyncio.create_task(self._call("receive"))
                    data = await asyncio.shield(self._receive)
                    self._receive = None
            except TransportError:
                if self._proc is not proc:
                    return
                raise
            if self._proc is proc:
                data["images"] = tuple(data["images"])
                yield Incoming(**data)

    async def send(self, conversation_id: str, buyer_id: str, text: str) -> None:
        await self._call("send", cid=conversation_id, buyer=buyer_id, text=text)

    async def item_info(self, item_id: str) -> dict[str, str]:
        if item_id:
            with contextlib.suppress(TransportError):
                result = await self._call("item", item=item_id)
                if isinstance(result, dict):
                    return result
        return {}

    async def close(self) -> None:
        async with self._lifecycle:
            await self._stop()

    async def _stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc:
            if proc.stdin:
                proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), 3)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
        if self._reader:
            self._reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._reader
            self._reader = None
        if self._receive:
            with contextlib.suppress(TransportError, asyncio.CancelledError):
                await self._receive
            self._receive = None
