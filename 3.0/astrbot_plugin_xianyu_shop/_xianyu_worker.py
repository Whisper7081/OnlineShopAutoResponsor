"""独立 SDK 子进程。通过 stdin/stdout 收发单行 JSON，不导入 AstrBot 或旧后端。"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import socket
import sys
import time
from collections import OrderedDict
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

_WEBSOCKET_HOST = "wss-goofish.dingtalk.com"
_REAL_GETADDRINFO = socket.getaddrinfo


def _sort_ipv4_first(host: Any, infos: list[Any]) -> list[Any]:
    """Prefer IPv4 for the Xianyu WebSocket host.

    部分网络会公布 IPv6 地址但没有可用的 IPv6 路由。asyncio 先尝试 IPv6 时，SDK 的
    WebSocket 会在连接超时前都轮不到 IPv4。只对该 WebSocket 主机名排序，保留原
    getaddrinfo 的顺序作为同族内兜底。
    """
    if host in (_WEBSOCKET_HOST, _WEBSOCKET_HOST.encode()):
        return sorted(infos, key=lambda item: 0 if item[0] == socket.AF_INET else 1)
    return infos


def _ipv4_first_getaddrinfo(
    host: Any,
    port: Any,
    family: int = 0,
    type: int = 0,
    proto: int = 0,
    flags: int = 0,
) -> list[Any]:
    return _sort_ipv4_first(
        host,
        _REAL_GETADDRINFO(host, port, family, type, proto, flags),
    )


def _prefer_ipv4_for_websocket() -> None:
    if socket.getaddrinfo is not _ipv4_first_getaddrinfo:
        socket.getaddrinfo = _ipv4_first_getaddrinfo


def _value(value: Any) -> str:
    if isinstance(value, dict):
        return next((_value(value[k]) for k in ("text", "value", "price") if k in value), "")
    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        return str(value).strip()
    return ""


def _pictures(value: Any, found: list[str], depth: int = 0) -> None:
    """只解析图片容器。提取 URL 不会触发网络访问。"""
    if depth > 8 or len(found) >= 9:
        return
    if isinstance(value, dict):
        for key, child in value.items():
            if key in ("pics", "picUrls", "images", "imageUrls") and isinstance(child, list):
                for entry in child:
                    url = (
                        entry.get("url") or entry.get("picUrl")
                        if isinstance(entry, dict)
                        else entry
                    )
                    if (
                        isinstance(url, str)
                        and url.startswith(("https://", "http://"))
                        and len(url) <= 2048
                        and url not in found
                    ):
                        found.append(url)
                        if len(found) >= 9:
                            return
            _pictures(child, found, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _pictures(child, found, depth + 1)
    elif isinstance(value, str) and 0 < len(value) <= 2**20:
        text = value.strip()
        try:
            if text.startswith(("{", "[")):
                nested = json.loads(text)
            elif len(text) > 32:
                nested = json.loads(base64.b64decode(text, validate=True))
            else:
                return
        except (ValueError, UnicodeError):
            return
        _pictures(nested, found, depth + 1)


class Decoder:
    def __init__(self, seller: str) -> None:
        self.seller = seller
        self._undated: OrderedDict[str, tuple[float, str]] = OrderedDict()

    def decode(self, frame: dict[str, Any]) -> Iterator[dict[str, Any]]:
        body = frame.get("body")
        package = body.get("syncPushPackage") if isinstance(body, dict) else None
        batch = package.get("data") if isinstance(package, dict) else None
        if not isinstance(batch, list):
            batch = [{"data": frame}]
        for entry in batch:
            if not isinstance(entry, dict):
                continue
            try:
                raw = entry.get("data")
                if isinstance(raw, str):
                    if len(raw) > 2**21:
                        continue
                    try:
                        raw = json.loads(raw)
                    except json.JSONDecodeError:
                        try:
                            # 真实推送里也有 Base64 编码的 JSON。
                            raw = json.loads(base64.b64decode(raw).decode("utf-8"))
                        except Exception:
                            # SDK 的 Base64 + MessagePack 兼容入口。
                            from pyxianyu.utils.xianyu_utils import decrypt

                            raw = json.loads(decrypt(raw))
                if isinstance(raw, dict):
                    message = self._one(raw)
                    if message:
                        yield message
            except Exception:
                # 同一批中的坏包不能吞掉后续推送，不将报文或 SDK 异常转发到宿主。
                continue

    def _one(self, raw: dict[str, Any]) -> dict[str, Any] | None:
        node = raw.get("1")
        if not isinstance(node, dict) or not isinstance(node.get("10"), dict):
            return None
        detail = node["10"]
        buyer = _value(detail.get("senderUserId")).split("@")[0]
        cid = _value(node.get("2")).split("@")[0]
        if not cid or not buyer or buyer == self.seller:
            return None
        text = _value(detail.get("reminderContent"))
        images: list[str] = []
        _pictures(raw, images)
        if not text and not images:
            if _value(detail.get("contentType") or detail.get("reminderContentType")) != "2":
                return None
            text = "[图片]"

        def field(*keys: str) -> str:
            return next(
                (v for src in (detail, node, raw) for k in keys if (v := _value(src.get(k)))),
                "",
            )

        msg_id = field("messageId", "msgId", "mid")
        if not msg_id:
            normalized = json.dumps(raw, sort_keys=True, separators=(",", ":"))
            digest = hashlib.sha256(normalized.encode()).hexdigest()
            if field("timestamp", "sendTime", "createTime", "msgTime"):
                msg_id = "pyx-" + digest
            else:
                now = time.monotonic()
                cached = self._undated.get(digest)
                if cached is None or now - cached[0] >= 60:
                    cached = (now, "pyx-" + uuid4().hex)
                    self._undated[digest] = cached
                    self._undated.move_to_end(digest)
                    if len(self._undated) > 2048:
                        self._undated.popitem(last=False)
                msg_id = cached[1]
        return dict(
            buyer_id=buyer,
            conversation_id=cid,
            msg_id=msg_id,
            text=text,
            item_id=field("itemId"),
            images=images,
            nickname=_value(detail.get("reminderTitle")),
        )


def _cookies(raw: str) -> dict[str, str]:
    header = raw.strip()
    if header.lower().startswith("cookie:"):
        header = header[7:]
    cookies = {}
    for segment in header.replace("\r", ";").replace("\n", ";").split(";"):
        if not segment.strip():
            continue
        name, sep, value = segment.partition("=")
        if not sep or not name.strip():
            raise ValueError("invalid session")
        cookies[name.strip()] = value.strip()
    if not cookies.get("unb") or not cookies.get("_m_h5_tk"):
        raise ValueError("missing session")
    return cookies


def _check_sdk() -> Any:
    import pyxianyu

    if pyxianyu.__version__ != "1.0.0":
        raise RuntimeError("unsupported SDK")
    return pyxianyu


def _make_live(cookies: dict[str, str], receive: Any) -> Any:
    _check_sdk()
    from pyxianyu import XianyuLive

    class Live(XianyuLive):  # type: ignore[misc]
        def user_alive(self) -> None:
            # SDK 原有的循环线程无法取消，改由事件循环定期续期。
            pass

        async def init(self, ws: Any) -> None:
            # 同步 HTTP 只在线程中运行。WebSocket 帧回到创建它的事件循环写出。
            frames: list[str] = []

            class Registration:
                async def send(self, frame: str) -> None:
                    frames.append(frame)

            prepare = super().init
            try:
                async with self.http_lock:
                    await asyncio.to_thread(lambda: asyncio.run(prepare(Registration())))
                for frame in frames:
                    await ws.send(frame)
            except Exception:
                await ws.close()

        async def heart_beat(self, ws: Any) -> None:
            try:
                await super().heart_beat(ws)
            except Exception:
                await ws.close()

        async def handle_message(self, message: Any, websocket: Any) -> None:
            # 覆盖 SDK 的默认回声回复，所有写操作只来自 AstrBot。
            await receive(message, websocket)

    live = Live("; ".join(f"{k}={v}" for k, v in cookies.items()))
    live.http_lock = asyncio.Lock()
    session = live.xianyu.session
    session.trust_env = False
    request = session.request

    def bounded(*args: Any, **kwargs: Any) -> Any:
        # SDK 1.0.0 的 get_token 显式传 verify=False。在真正发出请求前强制验证证书。
        kwargs.update(verify=True, timeout=(5, 10), allow_redirects=False)
        return request(*args, **kwargs)

    session.request = bounded
    return live


class Channel:
    def __init__(self, cookie: str) -> None:
        cookies = _cookies(cookie)
        self.decoder = Decoder(cookies["unb"])
        self.live = _make_live(cookies, self.on_push)
        self.ws: Any = None
        self.inbox: asyncio.Queue[dict[str, Any]] = asyncio.Queue(256)
        self.routes: OrderedDict[tuple[str, str], None] = OrderedDict()
        self.write_lock = asyncio.Lock()

    async def on_push(self, frame: dict[str, Any], ws: Any) -> None:
        if frame.get("code") in (200, "200"):
            self.ws = ws
        for message in self.decoder.decode(frame):
            self.ws = ws
            route = message["conversation_id"], message["buyer_id"]
            self.routes[route] = None
            self.routes.move_to_end(route)
            if len(self.routes) > 4096:
                self.routes.popitem(last=False)
            await self.inbox.put(message)

    async def run(self) -> None:
        delay = 2
        while True:
            try:
                await self.live.main()
            except Exception:
                pass
            finally:
                if self.ws is not None:
                    delay = 2
                self.ws = None
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    async def renew(self) -> None:
        while True:
            await asyncio.sleep(600)
            if self.ws is not None:
                with contextlib.suppress(Exception):
                    async with self.live.http_lock:
                        await asyncio.to_thread(self.live.xianyu.refresh_token)

    async def send(self, cid: str, buyer: str, text: str) -> None:
        async with asyncio.timeout(15), self.write_lock:
            if self.ws is None or (cid, buyer) not in self.routes or not text.strip():
                raise RuntimeError("no matching chat")
            # SDK 没有提供最终送达回执。结果不确定时不自动补发。
            await self.live.send_msg(self.ws, cid, buyer, {"type": "text", "text": text})

    async def item(self, item_id: str) -> dict[str, str]:
        async with asyncio.timeout(15), self.live.http_lock:
            payload = await asyncio.to_thread(self.live.xianyu.get_item_info, item_id)
        item = payload.get("data", {}).get("item")
        if not isinstance(item, dict):
            return {}
        return {
            "title": _value(item.get("title")),
            "price": _value(item.get("soldPrice")) or _value(item.get("price")),
            "description": _value(item.get("desc")) or _value(item.get("description")),
        }


def _write(key: int, data: Any = None, *, ok: bool = True) -> None:
    payload = json.dumps({"id": key, "ok": ok, "data": data}, ensure_ascii=False)
    sys.stdout.buffer.write(payload.encode() + b"\n")
    sys.stdout.buffer.flush()


async def _perform(channel: Channel, request: dict[str, Any]) -> None:
    key = request["id"]
    data: dict[str, Any] | None
    try:
        match request["op"]:
            case "receive":
                data = await channel.inbox.get()
            case "send":
                await channel.send(request["cid"], request["buyer"], request["text"])
                data = None
            case "item":
                data = await channel.item(request["item"])
            case _:
                raise ValueError("unsupported request")
        _write(key, data)
    except Exception:
        _write(key, ok=False)


async def _serve() -> None:
    _prefer_ipv4_for_websocket()
    stream = sys.stdin.buffer
    first = json.loads(await asyncio.to_thread(stream.readline))
    if first["op"] != "open":
        return
    try:
        channel = Channel(first["cookie"])
    except Exception:
        _write(first["id"], ok=False)
        return
    _write(first["id"])
    del first
    tasks = {asyncio.create_task(channel.run()), asyncio.create_task(channel.renew())}
    try:
        while line := await asyncio.to_thread(stream.readline):
            request = json.loads(line)
            task = asyncio.create_task(_perform(channel, request))
            tasks.add(task)
            task.add_done_callback(tasks.discard)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        channel.live.xianyu.session.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        print("pyxianyu", _check_sdk().__version__)
    else:
        asyncio.run(_serve())
