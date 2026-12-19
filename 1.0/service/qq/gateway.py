"""QQ 官方 Bot 的 WebSocket 接入（本地/无公网部署用）。

协议要点（官方 Bot v2）：
1. 连接 `wss://api.sgroup.qq.com/websocket`，先收 `op=10` Hello（含 `heartbeat_interval` 毫秒）；
2. 发 `op=2` Identify：`token` 形如 `"QQBot {access_token}"`，`intents` 决定订阅哪些事件
   （**群 @机器人 消息**属于 `GROUP_AND_C2C_EVENT = 1 << 25`）；
3. 收到 `op=0 READY`（带 `session_id`）后进入收事件循环；定期发 `op=1` 心跳，服务端回 `op=11`；
4. 断线后优先 `op=6 Resume`（带 `session_id` + 最后 `seq`）；
   `op=9` 表示 session 失效，需重新 Identify；
5. 关闭码 4006/4007/4008 表示 token 异常，需作废缓存后重连。

本模块只负责「连上、鉴权、心跳、重连、产出事件」：
不解析业务、不发群消息、不写业务审计（连接生命周期审计除外）。
业务处理在 `qq/ws_worker.py`。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from websockets.asyncio.client import connect as ws_connect

from core.audit import AuditEntry, AuditSink
from qq.token import AccessTokenError

#: QQ 官方 Bot 的 WebSocket 网关地址。
DEFAULT_WS_URL = "wss://api.sgroup.qq.com/websocket"

#: 群聊 @机器人 / 单聊消息事件（QQ 群场景必须订阅这个 intent）。
INTENT_GROUP_AND_C2C = 1 << 25
#: 频道（guild）公开消息事件，仅频道机器人需要。
INTENT_PUBLIC_GUILD_MESSAGES = 1 << 30

#: 服务端未给 heartbeat_interval 时的保守默认值（毫秒）。
DEFAULT_HEARTBEAT_INTERVAL_MS = 41_250

#: token 失效类关闭码：作废缓存后重连。
TOKEN_INVALID_CLOSE_CODES = frozenset({4006, 4007, 4008})
#: session 失效类关闭码：清空 session 后重新 Identify。
SESSION_RESET_CLOSE_CODES = frozenset({4009})

ERROR_SUMMARY_LIMIT = 200

Data = str | bytes


class GatewayConnection(Protocol):
    """WebSocket 连接的最小接口（测试用本地服务或假连接替换）。"""

    async def recv(self) -> Data: ...

    async def send(self, message: str) -> None: ...

    async def close(self) -> None: ...


ConnectFactory = Callable[[str], Awaitable[GatewayConnection]]


class TokenProvider(Protocol):
    """提供 access_token；`AccessTokenManager` 满足该协议。"""

    async def get(self) -> str: ...

    async def invalidate(self) -> None: ...


@dataclass(frozen=True, slots=True)
class GatewayEvent:
    """一条 op=0 事件；`event_type` 如 `GROUP_AT_MESSAGE_CREATE`。"""

    op: int
    event_type: str
    event_id: str
    data: Mapping[str, Any]


@dataclass(slots=True)
class _Session:
    session_id: str | None = None
    seq: int | None = None


async def default_connect(url: str) -> GatewayConnection:
    """真实连接；ping 交给 QQ 协议自己的心跳，关掉 websockets 的 ping。"""
    connection = await ws_connect(url, ping_interval=None, max_size=4 * 1024 * 1024)
    return connection


def _decode(raw: Data) -> Mapping[str, Any] | None:
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _close_code(exc: BaseException) -> int | None:
    """尽量从异常里取出 WebSocket 关闭码（不存在则 None）。

    注意：`ConnectionClosed.code` 已废弃，优先读 `rcvd`/`sent` 帧上的 code。
    """
    for attr in ("rcvd", "sent"):
        frame = getattr(exc, attr, None)
        code = getattr(frame, "code", None)
        if isinstance(code, int):
            return code
    protocol_code = getattr(exc, "close_code", None)
    return protocol_code if isinstance(protocol_code, int) else None


class QQGateway:
    """带心跳与自动重连的事件源；`events()` 无限产出 `GatewayEvent`。"""

    def __init__(
        self,
        *,
        token_provider: TokenProvider,
        audit: AuditSink,
        url: str = DEFAULT_WS_URL,
        intents: int = INTENT_GROUP_AND_C2C,
        connect: ConnectFactory | None = None,
        base_backoff: float = 1.0,
        max_backoff: float = 30.0,
        recv_timeout: float = 90.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not url:
            raise ValueError("WebSocket url 不能为空")
        if intents <= 0:
            raise ValueError("intents 必须为正整数")
        self._tokens = token_provider
        self._audit = audit
        self._url = url
        self._intents = intents
        self._connect: ConnectFactory = connect or default_connect
        self._base_backoff = max(base_backoff, 0.0)
        self._max_backoff = max(max_backoff, self._base_backoff)
        self._recv_timeout = recv_timeout
        self._sleep = sleep
        self._session = _Session()
        self._stopped = False
        # ---- 只读观测字段（供 /api/qq/status 暴露，不在连接循环里被外部改写）
        self.connected = False
        self.last_event_at: str | None = None
        self.last_error: str | None = None

    # ------------------------------------------------------------------ 生命周期
    def stop(self) -> None:
        """请求停止；正在 `recv()` 的循环由调用方 cancel 任务结束。"""
        self._stopped = True

    async def events(self) -> AsyncIterator[GatewayEvent]:
        """连接并持续产出事件；断线自动重连（对上层透明）。"""
        backoff = self._base_backoff
        while not self._stopped:
            try:
                token = await self._tokens.get()
            except AccessTokenError as exc:
                self._write(
                    event="qq.ws.token_failed",
                    summary=str(exc)[:ERROR_SUMMARY_LIMIT],
                    result="failed",
                )
                await self._sleep(backoff)
                backoff = self._next_backoff(backoff)
                continue

            connection: GatewayConnection | None = None
            try:
                connection = await self._connect(self._url)
                self.connected = True
                self._write(event="qq.ws.connected", summary="WebSocket 已连接", result="ok")
                async for event in self._run_connection(connection, token):
                    backoff = self._base_backoff
                    self.last_event_at = _now_iso()
                    yield event
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # 网络/协议异常一律按「断开重连」处理，不向上抛
                self._handle_connection_error(exc)
            finally:
                self.connected = False
                if connection is not None:
                    with contextlib.suppress(Exception):
                        await connection.close()

            if self._stopped:
                return
            await self._sleep(backoff)
            backoff = self._next_backoff(backoff)

    # ------------------------------------------------------------------ 单次连接
    async def _run_connection(
        self, connection: GatewayConnection, token: str
    ) -> AsyncIterator[GatewayEvent]:
        hello = await self._recv(connection)
        payload = _decode(hello)
        if payload is None or payload.get("op") != 10:
            raise GatewayProtocolError("握手首包不是 Hello(op=10)")
        interval = _heartbeat_interval(payload)

        auth = self._auth_payload(token)
        await connection.send(json.dumps(auth, ensure_ascii=False))
        self._write(
            event="qq.ws.identified",
            summary="已发送 Identify" if auth["op"] == 2 else "已发送 Resume",
            result="ok",
            extra={"op": str(auth["op"])},
        )

        heartbeat = asyncio.create_task(self._heartbeat_loop(connection, interval))
        try:
            while True:
                raw = await self._recv(connection)
                payload = _decode(raw)
                if payload is None:
                    continue
                op = payload.get("op")
                if op == 0:
                    event = self._event_from_payload(payload)
                    if event is None:
                        continue
                    yield event
                elif op == 1:
                    # 服务端要求立即心跳
                    await connection.send(json.dumps({"op": 1, "d": self._session.seq}))
                elif op == 7:
                    self._write(
                        event="qq.ws.reconnect", summary="服务端要求重连(op=7)", result="ok"
                    )
                    return
                elif op == 9:
                    self._write(
                        event="qq.ws.session_invalid",
                        summary="session 失效(op=9)，将重新 Identify",
                        result="failed",
                    )
                    self._reset_session()
                    return
                # op=11 心跳回执 / 其它未知 op：忽略
        finally:
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat

    async def _heartbeat_loop(self, connection: GatewayConnection, interval: float) -> None:
        while True:
            await self._sleep(interval)
            try:
                await connection.send(json.dumps({"op": 1, "d": self._session.seq}))
            except Exception:
                # 连接已断，交给主循环重连
                return

    async def _recv(self, connection: GatewayConnection) -> Data:
        return await asyncio.wait_for(connection.recv(), timeout=self._recv_timeout)

    # ------------------------------------------------------------------ 鉴权
    def _auth_payload(self, token: str) -> dict[str, Any]:
        if self._session.session_id is not None and self._session.seq is not None:
            return {
                "op": 6,
                "d": {
                    "token": f"QQBot {token}",
                    "session_id": self._session.session_id,
                    "seq": self._session.seq,
                },
            }
        return {
            "op": 2,
            "d": {
                "token": f"QQBot {token}",
                "intents": self._intents,
                "shard": [0, 1],
                "properties": {},
            },
        }

    # ------------------------------------------------------------------ 事件与错误
    def _event_from_payload(self, payload: Mapping[str, Any]) -> GatewayEvent | None:
        seq = payload.get("s")
        if isinstance(seq, int):
            self._session.seq = seq
        event_type = str(payload.get("t") or "")
        data_raw = payload.get("d")
        data: Mapping[str, Any] = data_raw if isinstance(data_raw, Mapping) else {}
        if event_type == "READY":
            session_id = data.get("session_id")
            self._session.session_id = str(session_id) if session_id else None
            self._write(event="qq.ws.ready", summary="READY，开始接收事件", result="ok")
        event_id = str(payload.get("id") or data.get("id") or "")
        return GatewayEvent(op=0, event_type=event_type, event_id=event_id, data=data)

    def _handle_connection_error(self, exc: BaseException) -> None:
        code = _close_code(exc)
        if code == 1000:
            # 服务端正常关闭：不算错误，直接重连
            self._write(event="qq.ws.closed", summary="连接正常关闭，准备重连", result="ok")
            return
        if code in TOKEN_INVALID_CLOSE_CODES:
            self._reset_session()
            # 作废 token 缓存，下一轮重连会重新取
            task = asyncio.ensure_future(self._tokens.invalidate())
            task.add_done_callback(_swallow_task_error)
        elif code in SESSION_RESET_CLOSE_CODES:
            self._reset_session()
        self._write(
            event="qq.ws.error",
            summary=f"{type(exc).__name__}: {exc}"[:ERROR_SUMMARY_LIMIT],
            result="error",
            extra={"close_code": str(code) if code is not None else ""},
        )

    def _reset_session(self) -> None:
        self._session.session_id = None
        self._session.seq = None

    def _next_backoff(self, current: float) -> float:
        if current <= 0:
            return 0.0
        return min(current * 2, self._max_backoff)

    def _write(
        self,
        *,
        event: str,
        summary: str,
        result: str,
        extra: Mapping[str, str] | None = None,
    ) -> None:
        if result in ("error", "failed"):
            self.last_error = summary[:ERROR_SUMMARY_LIMIT]
        self._audit.write(
            AuditEntry(
                event=event,
                actor="qq.ws",
                target="gateway",
                summary=summary[:ERROR_SUMMARY_LIMIT],
                result=result,
                extra=dict(extra or {}),
            )
        )


class GatewayProtocolError(RuntimeError):
    """握手/报文不符合官方协议；按可重连错误处理。"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _heartbeat_interval(payload: Mapping[str, Any]) -> float:
    data = payload.get("d")
    raw = data.get("heartbeat_interval") if isinstance(data, Mapping) else None
    try:
        millis = int(str(raw))
    except (TypeError, ValueError):
        millis = DEFAULT_HEARTBEAT_INTERVAL_MS
    return max(millis / 1000.0, 0.05)


def _swallow_task_error(task: asyncio.Future[None]) -> None:
    with contextlib.suppress(asyncio.CancelledError, Exception):
        task.result()
