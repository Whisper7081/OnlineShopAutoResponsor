"""pyxianyu 真实通道适配层。

边界：
- 本文件是**唯一**允许 import pyxianyu 的地方（AGENTS.md 硬性规则）；
- Cookie 只从系统钥匙串读，绝不打印/写日志/落库；
- 商品信息只经 `get_item_info()` 获取，映射不到的字段留空，禁止猜测。

已知未确认项（需用 `scripts/xianyu_probe.py` 在真实账号上校准）：
- 推送 payload 的嵌套字段名（当前按 `payload["1"]["2"]`=会话ID、
  `payload["1"]["10"]`={senderUserId, reminderTitle, reminderContent} 解析）；
- 平台是否下发稳定消息 ID（没有时用自增序号兜底，无法跨重投去重）；
- 会话所属商品 ID 的字段位置（当前不猜，item_id 留 None）。
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import time
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, cast

from xianyu.cookie_tools import (
    cookie_string_for_pyxianyu,
    device_id_for,
    parse_cookie_string,
    validate_xianyu_cookies,
)
from xianyu.credentials import XIANYU_COOKIE_SECRET, SecretStore
from xianyu.protocol import InboundMessage, ItemInfo

logger = logging.getLogger(__name__)

# pyxianyu 发送 payload 里的内容类型：1=文本，2=图片
_CONTENT_TYPE_IMAGE = 2

#: 推送回调：库在收到 WebSocket 消息时调用 (message, websocket)
PushHandler = Callable[[Any, Any], Any]

#: 无法解码的推送帧，头几条打 WARN（之后每 100 条一次），便于发现平台改加密
_UNDECODABLE_WARN_LIMIT = 5


class PyxianyuChannelError(RuntimeError):
    """通道不可用（未登录/未连接/无法发送）。"""


@dataclass(frozen=True, slots=True)
class ParsedPush:
    cid: str
    sender_id: str
    nick: str
    text: str
    content_type: int | None = None
    message_id: str | None = None
    image_urls: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ConversationRef:
    cid: str


class LiveLike(Protocol):
    async def main(self) -> None: ...

    async def send_msg(self, ws: Any, cid: str, toid: str, message: Mapping[str, Any]) -> None: ...


class ApisLike(Protocol):
    def get_item_info(self, item_id: str) -> Mapping[str, Any]: ...


# 工厂签名：cookies 字符串 + 推送回调 -> 连接对象（真实实现需注入回调，测试可注入假对象）
LiveFactory = Callable[[str, PushHandler], LiveLike]
ApisFactory = Callable[[Mapping[str, str], str], ApisLike]


# --------------------------------------------------------------- payload 解析
#: 帧里带了 syncPushPackage，但内层 data 既不是 JSON 也解不开（加密形态变化/缺依赖）。
UNDECODABLE = "undecodable"


def _decrypt_payload(raw: str) -> Mapping[str, Any] | None:
    """用 pyxianyu 的 decrypt 解 base64 + msgpack 形态（真实推送的主要形态）。

    pyxianyu 是可选依赖；未安装或解不开时返回 None，由调用方按「无法解析」处理。
    """
    try:
        from pyxianyu.utils.xianyu_utils import decrypt
    except ImportError:
        return None
    try:
        decoded = json.loads(decrypt(raw))
    except Exception:  # decrypt = base64 + msgpack + json，异常类型不固定
        return None
    return decoded if isinstance(decoded, Mapping) else None


def _decode_inner_payload(raw: str) -> Mapping[str, Any] | None:
    """解码 ``body.syncPushPackage.data[0].data``：先试明文 JSON，再试 decrypt。

    真实闲鱼推送绝大多数是 base64 + msgpack 的加密帧；只解 JSON 会把买家消息
    全部静默丢掉（2026-12 在真实账号上实测确认），所以两条路径都必须走。
    """
    text = raw.strip()
    if text.startswith(("{", "[")):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, Mapping):
            return parsed
    return _decrypt_payload(text)


def _extract_payload(message: Mapping[str, Any]) -> tuple[Mapping[str, Any] | None, str]:
    """把 WebSocket 推送拆到内层业务 payload；第二个返回值说明失败原因。"""
    body = message.get("body")
    if isinstance(body, Mapping):
        package = body.get("syncPushPackage")
        if isinstance(package, Mapping):
            items = package.get("data")
            if isinstance(items, list) and items and isinstance(items[0], Mapping):
                raw = items[0].get("data")
                if isinstance(raw, Mapping):
                    return raw, ""
                if isinstance(raw, str):
                    decoded = _decode_inner_payload(raw)
                    return (decoded, "") if decoded is not None else (None, UNDECODABLE)
    # 有些分支推送过来时已经是业务 payload
    if "1" in message:
        return message, ""
    return None, ""


def _payload_from_push(message: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """把 WebSocket 推送拆到内层业务 payload。"""
    payload, _reason = _extract_payload(message)
    return payload


def _as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def decode_push(message: Mapping[str, Any]) -> ParsedPush | None:
    """把一条推送解码成 ParsedPush；不认识的结构返回 None（绝不猜测）。"""
    return _parse_payload(_payload_from_push(message))


def _parse_payload(payload: Mapping[str, Any] | None) -> ParsedPush | None:
    """把已解码的业务 payload 映射成 ParsedPush；不认识就返回 None。"""
    if payload is None:
        return None
    node = payload.get("1")
    if not isinstance(node, Mapping):
        return None
    cid_raw = node.get("2")
    detail = node.get("10")
    if not isinstance(cid_raw, str) or not isinstance(detail, Mapping):
        return None
    sender_id = detail.get("senderUserId")
    if not isinstance(sender_id, str) or not sender_id:
        return None
    nick = detail.get("reminderTitle")
    text = detail.get("reminderContent")
    content_type = _as_int(detail.get("contentType") or detail.get("reminderContentType"))
    raw_mid = detail.get("messageId") or detail.get("msgId") or detail.get("mid")
    image_urls = _extract_image_urls(payload)
    return ParsedPush(
        cid=cid_raw.split("@")[0],
        sender_id=sender_id,
        nick=nick if isinstance(nick, str) else "",
        text=text if isinstance(text, str) else "",
        content_type=content_type if content_type is not None or not image_urls else 2,
        message_id=raw_mid if isinstance(raw_mid, str) and raw_mid else None,
        image_urls=image_urls,
    )


#: 单条推送最多提取的图片数；与 QQ 侧通知上限分开（这里保留原始张数供记录）。
MAX_PUSH_IMAGE_URLS = 9
#: 图片容器里可能出现的键名。
_IMAGE_LIST_KEYS = ("pics", "picUrls", "images", "imageUrls")
#: 扫描深度上限，避免异常深的报文拖慢解析。
_MAX_SCAN_DEPTH = 8


def _looks_like_image_url(url: str) -> bool:
    if not url.startswith(("http://", "https://")) or len(url) > 2048:
        return False
    lowered = url.lower()
    if any(ext in lowered for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif")):
        return True
    # 闲鱼图片常用 CDN 域名（不带扩展名时兜底判断）
    return "alicdn" in lowered or "goofish" in lowered


def _try_base64_json(text: str) -> object | None:
    """把 base64 文本解出 JSON（闲鱼图片消息常把 payload 放 custom.data 里）。"""
    if len(text) > 2 * 1024 * 1024:
        return None
    try:
        raw = base64.b64decode(text, validate=False)
    except (ValueError, TypeError):
        return None
    if not raw:
        return None
    try:
        return cast("object", json.loads(raw.decode("utf-8")))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def _extract_image_urls(
    value: object, found: list[str] | None = None, depth: int = 0
) -> tuple[str, ...]:
    """从推送报文里尽力提取买家图片 URL；只认图片容器，避免误提普通链接。"""
    if found is None:
        found = []
    if depth > _MAX_SCAN_DEPTH or len(found) >= MAX_PUSH_IMAGE_URLS:
        return tuple(found)
    if isinstance(value, Mapping):
        for key in _IMAGE_LIST_KEYS:
            raw = value.get(key)
            if isinstance(raw, list):
                for entry in raw:
                    if isinstance(entry, str) and _looks_like_image_url(entry):
                        found.append(entry)
                    elif isinstance(entry, Mapping):
                        url = entry.get("url") or entry.get("picUrl")
                        if isinstance(url, str) and _looks_like_image_url(url):
                            found.append(url)
        image = value.get("image")
        if isinstance(image, Mapping):
            _extract_image_urls(image, found, depth + 1)
        for inner in value.values():
            _extract_image_urls(inner, found, depth + 1)
    elif isinstance(value, list):
        for inner in value:
            _extract_image_urls(inner, found, depth + 1)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return tuple(found)
        if text[:1] in "{[":
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                return tuple(found)
            _extract_image_urls(parsed, found, depth + 1)
        elif len(text) > 32:
            decoded = _try_base64_json(text)
            if decoded is not None:
                _extract_image_urls(decoded, found, depth + 1)
    return tuple(dict.fromkeys(found))[:MAX_PUSH_IMAGE_URLS]


def _as_text(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, Mapping):
        for key in ("text", "value", "price"):
            inner = value.get(key)
            if isinstance(inner, str) and inner.strip():
                return inner.strip()
            if isinstance(inner, int | float) and not isinstance(inner, bool):
                return str(inner)
    if isinstance(value, int | float) and not isinstance(value, bool):
        return str(value)
    return ""


def _image_urls(item: Mapping[str, Any]) -> tuple[str, ...]:
    raw = item.get("images") or item.get("picUrls") or item.get("imageUrls")
    urls: list[str] = []
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, str) and entry:
                urls.append(entry)
            elif isinstance(entry, Mapping):
                url = entry.get("url") or entry.get("picUrl")
                if isinstance(url, str) and url:
                    urls.append(url)
    return tuple(urls)


def map_item_payload(item_id: str, payload: Mapping[str, Any]) -> ItemInfo | None:
    """把 mtop 商品详情响应映射成 ItemInfo；拿不到商品结构返回 None。

    attributes 不猜：真实字段名待 probe 校准，宁可留空也不编造。
    """
    data = payload.get("data")
    if not isinstance(data, Mapping):
        return None
    item = data.get("item")
    if not isinstance(item, Mapping):
        return None
    return ItemInfo(
        item_id=item_id,
        title=_as_text(item.get("title")),
        description=_as_text(item.get("desc")) or _as_text(item.get("description")),
        price=_as_text(item.get("soldPrice")) or _as_text(item.get("price")),
        condition=_as_text(item.get("condition")) or _as_text(item.get("stuffStatus")),
        attributes={},
        image_urls=_image_urls(item),
    )


# --------------------------------------------------------------- 默认实现工厂
def _default_apis(cookies: Mapping[str, str], device_id: str) -> ApisLike:
    try:
        from pyxianyu import XianyuApis
    except ImportError as exc:  # 可选依赖未安装时给出可读报错
        raise PyxianyuChannelError("未安装 pyxianyu，请先执行 `uv sync --extra xianyu`") from exc
    return cast(ApisLike, XianyuApis(dict(cookies), device_id))


def _default_live(cookies_str: str, on_push: PushHandler) -> LiveLike:
    try:
        from pyxianyu import XianyuLive
    except ImportError as exc:
        raise PyxianyuChannelError("未安装 pyxianyu，请先执行 `uv sync --extra xianyu`") from exc

    class _Live(XianyuLive):  # type: ignore[misc]
        """把库自带的“复读”回调换成我们的事件入口。"""

        async def handle_message(self, message: Any, websocket: Any) -> None:
            await on_push(message, websocket)

    return _Live(cookies_str)


# ------------------------------------------------------------------- 通道
class PyxianyuChannel:
    """基于 pyxianyu 的真实闲鱼通道。"""

    def __init__(
        self,
        *,
        secret_store: SecretStore,
        live_factory: LiveFactory | None = None,
        apis_factory: ApisFactory | None = None,
    ) -> None:
        self._secret_store = secret_store
        self._live_factory = live_factory or _default_live
        self._apis_factory = apis_factory or _default_apis
        self._queue: asyncio.Queue[InboundMessage | None] = asyncio.Queue()
        self._conversations: dict[str, ConversationRef] = {}
        self._live: LiveLike | None = None
        self._apis: ApisLike | None = None
        self._ws: Any = None
        self._task: asyncio.Task[None] | None = None
        self._my_id: str = ""
        self._seq = 0
        self._undecodable_frames = 0
        self.connected = False

    # ------------------------------------------------------------ 生命周期
    async def connect(self) -> None:
        raw = self._secret_store.get(XIANYU_COOKIE_SECRET)
        if not raw:
            raise PyxianyuChannelError(
                "系统钥匙串中没有闲鱼 Cookie，请先运行 `uv run python scripts/xianyu_login.py`"
            )
        cookies = parse_cookie_string(raw)
        validate_xianyu_cookies(cookies)
        self._my_id = cookies["unb"]
        self._apis = self._apis_factory(cookies, device_id_for(cookies))
        self._live = self._live_factory(cookie_string_for_pyxianyu(cookies), self._on_push)
        self._task = asyncio.create_task(self._run_live(), name="xianyu-live")
        self.connected = True

    async def _run_live(self) -> None:
        live = self._live
        if live is None:
            raise PyxianyuChannelError("通道尚未初始化，无法启动 WebSocket")
        try:
            await live.main()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # 连接层异常不能静默吞掉
            logger.error("闲鱼 WebSocket 异常退出: %s", exc)
            self.connected = False

    async def close(self) -> None:
        self.connected = False
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._ws = None
        self._live = None
        self._queue.put_nowait(None)

    def inbound(self) -> AsyncIterator[InboundMessage]:
        async def _gen() -> AsyncIterator[InboundMessage]:
            while True:
                item = await self._queue.get()
                if item is None:
                    return
                yield item

        return _gen()

    # ------------------------------------------------------------ 收发
    async def _on_push(self, message: Any, websocket: Any) -> None:
        self._ws = websocket
        if not isinstance(message, Mapping):
            return
        payload, reason = _extract_payload(message)
        parsed = _parse_payload(payload)
        if parsed is None:
            if reason == UNDECODABLE:
                self._undecodable_frames += 1
                # 只在头几条与每 100 条时告警，避免高频帧刷屏；不打印任何报文内容
                if (
                    self._undecodable_frames <= _UNDECODABLE_WARN_LIMIT
                    or self._undecodable_frames % 100 == 0
                ):
                    logger.warning(
                        "闲鱼推送帧无法解码（累计 %d 条）：加密形态可能变化或缺少 pyxianyu",
                        self._undecodable_frames,
                    )
            else:
                logger.debug("无法识别的推送结构，已跳过")
            return
        if self._my_id and parsed.sender_id == self._my_id:
            return  # 自己发的消息不当作买家入站
        self._conversations[parsed.sender_id] = ConversationRef(cid=parsed.cid)
        self._queue.put_nowait(self._build_inbound(parsed))

    def _build_inbound(self, parsed: ParsedPush) -> InboundMessage:
        self._seq += 1
        msg_id = parsed.message_id or f"pyx-{parsed.cid}-{self._seq}-{int(time.time() * 1000)}"
        is_image = parsed.content_type == _CONTENT_TYPE_IMAGE or bool(parsed.image_urls)
        return InboundMessage(
            msg_id=msg_id,
            buyer_id=parsed.sender_id,
            buyer_nick=parsed.nick,
            text=parsed.text,
            image_urls=parsed.image_urls,
            has_attachment=is_image,
        )

    async def send_reply(self, in_reply_to: InboundMessage, text: str) -> str:
        return await self.send_to(in_reply_to.buyer_id, text)

    async def send_to(self, buyer_id: str, text: str) -> str:
        """按 buyer_id 主动发消息（QQ 群人工接管代发）。

        依赖此前收到过该买家的消息（用于拿会话 cid）；没有记录就报错，
        绝不猜测/新建会话。
        """
        return await self._send_payload(buyer_id, {"type": "text", "text": text})

    async def send_image_to(
        self, buyer_id: str, image_url: str, *, width: int = 0, height: int = 0
    ) -> str:
        """按 buyer_id 发图片（copysend 转发群图片）。

        pyxianyu 的图片消息按 URL 发送，平台会自行拉取；URL 失效/需要鉴权时
        发送会失败，调用方应降级为文本链接。宽高缺失传 0，由平台侧处理。
        """
        if not image_url.strip():
            raise PyxianyuChannelError("图片 URL 为空，无法发送")
        return await self._send_payload(
            buyer_id,
            {
                "type": "image",
                "image_url": image_url,
                "width": max(width, 0),
                "height": max(height, 0),
            },
        )

    async def _send_payload(self, buyer_id: str, message: Mapping[str, Any]) -> str:
        if self._live is None or self._ws is None:
            raise PyxianyuChannelError("WebSocket 尚未就绪，无法发送回复")
        ref = self._conversations.get(buyer_id)
        if ref is None:
            raise PyxianyuChannelError(
                f"没有与买家 {buyer_id} 的会话记录，无法发送（需先收到该买家消息）"
            )
        await self._live.send_msg(self._ws, ref.cid, buyer_id, message)
        return f"pyxianyu-{int(time.time() * 1000)}"

    async def send_local_image(
        self, buyer_id: str, image_path: Path, *, public_url: str = ""
    ) -> str:
        """发送本地商品图片端口：配置公网 URL 时走 send_image_to；纯本地文件待图床上传接入。"""
        if public_url.strip():
            return await self.send_image_to(buyer_id, public_url.strip())
        raise PyxianyuChannelError(
            f"本地图片 {image_path.name} 尚未配置公网 URL 且图床上传端口未接入，暂无法直发闲鱼"
        )

    async def get_item_info(self, item_id: str) -> ItemInfo | None:
        if self._apis is None:
            raise PyxianyuChannelError("通道未连接，无法获取商品详情")
        try:
            payload = await asyncio.to_thread(self._apis.get_item_info, item_id)
        except Exception as exc:  # 通道侧失败一律降级为“拿不到”，由上层拒绝编造
            logger.warning("获取商品详情失败 item_id=%s: %s", item_id, exc)
            return None
        return map_item_payload(item_id, payload)
