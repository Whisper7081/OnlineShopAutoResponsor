"""闲鱼通道。平台字段以脱敏探针为准，未知商品数据留空。"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, cast
from urllib.parse import unquote

from xianyu.cookie_tools import (
    cookie_string_for_pyxianyu,
    device_id_for,
    parse_cookie_string,
    validate_xianyu_cookies,
)
from xianyu.credentials import XIANYU_COOKIE_SECRET, SecretStore
from xianyu.live import LIST_CONVERSATIONS, LIST_MESSAGES, HistoryRequestError, ManagedLive
from xianyu.login_service import limit_http_timeout, merge_session_cookies
from xianyu.protocol import InboundMessage, ItemInfo

logger = logging.getLogger(__name__)

# pyxianyu 发送 payload 里的内容类型：1=文本，2=图片
_CONTENT_TYPE_IMAGE = 2

#: 单次同步每个会话最多拉取的历史消息条数。
HISTORY_MESSAGE_LIMIT = 60

#: 推送回调：库在收到 WebSocket 消息时调用 (message, websocket)
PushHandler = Callable[[Any, Any], Any]

#: 无法解码的推送帧，头几条打 WARN（之后每 100 条一次），便于发现平台改加密
_UNDECODABLE_WARN_LIMIT = 5


class PyxianyuChannelError(RuntimeError):
    """通道不可用（未登录/未连接/无法发送）。"""


class HistoryPageError(PyxianyuChannelError):
    """单个会话的历史消息页不符合预期。"""


@dataclass(frozen=True, slots=True)
class ParsedPush:
    cid: str
    sender_id: str
    nick: str
    text: str
    content_type: int | None = None
    message_id: str | None = None
    image_urls: tuple[str, ...] = ()
    item_id: str | None = None
    timestamp: int = 0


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
    """解码 ``body.syncPushPackage.data[*].data``：先试明文 JSON，再试 decrypt。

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


def _obj(value: Any) -> Mapping[str, Any]:
    if isinstance(value, str) and value.strip().startswith("{"):
        with contextlib.suppress(ValueError):
            value = json.loads(value)
    return value if isinstance(value, Mapping) else {}


def _payloads(message: Mapping[str, Any]) -> Iterator[Mapping[str, Any] | None]:
    package = _obj(_obj(message.get("body")).get("syncPushPackage"))
    items = package.get("data")
    if isinstance(items, list):
        for item in items:
            raw = _obj(item).get("data")
            if isinstance(raw, str):
                yield _decode_inner_payload(raw)
            elif isinstance(raw, Mapping):
                yield raw
    elif "1" in message:
        yield message


def _as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and len(value) <= 20 and value.strip().isdecimal():
        return int(value.strip())
    return None


def decode_push(message: Mapping[str, Any]) -> ParsedPush | None:
    """把一条推送解码成 ParsedPush；不认识的结构返回 None（绝不猜测）。"""
    return next((p for raw in _payloads(message) if raw and (p := _parse_payload(raw))), None)


def _pick(obj: Mapping[str, Any], *names: str) -> str:
    return next((s for key in names if (s := _as_text(obj.get(key)))), "")


def _item_id(obj: Mapping[str, Any], depth: int = 0) -> str | None:
    if depth > 4:
        return None
    iid = _pick(obj, "itemId", "item_id", "itemID")
    if iid and re.fullmatch(r"[\w-]{1,80}", iid):
        return iid
    for key in ("reminderUrl", "extJson", "bizTag", "item", "extension", "data", "card"):
        value = obj.get(key)
        if isinstance(value, str):
            value = unquote(value)
            if key == "reminderUrl" and (
                linked := re.search(r"/item(?:\?|/)(?:id=)?([0-9]+)(?:[&#/?]|$)", value)
            ):
                return linked[1]
            match = re.search(r"(?:^|[?&;, ])(?:itemId|item_id)[:=]([\w-]+)", value, re.I)
            if match:
                return match[1]
        if value and (found := _item_id(_obj(value), depth + 1)):
            return found
    return None


def _parse_payload(payload: Mapping[str, Any]) -> ParsedPush | None:
    node = _obj(payload.get("1"))
    cid = node.get("2")
    detail = _obj(node.get("10"))
    if _pick(detail, "sessionType") not in ("", "0", "1"):
        return None
    raw = _obj(_obj(node.get("6")).get("3")).get("5")
    rich = _obj(raw)
    if isinstance(raw, str) and not rich:
        rich = _obj(_try_base64_json(raw))
    sender = _pick(detail, "senderUserId").split("@")[0]
    if not isinstance(cid, str) or not cid.split("@")[0] or not sender or sender in ("0", "system"):
        return None
    for part in (node, detail, rich):
        if (
            part.get("isSystem")
            or part.get("isReadReceipt")
            or _pick(part, "msgType", "messageType", "type").lower()
            in {"system", "notice", "read", "receipt", "readreceipt", "ack"}
        ):
            return None
    kind = _as_int(rich.get("contentType")) or _as_int(
        detail.get("contentType") or detail.get("reminderContentType")
    )
    text = _pick(rich, "text") or _pick(detail, "reminderContent")
    images = _extract_image_urls(payload)
    if kind not in (None, 1, 2, 101) or (not text and not images and kind != 2):
        return None
    mid = (
        _pick(node, "messageId", "msgId")
        or _pick(detail, "messageId", "msgId", "mid")
        or _pick(rich, "messageId", "msgId")
        or _pick(node, "1")
    )
    stamp = _as_int(node.get("5")) or _as_int(detail.get("timestamp")) or 0
    return ParsedPush(
        cid=cid.split("@")[0],
        sender_id=sender,
        nick=_pick(detail, "reminderTitle"),
        text=text,
        content_type=kind,
        message_id=mid or None,
        image_urls=images,
        item_id=_item_id(detail) or _item_id(rich) or _item_id(node),
        timestamp=stamp,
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
                        url = entry.get("url") or entry.get("picUrl") or entry.get("imageUrl")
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
        for key in ("text", "value", "price", "priceText"):
            inner = value.get(key)
            if isinstance(inner, str) and inner.strip():
                return inner.strip()
            if isinstance(inner, int | float) and not isinstance(inner, bool):
                return str(inner)
    if isinstance(value, int | float) and not isinstance(value, bool):
        return str(value)
    return ""


def _image_urls(item: Mapping[str, Any]) -> tuple[str, ...]:
    raw = (
        item.get("imageInfos")
        or item.get("imageInfoDOList")
        or item.get("images")
        or item.get("picUrls")
        or item.get("imageUrls")
        or [item.get("picUrl") or item.get("mainPicUrl")]
    )
    urls: list[str] = []
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, str) and entry:
                urls.append(entry)
            elif isinstance(entry, Mapping):
                url = entry.get("url") or entry.get("picUrl") or entry.get("imageUrl")
                if isinstance(url, str) and url:
                    urls.append(url)
    return tuple(urls)


def _attributes(item: Mapping[str, Any]) -> dict[str, str]:
    result: dict[str, str] = {}
    for key in ("cpvLabels", "propertyList", "itemProperties", "skuList"):
        entries = item.get(key)
        if isinstance(entries, Mapping):
            entries = [{"name": k, "value": v} for k, v in entries.items()]
        if not isinstance(entries, list):
            continue
        for entry in entries:
            obj = _obj(entry)
            name = _pick(
                obj,
                "propertyName",
                "propName",
                "name",
                "key",
                "label",
                "pidName",
                "propertyKey",
                "keyName",
            )
            value = _pick(
                obj,
                "propertyValue",
                "propertyValueName",
                "valueName",
                "propValue",
                "value",
                "text",
                "vidName",
            )
            if name and value:
                result[name] = value
            elif key == "cpvLabels" and (label := _pick(obj, "text", "label", "value")):
                result[f"属性 {len(result) + 1}"] = label
            elif key == "skuList" and (
                sku := _pick(obj, "skuName", "title", "name", "propertiesName")
            ):
                result[f"规格 {len(result) + 1}"] = sku
            elif isinstance(entry, str) and entry.strip():
                result[f"属性 {len(result) + 1}"] = entry.strip()
    return result


def map_item_payload(item_id: str, payload: Mapping[str, Any]) -> ItemInfo | None:
    data = _obj(payload.get("data"))
    item = _obj(data.get("itemDO")) or _obj(data.get("item")) or _obj(data.get("editDetail"))
    if not item and any(
        k in data for k in ("itemTextDTO", "itemPriceDTO", "imageInfoDOList", "itemProperties")
    ):
        item = data
    if not item:
        return None
    fields = {**item, **_obj(item.get("itemTextDTO")), **_obj(item.get("itemPriceDTO"))}
    for key in ("cpvLabels", "propertyList", "skuList", "imageInfos"):
        if key not in fields and key in data:
            fields[key] = data[key]
    return ItemInfo(
        item_id=item_id,
        title=_pick(fields, "title", "itemTitle"),
        description=_pick(fields, "desc", "description", "itemDesc"),
        price=_pick(fields, "soldPrice", "price", "itemPrice", "sellPrice", "priceText"),
        condition=_pick(fields, "condition", "stuffStatus"),
        attributes=_attributes(fields),
        image_urls=_image_urls(fields),
    )


def _merge_item(detail: ItemInfo, card: ItemInfo) -> ItemInfo:
    return ItemInfo(
        item_id=detail.item_id,
        title=detail.title or card.title,
        description=detail.description or card.description,
        price=detail.price or card.price,
        condition=detail.condition or card.condition,
        attributes={**card.attributes, **detail.attributes},
        image_urls=detail.image_urls or card.image_urls,
    )


def seller_cards(response: Mapping[str, Any]) -> list[ItemInfo]:
    cards = response.get("cardList", _obj(response.get("data")).get("cardList"))
    if not isinstance(cards, list):
        raise PyxianyuChannelError("无法识别商品列表")
    items: dict[str, ItemInfo] = {}
    for entry in cards[:100]:
        card = _obj(_obj(entry).get("cardData"))
        iid = _pick(card, "itemId", "id")
        if (
            not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", iid)
            or card.get("sold") is True
            or card.get("isSold") is True
            or card.get("isOnSale") is False
            or _pick(card, "itemStatus", "status").lower()
            in ("sold", "off_shelf", "offshelf", "已售出", "已下架")
        ):
            continue
        if item := map_item_payload(iid, {"data": {"item": card}}):
            items[iid] = item
    return list(items.values())


def bounded_items(apis: Any, user_id: str) -> Mapping[str, Any]:
    """SDK 的聚合方法没有页数参数，复制其分页器并限制下一页。"""
    from copy import copy

    if not hasattr(apis, "item_api"):
        return cast(Mapping[str, Any], apis.get_all_user_items(user_id))
    pager = copy(apis.item_api)

    def page(**kwargs: Any) -> Any:
        number = kwargs["page_number"]
        if number > 1:
            time.sleep(0.35)
        response = apis.get_user_items(**kwargs)
        if number >= 5:
            response["data"]["nextPage"] = False
        return response

    pager.get_user_items = page
    return cast(Mapping[str, Any], pager.get_all_user_items(user_id))


# --------------------------------------------------------------- 默认实现工厂
def _default_apis(cookies: Mapping[str, str], device_id: str) -> ApisLike:
    try:
        from pyxianyu import XianyuApis
    except ImportError as exc:  # 可选依赖未安装时给出可读报错
        raise PyxianyuChannelError("未安装 pyxianyu，请先执行 `uv sync --extra xianyu`") from exc
    return cast(ApisLike, XianyuApis(dict(cookies), device_id))


@dataclass(frozen=True, slots=True)
class HistoryMessage:
    message: InboundMessage
    from_seller: bool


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
        self._live_factory = live_factory
        self._apis_factory = apis_factory or _default_apis
        self._queue: asyncio.Queue[InboundMessage | None] = asyncio.Queue()
        self._conversations: dict[str, ConversationRef] = {}
        self._live: LiveLike | None = None
        self._apis: ApisLike | None = None
        self._ws: Any = None
        self._task: asyncio.Task[None] | None = None
        self._my_id: str = ""
        self._http_lock = asyncio.Lock()
        self._ready = asyncio.Event()
        self._raw = ""
        self.last_error: str | None = None
        self._undecodable_frames = 0
        self.connected = False

    # ------------------------------------------------------------ 生命周期
    async def connect(self) -> None:
        if self._task is not None:
            return
        self.last_error = None
        try:
            raw = self._secret_store.get(XIANYU_COOKIE_SECRET)
            if not raw:
                return
            cookies = parse_cookie_string(raw)
            validate_xianyu_cookies(cookies)
            self._my_id = cookies["unb"]
            self._raw = raw
            self._apis = self._apis_factory(cookies, device_id_for(cookies))
            limit_http_timeout(self._apis)
            self._live = (
                self._live_factory(cookie_string_for_pyxianyu(cookies), self._on_push)
                if self._live_factory
                else ManagedLive(self._apis, self._auth, self._on_push, self._mark_ready)
            )
        except Exception as exc:
            self.last_error = f"初始化失败，请检查登录态及依赖（{type(exc).__name__}）"
            return
        self._task = asyncio.create_task(self._run_live(), name="xianyu-live")

    @property
    def configured(self) -> bool:
        return self._task is not None

    async def wait_ready(self) -> None:
        await self._ready.wait()

    def _mark_ready(self, ws: Any) -> None:
        self._ws = ws
        self.connected = True
        self.last_error = None
        self._ready.set()

    async def _auth(self, method: str) -> Mapping[str, Any]:
        async with self._http_lock:
            apis = self._apis
            result: Mapping[str, Any] = await asyncio.to_thread(getattr(apis, method))
            if method == "get_token" and not _obj(result.get("data")).get("accessToken"):
                raise PyxianyuChannelError("登录态失效")
            merged = merge_session_cookies(parse_cookie_string(self._raw), apis)
            raw = cookie_string_for_pyxianyu(merged)
            if raw != self._raw and self._secret_store.get(XIANYU_COOKIE_SECRET) == self._raw:
                self._secret_store.set(XIANYU_COOKIE_SECRET, raw)
                self._raw = raw
            return result

    async def _run_live(self) -> None:
        live = self._live
        assert live is not None
        delay = 1
        while True:
            started = time.monotonic()
            try:
                await live.main()
                self.last_error = "连接已关闭，正在重试"
            except Exception as exc:
                if "FAIL_SYS_SESSION_EXPIRED" in str(exc):
                    self.last_error = "登录态已过期，请重新扫码"
                    delay = 60
                else:
                    self.last_error = f"连接失败，正在重试（{type(exc).__name__}）"
                logger.warning("闲鱼连接中断：%s", type(exc).__name__)
            finally:
                self._ready.clear()
                self.connected = False
                self._ws = None
            if time.monotonic() - started >= 60:
                delay = 1
            await asyncio.sleep(delay)
            delay = min(60, delay * 2)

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
        self._queue = asyncio.Queue()
        self._conversations.clear()
        self._apis = None
        self._my_id = self._raw = ""
        self.last_error = None
        self._ready.clear()

    def inbound(self) -> AsyncIterator[InboundMessage]:
        queue = self._queue

        async def _gen() -> AsyncIterator[InboundMessage]:
            while True:
                item = await queue.get()
                if item is None:
                    return
                yield item

        return _gen()

    # ------------------------------------------------------------ 收发
    async def _on_push(self, message: Any, websocket: Any) -> None:
        if not isinstance(message, Mapping):
            return
        self._mark_ready(websocket)
        for payload in _payloads(message):
            if payload is None:
                self._undecodable_frames += 1
                if (
                    self._undecodable_frames <= _UNDECODABLE_WARN_LIMIT
                    or self._undecodable_frames % 100 == 0
                ):
                    logger.warning("闲鱼推送帧无法解码（累计 %d 条）", self._undecodable_frames)
                continue
            parsed = _parse_payload(payload)
            if not parsed or parsed.sender_id == self._my_id:
                continue
            self._conversations[parsed.sender_id] = ConversationRef(cid=parsed.cid)
            self._queue.put_nowait(self._build_inbound(parsed))

    def _build_inbound(self, parsed: ParsedPush) -> InboundMessage:
        stamp = parsed.timestamp
        if 0 < stamp < 10**11:
            stamp *= 1000
        key = (parsed.cid, parsed.sender_id, stamp, parsed.text, parsed.image_urls)
        msg_id = parsed.message_id or "pyx-" + hashlib.sha256(json.dumps(key).encode()).hexdigest()
        received = datetime.now(UTC)
        if 10**12 <= stamp < 10**13:
            received = datetime.fromtimestamp(stamp / 1000, UTC)
        is_image = parsed.content_type == _CONTENT_TYPE_IMAGE or bool(parsed.image_urls)
        return InboundMessage(
            msg_id=msg_id,
            buyer_id=parsed.sender_id,
            buyer_nick=parsed.nick,
            item_id=parsed.item_id,
            received_at=received,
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
        apis = self._apis
        if apis is None:
            return None
        for method in ("get_item_info", "get_item_edit_detail"):
            if not hasattr(apis, method):
                continue
            try:
                async with self._http_lock:
                    payload = await asyncio.to_thread(getattr(apis, method), item_id)
                if item := map_item_payload(item_id, payload):
                    return item
            except Exception as exc:
                logger.warning("获取商品详情失败：%s", type(exc).__name__)
        return None

    async def list_seller_items(self) -> list[ItemInfo]:
        return [item async for item in self.iter_seller_items()]

    async def iter_seller_items(self) -> AsyncIterator[ItemInfo]:
        """逐件交给调用方保存，避免最后一件详情超时导致整批丢失。"""
        if self._apis is None:
            raise PyxianyuChannelError("请先登录")
        async with self._http_lock:
            response = await asyncio.to_thread(bounded_items, self._apis, self._my_id)
        for card in seller_cards(response):
            if not (
                card.title
                and card.description
                and card.price
                and card.image_urls
                and card.attributes
            ):
                await asyncio.sleep(0.35)
                detail = await self.get_item_info(card.item_id)
                if detail:
                    card = _merge_item(detail, card)
            yield card

    async def recent_history(
        self, *, on_page_error: Callable[[Exception], None] | None = None
    ) -> AsyncIterator[list[HistoryMessage]]:
        """历史 RPC 只在此迭代器返回，绝不写入实时入站队列。"""
        request = getattr(self._live, "request", None)
        if not self.connected or not callable(request):
            raise PyxianyuChannelError("连接尚未就绪")
        body = await request(LIST_CONVERSATIONS, [0, 20])
        rows = (
            body
            if isinstance(body, list)
            else next(
                (
                    _obj(body)[k]
                    for k in (
                        "conversationModels",
                        "conversations",
                        "conversationList",
                        "models",
                        "conversationModelList",
                        "userConversations",
                    )
                    if isinstance(_obj(body).get(k), list)
                ),
                None,
            )
        )
        if not isinstance(rows, list):
            raise PyxianyuChannelError("无法识别会话列表")
        seen: set[str] = set()
        for row in rows[:20]:
            obj = _obj(row)
            wrapper = (
                _obj(obj.get("singleChatUserConversation")) or _obj(obj.get("conversation")) or obj
            )
            last = _obj(_obj(wrapper.get("lastMessage")).get("message"))
            ext = _obj(last.get("extension"))
            if _pick(ext, "sessionType") not in ("", "0", "1"):
                continue
            conv = _obj(wrapper.get("singleChatConversation")) or wrapper
            cid = (
                _pick(conv, "cid", "conversationId") or _pick(wrapper, "cid") or _pick(last, "cid")
            ).split("@")[0]
            if not cid or cid in seen or _pick(conv, "conversationType") not in ("", "1"):
                continue
            seen.add(cid)
            await asyncio.sleep(0.2)
            try:
                page = await request(
                    LIST_MESSAGES,
                    [f"{cid}@goofish", False, 9007199254740991, HISTORY_MESSAGE_LIMIT, False],
                )
                page_data = _obj(page)
                if page_data.get("degradeFailover", 0) != 0:
                    raise HistoryPageError("会话记录已降级")
                # 平台的正常空页可能只包含分页信息。
                if (
                    "userMessageModels" not in page_data
                    and page_data.get("hasMore") == 0
                    and "nextCursor" in page_data
                ):
                    continue
                models = page_data.get("userMessageModels")
                if not isinstance(models, list):
                    raise HistoryPageError("无法识别会话记录")
            except (HistoryRequestError, TimeoutError, HistoryPageError) as exc:
                # 仅跳过当前会话独有的错误。鉴权失败、限流等必须终止整批请求。
                if on_page_error is None or (
                    isinstance(exc, HistoryRequestError) and exc.code not in (404, 410)
                ):
                    raise
                on_page_error(exc)
                continue
            parsed: list[ParsedPush] = []
            for model in reversed(models[:HISTORY_MESSAGE_LIMIT]):
                msg = _obj(_obj(model).get("message")) or _obj(model)
                if msg.get("cid") and _pick(msg, "cid").split("@")[0] != cid:
                    continue
                ext = {**_obj(msg.get("extension"))}
                for key in ("type", "msgType", "messageType", "isSystem", "isReadReceipt"):
                    if key in msg:
                        ext.setdefault(key, msg[key])
                if not ext.get("senderUserId"):
                    ext["senderUserId"] = (
                        msg.get("senderUserId")
                        or msg.get("senderId")
                        or _obj(msg.get("sender")).get("uid")
                    )
                custom = _obj(_obj(msg.get("content")).get("custom"))
                node = {
                    "2": cid,
                    "10": ext,
                    "6": {"3": {"5": custom.get("data") or msg.get("content")}},
                    "1": _pick(msg, "messageId", "msgId", "id")
                    or _pick(_obj(model), "messageId", "msgId"),
                    "5": _pick(msg, "createAt", "createdAt", "timestamp", "sendTime", "createTime"),
                }
                if push := _parse_payload({"1": node}):
                    parsed.append(push)
            peers = {p.sender_id for p in parsed if p.sender_id != self._my_id}
            for key in ("pairFirst", "pairSecond", "otherUserId", "buyerId"):
                peer = (_pick(_obj(conv.get(key)), "uid") or _pick(conv, key)).split("@")[0]
                if peer and peer != self._my_id:
                    peers.add(peer)
            if len(peers) != 1 or not parsed:
                continue
            buyer = peers.pop()
            if buyer in ("system", "0"):
                continue
            nick = next((p.nick for p in reversed(parsed) if p.sender_id == buyer and p.nick), "")
            self._conversations.setdefault(buyer, ConversationRef(cid=cid))
            yield [
                HistoryMessage(
                    replace(
                        self._build_inbound(p),
                        buyer_id=buyer,
                        buyer_nick=nick,
                        item_id=p.item_id or _item_id(conv),
                    ),
                    p.sender_id == self._my_id,
                )
                for p in parsed
            ]
