"""真实通道适配层测试：只验证解析/映射/装配，不联网。

pyxianyu 的登录、WebSocket、商品详情都用假对象替代；
真实字段结构由 `scripts/xianyu_probe.py` 在用户账号上校准。
"""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import Mapping
from typing import Any

import pytest

from xianyu.credentials import XIANYU_COOKIE_SECRET, InMemorySecretStore
from xianyu.protocol import InboundMessage
from xianyu.pyxianyu_channel import (
    PyxianyuChannel,
    PyxianyuChannelError,
    decode_push,
    map_item_payload,
)

COOKIE = "unb=123456; _m_h5_tk=abcdef012345_1700000000000; cookie2=xyz"


def push(
    *,
    text: str = "在吗",
    sender: str = "buyer-1",
    cid: str = "conv-1",
    nick: str = "小明",
    mid: str = "m-1",
    content_type: int = 1,
    wrapped: bool = True,
) -> Mapping[str, Any]:
    inner: dict[str, Any] = {
        "1": {
            "2": f"{cid}@goofish",
            "10": {
                "senderUserId": sender,
                "reminderTitle": nick,
                "reminderContent": text,
                "messageId": mid,
                "contentType": content_type,
            },
        }
    }
    if not wrapped:
        return inner
    return {
        "headers": {"mid": "x"},
        "body": {"syncPushPackage": {"data": [{"data": json.dumps(inner, ensure_ascii=False)}]}},
    }


class FakeApis:
    def __init__(self, payload: Mapping[str, Any] | None = None) -> None:
        self.payload: Mapping[str, Any] = payload if payload is not None else {}
        self.calls: list[str] = []

    def get_item_info(self, item_id: str) -> Mapping[str, Any]:
        self.calls.append(item_id)
        return self.payload


class FakeLive:
    def __init__(self, on_push: Any) -> None:
        self._on_push = on_push
        self.sent: list[tuple[str, str, Mapping[str, Any]]] = []
        self.started = asyncio.Event()

    async def main(self) -> None:
        self.started.set()
        await asyncio.Event().wait()  # 一直挂起，直到被 cancel

    async def send_msg(self, ws: Any, cid: str, toid: str, message: Mapping[str, Any]) -> None:
        self.sent.append((cid, toid, message))

    async def push(self, message: Mapping[str, Any]) -> None:
        await self._on_push(message, object())


def build_channel(
    *, apis_payload: Mapping[str, Any] | None = None, cookie: str = COOKIE
) -> tuple[PyxianyuChannel, FakeLive, FakeApis]:
    store = InMemorySecretStore({XIANYU_COOKIE_SECRET: cookie}) if cookie else InMemorySecretStore()
    live = FakeLive(on_push=lambda m, ws: None)
    apis = FakeApis(apis_payload)
    channel = PyxianyuChannel(
        secret_store=store,
        live_factory=lambda cookies_str, on_push: live,
        apis_factory=lambda cookies, device_id: apis,
    )
    live._on_push = channel._on_push  # type: ignore[attr-defined]
    return channel, live, apis


# ------------------------------------------------------------------ 解析
def test_decode_push_text() -> None:
    parsed = decode_push(push())

    assert parsed is not None
    assert parsed.cid == "conv-1"
    assert parsed.sender_id == "buyer-1"
    assert parsed.nick == "小明"
    assert parsed.text == "在吗"
    assert parsed.content_type == 1
    assert parsed.message_id == "m-1"


def test_decode_push_accepts_unwrapped_payload() -> None:
    parsed = decode_push(push(wrapped=False))
    assert parsed is not None
    assert parsed.sender_id == "buyer-1"


def encrypted_push(
    *, text: str = "在吗", sender: str = "buyer-1", cid: str = "conv-1"
) -> Mapping[str, Any]:
    """真实推送形态：base64 + msgpack 的加密帧（pyxianyu.decrypt 解）。"""
    msgpack = pytest.importorskip("msgpack")
    inner = {
        "1": {
            "2": f"{cid}@goofish",
            "10": {
                "senderUserId": sender,
                "reminderTitle": "小明",
                "reminderContent": text,
                "reminderContentType": 1,
            },
        }
    }
    blob = base64.b64encode(msgpack.dumps(inner)).decode("ascii")
    return {"headers": {"mid": "x"}, "body": {"syncPushPackage": {"data": [{"data": blob}]}}}


def test_decode_push_handles_encrypted_payload() -> None:
    """回归：真实推送是加密帧，只解 JSON 会让所有买家消息被静默丢弃。"""
    parsed = decode_push(encrypted_push(text="在吗"))

    assert parsed is not None
    assert parsed.cid == "conv-1"
    assert parsed.sender_id == "buyer-1"
    assert parsed.text == "在吗"
    assert parsed.content_type == 1


@pytest.mark.parametrize(
    "message",
    [
        {"body": {"syncPushPackage": {"data": [{"data": "!!!不是 JSON 也不是 base64!!!"}]}}},
        {"body": {"syncPushPackage": {"data": [{"data": ""}]}}},
    ],
)
def test_decode_push_rejects_undecodable_inner_payload(message: Mapping[str, Any]) -> None:
    assert decode_push(message) is None


@pytest.mark.parametrize(
    "message",
    [
        {},
        {"body": {}},
        {"1": {}},
        {"1": {"2": "conv@goofish", "10": {}}},  # 缺 senderUserId
        {"1": {"2": 123, "10": {"senderUserId": "u"}}},  # cid 类型不对
    ],
)
def test_decode_push_rejects_unknown_shapes(message: Mapping[str, Any]) -> None:
    assert decode_push(message) is None


def test_image_push_marks_attachment() -> None:
    parsed = decode_push(push(text="", content_type=2))
    assert parsed is not None
    assert parsed.content_type == 2


# ------------------------------------------------------------------ 商品映射
def test_map_item_payload_basic_fields() -> None:
    payload = {
        "data": {
            "item": {
                "title": "手工皮具钱包",
                "desc": "头层牛皮，可定制刻字",
                "soldPrice": "168.00",
                "condition": "全新",
                "images": ["https://img.example/1.jpg", {"url": "https://img.example/2.jpg"}],
            }
        }
    }

    item = map_item_payload("item-1", payload)

    assert item is not None
    assert item.item_id == "item-1"
    assert item.title == "手工皮具钱包"
    assert item.description == "头层牛皮，可定制刻字"
    assert item.price == "168.00"
    assert item.condition == "全新"
    assert item.image_urls == ("https://img.example/1.jpg", "https://img.example/2.jpg")
    assert item.attributes == {}  # 不猜属性


@pytest.mark.parametrize("payload", [{}, {"data": {}}, {"data": {"item": None}}, {"ret": []}])
def test_map_item_payload_returns_none_without_item(payload: Mapping[str, Any]) -> None:
    assert map_item_payload("item-1", payload) is None


# ------------------------------------------------------------------ 通道
async def test_connect_without_cookie_raises_actionable_error() -> None:
    channel, _, _ = build_channel(cookie="")

    with pytest.raises(PyxianyuChannelError, match="xianyu_login"):
        await channel.connect()


async def test_push_produces_inbound_message() -> None:
    channel, live, _ = build_channel()
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)
    stream = channel.inbound()

    await live.push(push(text="这个能定制吗", mid="m-42"))
    inbound = await asyncio.wait_for(stream.__anext__(), 1.0)

    assert inbound.msg_id == "m-42"
    assert inbound.buyer_id == "buyer-1"
    assert inbound.buyer_nick == "小明"
    assert inbound.text == "这个能定制吗"
    assert inbound.wants_customization is True
    await channel.close()


async def test_image_push_triggers_customization_intent() -> None:
    channel, live, _ = build_channel()
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)
    stream = channel.inbound()

    await live.push(push(text="", content_type=2, mid="m-img"))
    inbound = await asyncio.wait_for(stream.__anext__(), 1.0)

    assert inbound.has_attachment is True
    assert inbound.wants_customization is True
    await channel.close()


async def test_encrypted_push_produces_inbound_message() -> None:
    """真实账号收到的推送是加密帧：通道层必须能把它变成入站消息。"""
    channel, live, _ = build_channel()
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)
    stream = channel.inbound()

    await live.push(encrypted_push(text="这个能便宜点吗"))
    inbound = await asyncio.wait_for(stream.__anext__(), 1.0)

    assert inbound.buyer_id == "buyer-1"
    assert inbound.buyer_nick == "小明"
    assert inbound.text == "这个能便宜点吗"
    await channel.close()


async def test_undecodable_frame_is_skipped_with_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    channel, live, _ = build_channel()
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)
    stream = channel.inbound()

    with caplog.at_level("WARNING"):
        await live.push({"body": {"syncPushPackage": {"data": [{"data": "broken"}]}}})
    await live.push(push(sender="buyer-9", mid="m-ok"))
    inbound = await asyncio.wait_for(stream.__anext__(), 1.0)

    assert inbound.buyer_id == "buyer-9"
    assert any("无法解码" in record.getMessage() for record in caplog.records)
    await channel.close()


async def test_own_messages_are_ignored() -> None:
    channel, live, _ = build_channel()
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)
    stream = channel.inbound()

    await live.push(push(sender="123456", mid="m-self"))  # 与 unb 相同 = 自己发的
    await live.push(push(sender="buyer-9", mid="m-buyer"))

    inbound = await asyncio.wait_for(stream.__anext__(), 1.0)
    assert inbound.buyer_id == "buyer-9"
    await channel.close()


async def test_send_reply_uses_conversation_cid() -> None:
    channel, live, _ = build_channel()
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)
    stream = channel.inbound()

    await live.push(push(mid="m-a"))
    inbound = await asyncio.wait_for(stream.__anext__(), 1.0)
    remote_id = await channel.send_reply(inbound, "在的，稍等")

    assert remote_id.startswith("pyxianyu-")
    assert live.sent == [
        ("conv-1", "buyer-1", {"type": "text", "text": "在的，稍等"}),
    ]
    await channel.close()


async def test_send_reply_without_conversation_raises() -> None:
    channel, live, _ = build_channel()
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)
    await live.push(push(mid="m-b", sender="buyer-1"))  # 只登记了 buyer-1

    stranger = InboundMessage(
        msg_id="x-1", buyer_id="buyer-unknown", buyer_nick="陌生人", text="在吗"
    )
    with pytest.raises(PyxianyuChannelError, match="会话记录"):
        await channel.send_reply(stranger, "还能发吗")

    await channel.close()


async def test_send_reply_after_close_raises() -> None:
    channel, live, _ = build_channel()
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)
    stream = channel.inbound()
    await live.push(push(mid="m-c"))
    inbound = await asyncio.wait_for(stream.__anext__(), 1.0)
    await channel.close()

    with pytest.raises(PyxianyuChannelError, match="WebSocket"):
        await channel.send_reply(inbound, "关掉了还能发吗")


async def test_send_to_uses_known_conversation() -> None:
    """QQ 群 /reply 代发：只要收到过该买家消息，就能按 buyer_id 主动发送。"""
    channel, live, _ = build_channel()
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)
    stream = channel.inbound()
    await live.push(push(mid="m-e"))
    await asyncio.wait_for(stream.__anext__(), 1.0)

    remote_id = await channel.send_to("buyer-1", "群里代发的内容")

    assert remote_id.startswith("pyxianyu-")
    assert live.sent == [("conv-1", "buyer-1", {"type": "text", "text": "群里代发的内容"})]
    await channel.close()


async def test_send_image_to_uses_known_conversation() -> None:
    """copysend 转发群图片：按 buyer_id + 图片 URL 发图片消息（宽高可选）。"""
    channel, live, _ = build_channel()
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)
    stream = channel.inbound()
    await live.push(push(mid="m-img"))
    await asyncio.wait_for(stream.__anext__(), 1.0)

    remote_id = await channel.send_image_to(
        "buyer-1", "https://cdn.example.com/a.png", width=800, height=600
    )

    assert remote_id.startswith("pyxianyu-")
    assert live.sent == [
        (
            "conv-1",
            "buyer-1",
            {
                "type": "image",
                "image_url": "https://cdn.example.com/a.png",
                "width": 800,
                "height": 600,
            },
        )
    ]
    await channel.close()


async def test_send_image_to_rejects_empty_url() -> None:
    channel, live, _ = build_channel()
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)

    with pytest.raises(PyxianyuChannelError, match="图片 URL 为空"):
        await channel.send_image_to("buyer-1", "   ")

    await channel.close()


async def test_send_to_unknown_buyer_raises() -> None:
    channel, live, _ = build_channel()
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)
    stream = channel.inbound()
    await live.push(push(mid="m-f"))  # 只登记 buyer-1，连接已就绪
    await asyncio.wait_for(stream.__anext__(), 1.0)

    with pytest.raises(PyxianyuChannelError, match="会话记录"):
        await channel.send_to("buyer-unknown", "没有会话不能猜")

    await channel.close()


async def test_get_item_info_maps_payload() -> None:
    payload = {"data": {"item": {"title": "钱包", "soldPrice": "99", "desc": "牛皮"}}}
    channel, live, apis = build_channel(apis_payload=payload)
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)

    item = await channel.get_item_info("item-7")

    assert item is not None
    assert item.title == "钱包"
    assert item.price == "99"
    assert apis.calls == ["item-7"]
    await channel.close()


async def test_get_item_info_returns_none_on_channel_error() -> None:
    class BrokenApis:
        def get_item_info(self, item_id: str) -> Mapping[str, Any]:
            raise RuntimeError("接口炸了")

    channel, live, _ = build_channel()
    channel._apis = BrokenApis()  # type: ignore[assignment]
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)

    assert await channel.get_item_info("item-8") is None
    await channel.close()


# ------------------------------------------------------------------ 图片推送解析
def _image_push(*, image: object, text: str = "", content_type: int = 2) -> Mapping[str, Any]:
    inner: dict[str, Any] = {
        "1": {
            "2": "conv-1@goofish",
            "10": {
                "senderUserId": "buyer-1",
                "reminderTitle": "小明",
                "reminderContent": text,
                "messageId": "m-img-1",
                "contentType": content_type,
                "image": image,
            },
        }
    }
    return inner


def test_decode_push_extracts_image_urls_from_image_container() -> None:
    payload = _image_push(
        image={
            "pics": [
                {"url": "https://img.alicdn.com/a.jpg", "width": 800, "height": 600},
                {"url": "https://img.alicdn.com/b.png"},
            ]
        }
    )

    parsed = decode_push(payload)

    assert parsed is not None
    assert parsed.content_type == 2
    assert parsed.image_urls == (
        "https://img.alicdn.com/a.jpg",
        "https://img.alicdn.com/b.png",
    )


def test_decode_push_extracts_image_urls_from_base64_custom_data() -> None:
    import base64 as _b64

    raw = json.dumps(
        {
            "contentType": 2,
            "image": {"pics": [{"url": "https://img.alicdn.com/c.jpg", "width": 10, "height": 10}]},
        }
    ).encode("utf-8")
    encoded = _b64.b64encode(raw).decode("ascii")
    payload = _image_push(image={"custom": {"data": encoded}})

    parsed = decode_push(payload)

    assert parsed is not None
    assert parsed.image_urls == ("https://img.alicdn.com/c.jpg",)


def test_decode_push_text_message_has_no_image_urls() -> None:
    parsed = decode_push(push(text="在吗"))

    assert parsed is not None
    assert parsed.image_urls == ()


def test_decode_push_ignores_plain_links_outside_image_containers() -> None:
    payload = push(text="看这个 https://example.com/not-an-image")
    parsed = decode_push(payload)

    assert parsed is not None
    assert parsed.image_urls == ()


async def test_inbound_carries_image_urls_and_marks_attachment() -> None:
    channel, live, _ = build_channel()
    await channel.connect()
    await asyncio.wait_for(live.started.wait(), 1.0)
    stream = channel.inbound()
    await live.push(
        _image_push(
            image={"pics": [{"url": "https://img.alicdn.com/d.jpg", "width": 1, "height": 1}]}
        )
    )

    inbound = await asyncio.wait_for(stream.__anext__(), 1.0)

    assert inbound.image_urls == ("https://img.alicdn.com/d.jpg",)
    assert inbound.has_attachment is True
    assert inbound.wants_customization is True
    await channel.close()
