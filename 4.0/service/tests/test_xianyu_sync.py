"""离线覆盖真实通道的接入、只读回填与重连边界。"""

from __future__ import annotations

import asyncio
import base64
import json
import sys
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent.context import SessionContextProvider
from config import Settings
from core.audit import InMemoryAuditLog
from items_kb import ItemKnowledgeStore
from learning.models import BuyerOrderRecord, BuyerProfile
from learning.recorder import LearningRecorder
from learning.store import LearningStore
from main import create_app
from scripts.xianyu_probe import shape
from session.store import InMemorySessionStore
from tests.conftest import TEST_API_TOKEN
from tests.fakes import FakeLLM
from tests.test_pyxianyu_channel import COOKIE, FakeApis, FakeLive, build_channel, push
from xianyu.credentials import XIANYU_COOKIE_SECRET, InMemorySecretStore
from xianyu.live import LIST_CONVERSATIONS, LIST_MESSAGES, HistoryRequestError, HistoryTimeout
from xianyu.login_service import login_with_cookie
from xianyu.protocol import ItemInfo
from xianyu.pyxianyu_channel import (
    HistoryPageError,
    PyxianyuChannel,
    bounded_items,
    map_item_payload,
)
from xianyu_sync import XianyuSync


def test_details() -> None:
    data = {
        "itemDO": {
            "imageInfos": [{"url": "image"}],
            "cpvLabels": [{"name": "颜色", "value": "黑"}],
            "propertyList": [{"propertyName": "材质", "propertyValue": "木"}],
            "skuList": [{"skuName": "小号"}],
        }
    }
    item = map_item_payload("i", {"data": data})
    assert item and item.price == "" and item.image_urls == ("image",)
    assert set(item.attributes.values()) == {"黑", "木", "小号"}
    edited = map_item_payload(
        "i",
        {
            "data": {
                "editDetail": {
                    "itemTextDTO": {"title": "木盒", "desc": "内容"},
                    "itemPriceDTO": {"price": 0},
                    "imageInfoDOList": [{"url": "img"}],
                    "itemProperties": {"尺寸": "小"},
                }
            }
        },
    )
    assert (
        edited and edited.title == "木盒" and edited.price == "0" and edited.description == "内容"
    )
    assert edited.attributes == {"尺寸": "小"} and edited.image_urls == ("img",)


def test_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("pyxianyu")
    from pyxianyu import XianyuApis

    api = XianyuApis({}, "device")
    monkeypatch.setattr(api, "get_user_items", lambda **kw: {"data": {"nextPage": True}})
    monkeypatch.setattr("xianyu.pyxianyu_channel.time.sleep", lambda _: None)
    assert bounded_items(api, "test")["pageCount"] == 5


async def test_login_merges_rotated_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    api = SimpleNamespace(session=SimpleNamespace(cookies={}), get_token=lambda: {})

    def token() -> dict[str, Any]:
        api.session.cookies["_m_h5_tk"] = "updated"
        return {"data": {"accessToken": "ok"}}

    api.get_token = token
    monkeypatch.setitem(sys.modules, "pyxianyu", SimpleNamespace(XianyuApis=lambda *_: api))
    store = InMemorySecretStore()
    assert (await login_with_cookie(COOKIE, store=store)).ok
    assert "_m_h5_tk=updated" in (store.get(XIANYU_COOKIE_SECRET) or "")
    assert "updated" not in str(shape({"headers": api.session.cookies}))


async def test_batch_rich_and_reopen() -> None:
    channel, live, _ = build_channel()
    await channel.connect()
    old = channel.inbound()
    await channel.close()
    await channel.connect()
    with pytest.raises(StopAsyncIteration):
        await anext(old)
    rich = base64.b64encode(
        json.dumps({"text": {"text": "完整文本"}, "itemId": "i1"}).encode()
    ).decode()
    node = {
        "1": 77,
        "2": "c",
        "6": {"3": {"5": rich}},
        "10": {"senderUserId": "b", "reminderContent": "简短"},
    }
    rejected = {"1": {**node, "isReadReceipt": True}}
    second = {
        "1": {
            "2": "c",
            "10": {
                "senderUserId": "b",
                "extJson": json.dumps({"bizTag": "itemId=i2"}),
                "reminderContent": "第二条",
            },
        }
    }
    rows = [{"data": entry} for entry in [rejected, {"1": node}, second]]
    await live.push({"body": {"syncPushPackage": {"data": rows}}})
    stream = channel.inbound()
    first = await asyncio.wait_for(anext(stream), 1)
    assert (first.text, first.item_id, first.msg_id) == ("完整文本", "i1", "77")
    assert (await asyncio.wait_for(anext(stream), 1)).item_id == "i2"
    await channel.close()


class HistoryLive(FakeLive):
    def __init__(self, on_push: Any) -> None:
        super().__init__(on_push)
        self.sent_event = asyncio.Event()

    async def send_msg(self, *args: Any) -> None:
        await super().send_msg(*args)
        self.sent_event.set()

    async def request(self, path: str, body: list[Any]) -> Any:
        if path == "/r/Conversation/listNewest":
            assert body == [0, 20]
            return [
                {"singleChatUserConversation": {"singleChatConversation": {"cid": "empty"}}},
                {
                    "singleChatUserConversation": {
                        "singleChatConversation": {"cid": "notice@goofish"},
                        "lastMessage": {"message": {"extension": {"sessionType": "32"}}},
                    }
                },
                {
                    "singleChatUserConversation": {
                        "singleChatConversation": {
                            "cid": "chat@goofish",
                            "pairFirst": {"uid": "buyer-1"},
                            "pairSecond": {"uid": "123456"},
                        }
                    }
                },
            ]
        assert path == "/r/MessageManager/listUserMessages"
        assert body[3] == 60
        if body[0] == "empty@goofish":
            return {"hasMore": 0, "nextCursor": 0, "degradeFailover": 0}
        assert body[0] == "chat@goofish"
        return {
            "userMessageModels": [
                {
                    "message": {
                        "messageId": mid,
                        "extension": {
                            "senderUserId": sender,
                            "reminderTitle": "昵称",
                            "reminderContent": "历史消息",
                        },
                    }
                }
                for mid, sender in [("sent", "123456"), ("before", "buyer-1")]
            ]
        }


@pytest.mark.parametrize(
    ("page", "error", "reason"),
    [
        ({}, HistoryPageError, "响应格式无法识别"),
        (
            {"hasMore": 0, "nextCursor": 0, "degradeFailover": 1},
            HistoryPageError,
            "响应格式无法识别",
        ),
        ({"hasMore": 1, "nextCursor": 2}, HistoryPageError, "响应格式无法识别"),
        (HistoryTimeout(LIST_MESSAGES), HistoryTimeout, "请求超时"),
        (HistoryRequestError(LIST_MESSAGES, 403), HistoryRequestError, "平台返回 403"),
        (HistoryRequestError(LIST_MESSAGES, "untrusted"), HistoryRequestError, "平台拒绝请求"),
    ],
)
async def test_history_errors_are_safe(
    monkeypatch: pytest.MonkeyPatch, page: Any, error: type[Exception], reason: str
) -> None:
    channel, live, _ = build_channel()

    async def request(path: str, body: list[Any]) -> Any:
        if path == LIST_CONVERSATIONS:
            return [{"cid": "empty"}]
        assert path == LIST_MESSAGES
        if isinstance(page, Exception):
            raise page
        return page

    monkeypatch.setattr(live, "request", request, raising=False)
    audit = InMemoryAuditLog()
    unused: Any = None
    sync = XianyuSync(channel, unused, unused, unused, audit)
    await channel.connect()
    try:
        channel._mark_ready(object())
        with pytest.raises(error):
            await sync.run("conversations")
        assert audit.entries[-1].result == "error"
        assert audit.entries[-1].summary == f"同步 0 条（历史消息：{reason}）"
        assert not live.sent
    finally:
        await channel.close()


class SellerApis(FakeApis):
    def get_all_user_items(self, user_id: str) -> dict[str, Any]:
        assert user_id == "123456"
        return {"cardList": [{"cardData": {"itemId": "box", "title": "木盒"}}]}


def test_login_sync_and_worker(settings_factory: Callable[..., Settings], tmp_path: Path) -> None:
    store = InMemorySecretStore()
    llm = FakeLLM(["在的"])
    live = HistoryLive(None)
    channel = PyxianyuChannel(
        secret_store=store,
        live_factory=lambda *_: live,
        apis_factory=lambda *_: SellerApis({"data": {"itemDO": {"price": "5"}}}),
    )
    live._on_push = channel._on_push
    app = create_app(
        settings=settings_factory(xianyu_backend="pyxianyu", items_data_dir=tmp_path / "kb"),
        channel=channel,
        llm=llm,
        secret_store=store,
        xianyu_validator=lambda _: "123456",
    )
    with TestClient(app) as client:
        invalid = client.post("/api/xianyu/login", json={"cookie": [COOKIE]})
        assert invalid.status_code == 422 and COOKIE not in invalid.text
        assert not client.get("/api/xianyu/status").json()["connected"]
        assert client.post("/api/items/sync-all").status_code == 409
        for _ in range(2):
            assert client.post("/api/xianyu/login", json={"cookie": COOKIE}).json()["ok"]
        assert client.portal
        client.portal.call(channel._mark_ready, object())
        app.state.items_kb.save_knowledge("box", notes="已有", aliases=["别名"], title="木盒")
        assert client.post("/api/items/sync-all").json()["count"] == 1
        item = app.state.items_kb.get_item("box")
        assert item.notes == "已有" and item.aliases == ("别名",)
        assert app.state.items_kb.get_item("box").price == "5"
        assert client.post("/api/xianyu/sync-conversations").status_code == 200
        assert client.post("/api/xianyu/sync-conversations").json() == {"count": 0}
        assert len(app.state.learning_store.read_chat("buyer-1")) == 2
        progress = client.get("/api/xianyu/status").json()["sync"]
        assert progress["items"]["state"] == "ok"
        assert progress["conversations"]["count"] == 0
        assert progress["conversations"]["finished_at"]
        assert not llm.calls and not live.sent
        client.portal.call(live.push, push(mid="before"))
        client.portal.call(live.push, push(mid="new"))

        async def wait_sent() -> None:
            async with asyncio.timeout(2):
                await live.sent_event.wait()

        client.portal.call(wait_sent)
        assert len(llm.calls) == len(live.sent) == 1
        assert client.post("/api/xianyu/logout").json()["disconnected"]
        assert client.get("/api/xianyu/status").json()["sync"] == {}
        assert not app.state.xianyu_slot.running
        assert not channel.connected


async def test_profile_memory_is_isolated_by_buyer(tmp_path: Path) -> None:
    store = LearningStore(tmp_path)
    order = BuyerOrderRecord(
        order_id="o", ts="", kind="order_draft", item_id="i", summary="定制", status="draft"
    )
    store.save_profiles(
        {"a": BuyerProfile(buyer_id="a", key_points=("喜欢浅色",), orders=(order,))}
    )
    provider = SessionContextProvider(
        store=InMemorySessionStore(), learning_store=LearningStore(tmp_path)
    )
    ctx = await provider.load("a")
    assert ctx and "喜欢浅色" in ctx.profile_memory and "定制" in ctx.profile_memory
    assert await provider.load("b") is None


async def test_managed_socket_registration_refresh_and_disconnect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sdk = pytest.importorskip("pyxianyu")
    from contextlib import asynccontextmanager

    from pyxianyu import xianyu_live

    from xianyu.cookie_tools import parse_cookie_string

    store = InMemorySecretStore({XIANYU_COOKIE_SECRET: COOKIE})
    api = sdk.XianyuApis(parse_cookie_string(COOKIE), "test")

    def token() -> dict[str, Any]:
        api.session.cookies.update({"_m_h5_tk": "new"})
        return {"data": {"accessToken": "test"}}

    def refresh() -> dict[str, Any]:
        api.session.cookies.update({"_m_h5_tk": "renewed"})
        return {}

    monkeypatch.setattr(api, "get_token", token)
    monkeypatch.setattr(api, "refresh_token", refresh)
    sent = []

    class Socket:
        def __init__(self) -> None:
            self.frames: asyncio.Queue[Any] = asyncio.Queue()

        async def send(self, raw: str) -> None:
            packet = json.loads(raw)
            path = packet.get("lwp")
            sent.append(path)
            if path == "/reg":
                self.frames.put_nowait(
                    {"headers": {"mid": "vulcan"}, "lwp": "/s/vulcan", "body": {}}
                )
            if path == "/r/Conversation/listNewest":
                assert packet["headers"]["mid"].endswith(" 0")
                assert packet["body"] == [0, 20]
            if path in ("/reg", "/r/Conversation/listNewest"):
                self.frames.put_nowait(
                    {
                        "headers": {"mid": packet["headers"]["mid"]},
                        "code": 200,
                        "body": {"conversations": []},
                    }
                )

        async def __aiter__(self) -> Any:
            while (frame := await self.frames.get()) is not None:
                yield json.dumps(frame)

    sockets = []
    second = asyncio.Event()

    @asynccontextmanager
    async def connection(url: str, headers: Any) -> Any:
        ws = Socket()
        sockets.append(ws)
        if len(sockets) == 2:
            second.set()
        yield ws

    monkeypatch.setattr(xianyu_live, "_ws_connect", connection)
    channel = PyxianyuChannel(secret_store=store, apis_factory=lambda *_: api)
    await channel.connect()
    try:
        await asyncio.wait_for(channel.wait_ready(), 2)
        assert sent[:2] == ["/reg", "/r/SyncStatus/ackDiff"]
        assert channel.connected and "new" in (store.get(XIANYU_COOKIE_SECRET) or "")
        assert [b async for b in channel.recent_history()] == []
        await channel._auth("refresh_token")
        assert "renewed" in (store.get(XIANYU_COOKIE_SECRET) or "")
        sockets[0].frames.put_nowait(None)
        await asyncio.wait_for(second.wait(), 3)
        await asyncio.wait_for(channel.wait_ready(), 1)
        assert sent.count("/reg") == 2 and channel.connected
    finally:
        await channel.close()
    assert not channel.connected and not channel.configured
    assert not [t for t in asyncio.all_tasks() if "ManagedLive" in str(t.get_coro())]


async def test_history_preserves_state(machine: Any) -> None:
    from session.models import ChatMessage, ChatRole, SessionState

    await machine.pause("p", reason="manual", actor="test")
    await machine.close("c", reason="closed", actor="test")
    for buyer, state in [("p", SessionState.PAUSED), ("c", SessionState.CLOSED)]:
        messages = [ChatMessage(role=ChatRole.BUYER, text="历史", msg_id=str(i)) for i in range(60)]
        assert await machine.import_history(buyer, "", messages) == 60
        assert await machine.import_history(buyer, "", messages) == 0
        session = await machine.get(buyer)
        assert session.state == state and session.has_inbound_id("0")
        assert len(session.messages) == 60


@pytest.mark.parametrize(
    "bad", [{}, HistoryRequestError(LIST_MESSAGES, 404), HistoryTimeout(LIST_MESSAGES)]
)
async def test_partial_page_retry_and_shared_request(
    bad: Any, machine: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, live, _ = build_channel()
    good = HistoryLive(None)
    calls = []

    async def request(path: str, body: list[Any]) -> Any:
        calls.append(path)
        if path == LIST_MESSAGES and body[0] == "empty@goofish":
            if isinstance(bad, Exception):
                raise bad
            return bad
        return await good.request(path, body)

    monkeypatch.setattr(live, "request", request, raising=False)
    audit = InMemoryAuditLog()
    store = LearningStore(tmp_path / "learning")
    sync = XianyuSync(channel, ItemKnowledgeStore(tmp_path / "kb"), machine, store, audit)
    await channel.connect()
    try:
        channel._mark_ready(object())
        one, two = await asyncio.gather(sync.run("conversations"), sync.run("conversations"))
        assert one is two and calls.count(LIST_CONVERSATIONS) == 1
        assert (one.state, one.count, one.failed) == ("partial", 2, 1)
        assert audit.entries[-1].result == "partial"
        monkeypatch.setattr(live, "request", good.request)
        retry = await sync.run("conversations")
        assert (retry.state, retry.count, retry.failed) == ("ok", 0, 0)
        assert not live.sent and len(store.read_chat("buyer-1")) == 2
    finally:
        await sync.stop()
        await channel.close()


async def test_item_progress_survives_timeout(
    tmp_path: Path, machine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel, _, _ = build_channel()

    async def items() -> AsyncIterator[ItemInfo]:
        yield ItemInfo(item_id="box", title="木盒")
        raise TimeoutError

    monkeypatch.setattr(channel, "iter_seller_items", items)
    kb = ItemKnowledgeStore(tmp_path / "kb")
    sync = XianyuSync(channel, kb, machine, LearningStore(tmp_path / "learn"), InMemoryAuditLog())
    with pytest.raises(TimeoutError):
        await sync.run("items")
    progress = sync.progress["items"]
    assert progress.state == "error" and progress.count == 1 and "超时" in progress.detail
    item = kb.get_item("box")
    assert item and item.title == "木盒"
    await sync.stop()
    assert not sync.progress


def test_backfill_preserves_recent_memory(tmp_path: Path) -> None:
    store = LearningStore(tmp_path)
    recorder = LearningRecorder(store)
    for year, nick, item in [(2026, "当前昵称", "new"), (2025, "过去昵称", "old")]:
        recorder.record(
            buyer_id="buyer",
            buyer_nick=nick,
            role="buyer",
            text=f"已下单 {item}",
            item_id=item,
            msg_id=item,
            kind="history",
            recorded_at=datetime(year, 1, 2, tzinfo=UTC),
        )
    profile = store.load_profiles()["buyer"]
    assert profile.nick == "当前昵称" and profile.item_ids[-1] == "new"
    assert profile.key_points[-1] == "已下单 new" and profile.orders[-1].item_id == "new"
    assert store.read_chat("buyer", limit=1)[0].msg_id == "new"


async def test_history_handles_legacy_timestamps_without_duplicate_replies(machine: Any) -> None:
    from session.models import ChatMessage, ChatRole

    records = [
        ChatMessage(role=ChatRole.BUYER, text="旧格式", msg_id="old", ts="2026-01-01T08:00:00"),
        ChatMessage(
            role=ChatRole.BUYER, text="有时区", msg_id="new", ts="2026-01-01T17:00:00+08:00"
        ),
    ]
    assert await machine.import_history("buyer", "", records) == 2
    assert [m.msg_id for m in (await machine.get("buyer")).messages] == ["old", "new"]
    assert await machine.import_history("buyer", "", records) == 0


async def test_stopping_sync_cancels_background_writes(tmp_path: Path, machine: Any) -> None:
    channel, _, _ = build_channel()
    started = asyncio.Event()
    release = asyncio.Event()

    async def items() -> AsyncIterator[ItemInfo]:
        started.set()
        await release.wait()
        yield ItemInfo(item_id="late", title="迟到的快照")

    channel.iter_seller_items = items  # type: ignore[method-assign]
    kb = ItemKnowledgeStore(tmp_path / "kb")
    sync = XianyuSync(channel, kb, machine, LearningStore(tmp_path / "learn"), InMemoryAuditLog())
    waiter = asyncio.create_task(sync.run("items"))
    await asyncio.wait_for(started.wait(), 1)
    await sync.stop()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    assert kb.get_item("late") is None
    assert not sync.tasks and not sync.progress


def test_sync_routes_are_documented_and_require_local_auth(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=settings_factory(local_api_auth_enabled=True, local_api_token=TEST_API_TOKEN),
        llm=FakeLLM([]),
        secret_store=InMemorySecretStore(),
    )
    with TestClient(app, base_url="http://127.0.0.1:10086") as client:
        paths = client.get("/openapi.json").json()["paths"]
        for route in ("/api/items/sync-all", "/api/xianyu/sync-conversations"):
            assert "post" in paths[route]
            assert client.post(route).status_code == 401
            assert client.post(route, headers={"X-API-Token": TEST_API_TOKEN}).status_code == 409


async def test_history_fetches_and_preserves_sixty_messages(
    machine: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    channel, live, _ = build_channel()

    async def request(path: str, body: list[Any]) -> Any:
        if path == LIST_CONVERSATIONS:
            assert body == [0, 20]
            return [{"cid": "chat"}]
        assert body == ["chat@goofish", False, 9007199254740991, 60, False]
        return {
            "userMessageModels": [
                {
                    "message": {
                        "messageId": f"history-{i}",
                        "extension": {
                            "senderUserId": "buyer-1",
                            "reminderContent": "离线历史测试",
                        },
                    }
                }
                for i in range(65)
            ]
        }

    monkeypatch.setattr(live, "request", request, raising=False)
    learning = LearningStore(tmp_path / "learning")
    sync = XianyuSync(
        channel, ItemKnowledgeStore(tmp_path / "kb"), machine, learning, InMemoryAuditLog()
    )
    await channel.connect()
    try:
        channel._mark_ready(object())
        assert (await sync.run("conversations")).count == 60
        session = await machine.get("buyer-1")
        assert len(session.messages) == 60
        assert {m.msg_id for m in session.messages} == {f"history-{i}" for i in range(60)}
        assert len(learning.read_chat("buyer-1", limit=0)) == 60
        assert (await sync.run("conversations")).count == 0
        assert not live.sent
    finally:
        await sync.stop()
        await channel.close()
