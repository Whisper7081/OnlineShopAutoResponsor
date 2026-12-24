"""在隔离配置目录中验证客服业务，使用真实 AstrBot 消息对象和模拟通道。"""

import asyncio
import socket
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio


@pytest.fixture(scope="module", autouse=True)
def _offline(tmp_path_factory):
    root = tmp_path_factory.mktemp("astrbot_service")
    with pytest.MonkeyPatch.context() as patch:
        for key in ("ASTRBOT_ROOT", "USERPROFILE", "HOME"):
            patch.setenv(key, str(root))
        patch.setenv("HF_HUB_OFFLINE", "1")
        patch.chdir(root)

        yield


@pytest_asyncio.fixture
async def rig(monkeypatch):
    # Windows 上 asyncio 创建事件循环本身需要本地套接字对。
    def forbidden(*args, **kwargs):
        pytest.fail("客服单元测试禁止网络访问")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "sendto", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    from astrbot.core.provider.entities import LLMResponse

    from astrbot_plugin_xianyu_shop.adapter import XianyuPlatform
    from astrbot_plugin_xianyu_shop.main import XianyuShop
    from astrbot_plugin_xianyu_shop.service import CustomerService
    from astrbot_plugin_xianyu_shop.transport import Incoming

    operator = "ops:GroupMessage:staff"
    shop = XianyuPlatform(
        {"id": "shop", "operator_umo": operator, "provider_id": "mock"},
        {},
        asyncio.Queue(),
    )
    await shop.transport.connect()
    shop.active = True
    data, history = {}, {}

    async def get(key, default=None):
        return deepcopy(data.get(key, default))

    async def put(key, state):
        data[key] = deepcopy(state)

    async def add(cid, user, assistant):
        history.setdefault(cid, []).extend([user, assistant])

    async def append(text, *, cid, message_id):
        history.setdefault(cid, []).append({"role": "user", "content": text})

    async def writer(cid):
        async def write(message):
            history.setdefault(cid, []).append(message)

        return SimpleNamespace(append_message=write)

    cm = SimpleNamespace(
        create_event_writer=writer,
        get_curr_conversation_id=AsyncMock(side_effect=lambda umo: umo),
        get_conversation=AsyncMock(
            side_effect=lambda umo, cid: SimpleNamespace(history=history.get(cid, []))
        ),
        add_message_pair=add,
        append_message=append,
    )
    model = AsyncMock(return_value=LLMResponse(role="assistant", completion_text="在的。"))
    ctx = SimpleNamespace(
        conversation_manager=cm,
        llm_generate=model,
        send_message=AsyncMock(return_value=True),
        platform_manager=SimpleNamespace(platform_insts=[shop]),
    )
    plugin = SimpleNamespace(
        get_kv_data=get, put_kv_data=put, context=ctx, logger=Mock(), platform_class=XianyuPlatform
    )
    svc = plugin.service = CustomerService(plugin)

    def buyer(mid="1", item="A", question="在吗", chat="one"):
        return shop.convert(Incoming("buyer", chat, mid, question, item))

    async def command(event, line):
        return await svc.command([shop], f"/xy {line.format(ticket=event.route.ticket)}")

    try:
        yield SimpleNamespace(
            shop=shop,
            svc=svc,
            model=model,
            history=history,
            buyer=buyer,
            command=command,
            sent=shop.transport.sent,
            plugin=plugin,
            notify=ctx.send_message,
            on_operator=XianyuShop.on_operator,
            state=lambda event: data["ticket:" + event.route.ticket],
        )
    finally:
        await shop.terminate()


pytestmark = pytest.mark.asyncio


async def test_replayed_old_item_keeps_active_product(rig):
    first = rig.buyer("a", "cup")
    await rig.svc.process(first)
    second = rig.buyer("b", "box")
    await rig.svc.process(second)
    await rig.svc.process(rig.buyer("a", "cup"))
    assert rig.buyer("c", "").route == second.route
    assert len(rig.sent) == 2


async def test_mock_preview_uses_queue_and_never_targets_another_shop(rig):
    assert "模拟实例" in await rig.svc.command([rig.shop], "/xy test other 有货吗")
    assert "已入队" in await rig.svc.command([rig.shop], "/xy test shop 有货吗")
    item = await anext(rig.shop.transport.inbound())
    assert item.text == "有货吗" and item.buyer_id == "demo"
    assert not rig.sent


async def test_picture_placeholder_and_redacted_admin_notice(rig):
    first = rig.buyer(question="[图片]")
    await rig.svc.process(first)
    assert rig.state(first)["reason"] == "customization"
    assert rig.model.await_count == 0
    followup = rig.buyer("2", question="地址是测试街12号")
    await rig.svc.process(followup)
    assert "测试街" not in str(rig.notify.await_args)
    assert "测试街" not in str(rig.history)


async def test_live_setup_requires_operator_and_does_not_fall_back_to_mock(rig, monkeypatch):
    from astrbot_plugin_xianyu_shop.adapter import XianyuPlatform

    settings = {"id": "live_shop", "mode": "live", "cookie_env": "XIANYU_TEST_COOKIE"}
    monkeypatch.delenv("XIANYU_TEST_COOKIE", raising=False)
    with pytest.raises(ValueError, match="运营"):
        XianyuPlatform(settings, {}, asyncio.Queue())
    settings["operator_umo"] = "ops:GroupMessage:staff"
    with pytest.raises(ValueError, match="登录态"):
        XianyuPlatform(settings, {}, asyncio.Queue())
    settings["mode"] = "unknown"
    with pytest.raises(ValueError):
        XianyuPlatform(settings, {}, asyncio.Queue())


@pytest.mark.parametrize(
    ("platform", "admin", "origin", "permitted"),
    [
        ("ops", False, "ops:GroupMessage:staff", False),
        ("ops", True, "ops:GroupMessage:other", False),
        ("xianyu_shop", True, "ops:GroupMessage:staff", False),
        ("ops", True, "ops:GroupMessage:staff", True),
    ],
)
async def test_operator_auth(rig, platform, admin, origin, permitted):
    from astrbot_plugin_xianyu_shop.main import OperatorOnly

    msg = rig.buyer()
    await rig.svc.process(msg)
    op = SimpleNamespace(
        get_platform_name=lambda: platform,
        is_admin=lambda: admin,
        unified_msg_origin=origin,
        get_message_str=lambda: f"/xy pause {msg.route.ticket}",
        stop_event=Mock(),
        send=AsyncMock(),
    )
    assert OperatorOnly().filter(op, {}) == (admin and platform != "xianyu_shop")
    # 即便直接调用处理函数也必须检查权限和目标会话。
    await rig.on_operator(rig.plugin, op)
    assert bool(rig.state(msg).get("paused")) == permitted
    assert op.send.await_count == int(permitted)


async def test_resume_cannot_revive_inflight_reply(rig):
    msg = rig.buyer()
    started, release = asyncio.Event(), asyncio.Event()

    async def wait_model(**kwargs):
        started.set()
        await release.wait()
        return rig.model.return_value

    rig.model.side_effect = wait_model
    task = asyncio.create_task(rig.svc.process(msg))
    try:
        await asyncio.wait_for(started.wait(), 2)
        await rig.command(msg, "pause {ticket}")
        await rig.command(msg, "resume {ticket}")
    finally:
        release.set()
        await task
    assert not rig.sent
    assert [x["role"] for x in rig.history[msg.unified_msg_origin]] == ["user"]
    await rig.svc.process(rig.buyer("2"))
    assert rig.sent == [("one", "buyer", "在的。")]


async def test_operator_failure_keeps_pause_without_fake_history(rig):
    msg = rig.buyer()
    await rig.svc.process(msg)
    rig.shop.transport.send = AsyncMock(side_effect=TimeoutError)
    result = await rig.command(msg, "reply {ticket} 人工答复")
    assert "未知" in result and rig.state(msg)["paused"]
    assert "人工答复" not in str(rig.history)
    await rig.svc.process(rig.buyer("2"))
    assert rig.model.await_count == rig.shop.transport.send.await_count == 1


async def test_failed_notice_preserves_pending_state(rig):
    rig.notify.side_effect = OSError()
    msg = rig.buyer(question="到货破损")
    await rig.svc.process(msg)
    assert rig.state(msg)["paused"] and rig.state(msg)["notice"] == "待处理"
    assert "待处理" in await rig.command(msg, "info {ticket}")
    assert rig.notify.await_count == 1
    rig.model.assert_not_awaited()


async def test_knowledge_conversation_and_target_are_scoped(rig):
    a = rig.buyer(question="白色款")
    await rig.svc.process(a)
    await rig.command(a, "item {ticket} 白瓷杯")
    b = rig.buyer("2", "B", "木筷")
    await rig.svc.process(b)
    assert b.unified_msg_origin != a.unified_msg_origin
    assert not rig.model.await_args.kwargs["contexts"]
    assert "白瓷杯" not in rig.model.await_args.kwargs["system_prompt"]
    await rig.svc.process(rig.buyer("3", "", "多长"))
    assert "木筷" in str(rig.model.await_args.kwargs["contexts"])
    await rig.svc.process(rig.buyer("4", "A", "有盖吗", "two"))
    assert "白瓷杯" in rig.model.await_args.kwargs["system_prompt"]
    assert not rig.model.await_args.kwargs["contexts"]
    assert rig.sent[-1][:2] == ("two", "buyer")
    await rig.command(b, "reply {ticket} 手洗即可")
    assert rig.sent[-1] == ("one", "buyer", "手洗即可")
    assert [x["role"] for x in rig.history[b.unified_msg_origin]] == [
        "user",
        "assistant",
        "user",
        "assistant",
        "assistant",
    ]


@pytest.mark.parametrize(
    "attributes",
    [
        {"is_chunk": True},
        {"tools_call_name": ["query"]},
        {"tools_call_args": [{"x": 1}]},
        {"tools_call_ids": ["call"]},
        {"raw_completion": {"choices": [{"finish_reason": "length"}]}},
        {"raw_completion": {"status": "incomplete"}},
        {"raw_completion": {"stop_reason": "max_tokens"}},
    ],
)
async def test_partial_and_tool_responses_never_sent(rig, attributes):
    from astrbot_plugin_xianyu_shop.service import CONFIRM

    fields = dict(role="assistant", completion_text="不应转发", is_chunk=False, tools_call_name=[])
    rig.model.return_value = SimpleNamespace(**(fields | attributes))
    msg = rig.buyer()
    await rig.svc.process(msg)
    assert rig.sent == [("one", "buyer", CONFIRM)]
    assert rig.state(msg)["paused"] and rig.notify.await_count == 1
    assert "不应转发" not in str(rig.history)


async def test_unknown_delivery_dedupes_even_after_resume(rig):
    msg = rig.buyer()
    rig.shop.transport.send = AsyncMock(side_effect=TimeoutError)
    await rig.svc.process(msg)
    assert rig.state(msg)["paused"] and rig.state(msg)["reason"] == "send_unconfirmed"
    await rig.command(msg, "resume {ticket}")
    await rig.svc.process(rig.buyer())
    assert rig.shop.transport.send.await_count == rig.model.await_count == 1
    assert len(rig.history[msg.unified_msg_origin]) == 1
