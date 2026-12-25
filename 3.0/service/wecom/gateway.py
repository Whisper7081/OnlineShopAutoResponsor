"""企业微信智能机器人长连接与请求回执复用。"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Protocol

from websockets.asyncio.client import connect as ws_connect

from core.audit import AuditEntry, AuditSink
from wecom.protocol import DEFAULT_WS_URL, new_req_id, subscribe_frame


class Socket(Protocol):
    async def recv(self) -> str | bytes: ...
    async def send(self, message: str) -> None: ...
    async def close(self) -> None: ...


Connect = Callable[[str], Awaitable[Socket]]


async def _connect(url: str) -> Socket:
    return await ws_connect(url, ping_interval=None, max_size=4 * 1024 * 1024)


def _decode(raw: str | bytes) -> dict[str, Any] | None:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


class WecomGateway:
    def __init__(
        self,
        *,
        bot_id: str,
        secret: str,
        audit: AuditSink,
        url: str = DEFAULT_WS_URL,
        connect: Connect | None = None,
        heartbeat_seconds: float = 30.0,
        timeout: float = 10.0,
        base_backoff: float = 1.0,
        max_backoff: float = 30.0,
    ) -> None:
        self._bot_id = bot_id
        self._secret = secret
        self._audit = audit
        self._url = url
        self._connect = connect or _connect
        self._heartbeat = max(heartbeat_seconds, 1.0)
        self._timeout = max(timeout, 0.1)
        self._base_backoff = max(base_backoff, 0.0)
        self._max_backoff = max(max_backoff, self._base_backoff)
        self._socket: Socket | None = None
        self._stopped = False
        self._events: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._send_lock = asyncio.Lock()
        self.connected = False
        self.last_event_at: str | None = None
        self.last_error: str | None = None
        self.last_disconnect_reason = ""

    def stop(self) -> None:
        self._stopped = True

    def reopen(self) -> None:
        self._stopped = False

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        while not self._stopped:
            item = await self._events.get()
            if item is None:
                return
            yield item

    async def run(self) -> None:
        backoff = self._base_backoff
        while not self._stopped:
            socket: Socket | None = None
            try:
                socket = await self._connect(self._url)
                self._socket = socket
                self.connected = True
                self._write("wecom.ws.connected", "WebSocket 已连接")
                await self._subscribe(socket)
                self._write("wecom.ws.subscribed", "长连接订阅成功")
                backoff = self._base_backoff
                await self._read_loop(socket)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                message = f"{type(exc).__name__}: {exc}"[:200]
                self.last_error = message
                self._write("wecom.ws.error", message, result="failed")
            finally:
                self.connected = False
                self._socket = None
                self._fail_pending(ConnectionError("企业微信长连接已断开"))
                if socket is not None:
                    with contextlib.suppress(Exception):
                        await socket.close()
            if not self._stopped:
                self._write("wecom.ws.reconnect", "长连接断开，准备重连")
                await asyncio.sleep(backoff)
                backoff = min(max(backoff * 2, self._base_backoff), self._max_backoff)
        await self._events.put(None)

    async def _subscribe(self, socket: Socket) -> None:
        req_id = new_req_id()
        await socket.send(subscribe_frame(self._bot_id, self._secret, req_id=req_id))
        while True:
            raw = await asyncio.wait_for(socket.recv(), timeout=self._timeout)
            payload = _decode(raw)
            if payload is None:
                continue
            if payload.get("cmd") == "aibot_event_callback":
                self._queue(payload)
                continue
            if payload.get("cmd") == "aibot_subscribe" or _req_id(payload) == req_id:
                code = payload.get("errcode", 0)
                if code not in (0, None):
                    raise ConnectionError(f"订阅失败 errcode={code}")
                return

    async def _read_loop(self, socket: Socket) -> None:
        missed = 0
        while not self._stopped:
            try:
                raw = await asyncio.wait_for(socket.recv(), timeout=self._heartbeat)
            except TimeoutError as exc:
                missed += 1
                if missed >= 2:
                    self._write("wecom.ws.heartbeat_missed", "连续两次心跳超时", result="failed")
                    raise TimeoutError("企业微信心跳超时") from exc
                req_id = new_req_id()
                await socket.send(
                    json.dumps({"cmd": "ping", "headers": {"req_id": req_id}}, ensure_ascii=False)
                )
                continue
            payload = _decode(raw)
            if payload is None:
                continue
            cmd = str(payload.get("cmd") or "")
            if cmd == "pong":
                missed = 0
                continue
            req_id = _req_id(payload)
            future = self._pending.pop(req_id, None) if req_id else None
            if future is not None and not future.done():
                future.set_result(payload)
                continue
            self._queue(payload)
            self.last_event_at = datetime.now(UTC).isoformat()
            if cmd == "aibot_event_callback":
                event = (
                    payload.get("body", {}).get("event", {})
                    if isinstance(payload.get("body"), Mapping)
                    else {}
                )
                if isinstance(event, Mapping) and event.get("event_type") == "disconnected_event":
                    self.last_disconnect_reason = "disconnected_event"
                    self._stopped = True
                    self._write(
                        "wecom.ws.disconnected", "机器人长连接被新连接替代", result="failed"
                    )
                    return

    async def request(self, payload: str, *, req_id: str) -> dict[str, Any]:
        socket = self._socket
        if socket is None or not self.connected:
            raise ConnectionError("企业微信长连接未连接")
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[req_id] = future
        try:
            async with self._send_lock:
                await socket.send(payload)
            return await asyncio.wait_for(future, timeout=self._timeout)
        finally:
            self._pending.pop(req_id, None)

    def _queue(self, payload: dict[str, Any]) -> None:
        self._events.put_nowait(payload)

    def _fail_pending(self, error: Exception) -> None:
        pending, self._pending = self._pending, {}
        for future in pending.values():
            if not future.done():
                future.set_exception(error)

    def _write(self, event: str, summary: str, *, result: str = "ok") -> None:
        self._audit.write(AuditEntry(event=event, actor="wecom.ws", summary=summary, result=result))


def _req_id(payload: Mapping[str, Any]) -> str:
    headers = payload.get("headers")
    return str(headers.get("req_id") or "") if isinstance(headers, Mapping) else ""
