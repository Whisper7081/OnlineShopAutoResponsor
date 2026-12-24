"""通道回归。仅合成消息与进程内假 SDK，绝不访问真实闲鱼账号。"""

import asyncio
import base64
import json
import socket
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from astrbot_plugin_xianyu_shop import _xianyu_worker as worker
from astrbot_plugin_xianyu_shop import transport
from astrbot_plugin_xianyu_shop.transport import (
    Incoming,
    MockTransport,
    TransportError,
    XianyuTransport,
)


def packet(cid="chat", buyer="customer", text="你好", **meta):
    return {
        "1": {
            "2": cid + "@goofish",
            "10": {
                "reminderContent": text,
                "senderUserId": buyer,
                **meta,
            },
        }
    }


def batch(*values):
    return {"body": {"syncPushPackage": {"data": [{"data": v} for v in values]}}}


def test_batch_keeps_order_filters_self_and_extracts_images():
    decoder = worker.Decoder("seller")
    image = "https://example.invalid/pic.jpg"
    content = json.dumps({"image": {"pics": [{"url": image}, image]}})
    photo = packet("b", text="", contentType=2)
    photo["1"]["custom"] = {"data": base64.b64encode(content.encode()).decode()}
    items = list(
        decoder.decode(
            batch(
                json.dumps(packet("a", itemId=17, msgId=42)),
                "bad",
                {},
                packet(buyer="seller"),
                photo,
            )
        )
    )
    assert [(i["conversation_id"], i["text"]) for i in items] == [("a", "你好"), ("b", "")]
    assert (items[0]["item_id"], items[0]["msg_id"]) == ("17", "42")
    assert items[1]["images"] == [image]
    assert next(decoder.decode(packet(text="", contentType=2)))["text"] == "[图片]"


def test_base64_json_payload_is_decoded():
    encoded = base64.b64encode(json.dumps(packet(text="你好")).encode("utf-8")).decode("ascii")
    item = next(worker.Decoder("seller").decode(batch(encoded)))
    assert (item["conversation_id"], item["buyer_id"], item["text"]) == (
        "chat",
        "customer",
        "你好",
    )


def test_websocket_resolution_prefers_ipv4():
    infos = [
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", 443, 0, 0)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
    ]
    ordered = worker._sort_ipv4_first(worker._WEBSOCKET_HOST, infos)
    assert [item[0] for item in ordered] == [socket.AF_INET, socket.AF_INET6]
    assert worker._sort_ipv4_first("example.invalid", infos) == infos


def test_missing_ids_use_bounded_dedup_window(monkeypatch):
    decoder = worker.Decoder("seller")
    times = iter([1, 2, 63])
    monkeypatch.setattr(worker, "time", SimpleNamespace(monotonic=lambda: next(times)))
    ids = [next(decoder.decode(packet()))["msg_id"] for _ in range(3)]
    assert ids[0] == ids[1] != ids[2]
    stamp = packet(sendTime=123)
    assert next(decoder.decode(stamp)) == next(worker.Decoder("seller").decode(stamp))


def test_messagepack_when_sdk_available():
    pytest.importorskip("pyxianyu")
    msgpack = pytest.importorskip("msgpack")
    raw = base64.b64encode(msgpack.packb(packet(messageId=101), use_bin_type=True)).decode()
    assert next(worker.Decoder("seller").decode(batch(raw)))["msg_id"] == "101"


@pytest.mark.asyncio
async def test_channel_uses_exact_route_and_never_retries_ambiguous_write(monkeypatch):
    live = SimpleNamespace(send_msg=AsyncMock(), http_lock=asyncio.Lock())
    live.xianyu = SimpleNamespace(
        get_item_info=Mock(
            return_value={
                "data": {"item": {"title": "测试", "desc": "描述", "price": {"value": 12.5}}}
            }
        )
    )
    monkeypatch.setattr(worker, "_make_live", lambda *args: live)
    channel = worker.Channel("Cookie: unb=seller;_m_h5_tk=fixture")
    ws = object()
    await channel.on_push(batch(packet("a"), packet("b")), ws)
    await channel.send("a", "customer", "答复")
    live.send_msg.assert_awaited_once_with(ws, "a", "customer", {"type": "text", "text": "答复"})
    with pytest.raises(RuntimeError):
        await channel.send("a", "other", "错配")
    live.send_msg.side_effect = TimeoutError()
    with pytest.raises(TimeoutError):
        await channel.send("a", "customer", "超时")
    assert live.send_msg.await_count == 2
    assert await channel.item("item") == {"title": "测试", "description": "描述", "price": "12.5"}


@pytest.mark.asyncio
async def test_sdk_registration_forces_tls_without_network(monkeypatch):
    sdk = pytest.importorskip("pyxianyu")
    requests = pytest.importorskip("requests")
    request = Mock()
    monkeypatch.setattr(requests.Session, "request", request)
    live = worker._make_live({"unb": "seller", "_m_h5_tk": "fixture"}, AsyncMock())
    live.xianyu.session.request("POST", "https://example.invalid/", verify=False)
    assert request.call_args.kwargs == {
        "verify": True,
        "timeout": (5, 10),
        "allow_redirects": False,
    }
    monkeypatch.setattr(sdk.XianyuApis, "get_token", lambda _: {"data": {"accessToken": "fixture"}})
    ws = AsyncMock()
    await live.init(ws)
    assert [json.loads(c.args[0])["lwp"] for c in ws.send.await_args_list] == [
        "/reg",
        "/r/SyncStatus/ackDiff",
    ]
    live.xianyu.session.close()


@pytest.mark.asyncio
async def test_mock_can_stop_and_reconnect():
    mock = MockTransport()
    event = Incoming("customer", "chat", "m", "示例")
    await mock.connect()
    await mock.inject(event)
    stream = mock.inbound()
    assert await anext(stream) == event
    await mock.send("chat", "customer", "答复")
    assert mock.sent == [("chat", "customer", "答复")]
    await mock.close()
    assert await anext(stream, None) is None
    with pytest.raises(TransportError):
        await mock.send("chat", "customer", "答复")
    await mock.connect()
    await mock.inject(event)
    assert await anext(mock.inbound()) == event
    await mock.close()


@pytest.mark.asyncio
async def test_invalid_login_does_not_leak_to_host(monkeypatch):
    monkeypatch.setenv("XIANYU_PYTHON", sys.executable)
    token = "invalid-session-fixture"
    client = XianyuTransport(token)
    with pytest.raises(TransportError) as exc:
        await client.connect()
    assert token not in str(exc.value)
    assert token not in repr(client)
    assert client._proc is None


@pytest.mark.asyncio
async def test_real_pipe_with_synthetic_sdk(tmp_path, monkeypatch):
    # 运行插件自己的管道循环，在子进程内替换 SDK，完全不建立网络连接。
    fake = tmp_path / "test_worker.py"
    fake.write_text(
        f"worker_path = {str(transport._WORKER)!r}\n"
        + """
import asyncio, os, runpy, sys
from types import SimpleNamespace

assert "FAKE_MODEL_SECRET" not in os.environ
assert "fixture" not in repr(sys.argv)
module = runpy.run_path(worker_path)
class Fake:
    def __init__(self, cookies, receive):
        self.receive = receive
        self.http_lock = asyncio.Lock()
        self.xianyu = SimpleNamespace(session=SimpleNamespace(close=lambda: None),
            get_item_info=lambda _: {"data":{"item":{"title":"模拟商品"}}})
    async def main(self):
        await self.receive({"1":{"2":"chat", "10":{
            "senderUserId":"customer","reminderContent":"你好","messageId":"42"}}}, self)
        await asyncio.Event().wait()
    async def send_msg(self, ws, cid, buyer, data):
        if data["text"] != "答复":
            raise ValueError("invalid-output-fixture")
module["Channel"].__init__.__globals__["_make_live"] = Fake
asyncio.run(module["_serve"]())
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(transport, "_WORKER", fake)
    monkeypatch.setenv("XIANYU_PYTHON", sys.executable)
    monkeypatch.setenv("FAKE_MODEL_SECRET", "fixture")
    client = XianyuTransport("unb=seller; _m_h5_tk=fixture")
    await client.connect()
    try:
        stream = client.inbound()
        assert await asyncio.wait_for(anext(stream), 5) == Incoming(
            "customer", "chat", "42", "你好"
        )
        waiter = asyncio.create_task(anext(stream, None))
        assert (await client.item_info("1"))["title"] == "模拟商品"
        await client.send("chat", "customer", "答复")
        with pytest.raises(TransportError) as exc:
            await client.send("chat", "customer", "异常")
        assert "fixture" not in str(exc.value)
        assert not waiter.done()
    finally:
        await client.close()
    assert await asyncio.wait_for(waiter, 2) is None
