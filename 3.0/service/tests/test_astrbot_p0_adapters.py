"""AstrBot P0-1：AdapterManager 真实出站白名单与入站生命周期启停离线测试。"""

from __future__ import annotations

import asyncio
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from adapter_wiring import (
    BackgroundTaskSlot,
    OutboundNotAllowedError,
    make_qq_send,
    make_wechat_send,
    make_wecom_send,
)
from core.adapters import AdapterSendError
from core.audit import InMemoryAuditLog
from core.channel_adapters import build_default_adapter_manager
from main import create_app
from qq.models import SendOutcome
from wechat.ports import WechatSendResult, WechatStatus
from wechat.targets import WechatTarget, WechatTargetKind
from wecom.client import WecomClient, WecomSendOutcome
from wecom.runtime import WecomRuntime


class _FakeQQClient:
    def __init__(self, *, ok: bool = True, error: str | None = None) -> None:
        self.ok = ok
        self.error = error
        self.calls: list[tuple[str, str | None]] = []

    async def send_group_message(
        self,
        text: str,
        *,
        group_openid: str | None = None,
        reply_to_msg_id: str | None = None,
        msg_seq: int = 1,
    ) -> SendOutcome:
        self.calls.append((text, group_openid))
        return SendOutcome(ok=self.ok, attempts=1, error=self.error)

    async def send_group_image(self, image_url: str, **kwargs: Any) -> SendOutcome:
        return SendOutcome(ok=True, attempts=1)

    async def aclose(self) -> None:
        return None


class _FakeWecomClient:
    def __init__(self, *, ok: bool = True, error: str | None = None) -> None:
        self.ok = ok
        self.error = error
        self.calls: list[tuple[str, str, int]] = []

    async def send_markdown(
        self, chat_id: str, text: str, *, chat_type: int = 2
    ) -> WecomSendOutcome:
        self.calls.append((chat_id, text, chat_type))
        return WecomSendOutcome(ok=self.ok, attempts=1, error=self.error)


class _FakeWechatClient:
    def __init__(self, *, ok: bool = True, error: str | None = None) -> None:
        self.ok = ok
        self.error = error
        self.calls: list[tuple[WechatTarget, str]] = []

    async def send(
        self,
        target: WechatTarget,
        text: str,
        *,
        request_id: str | None = None,
        urgent: bool = False,
    ) -> WechatSendResult:
        self.calls.append((target, text))
        return WechatSendResult(ok=self.ok, attempts=1, request_id="r-1", error=self.error)

    async def status(self) -> WechatStatus:
        return WechatStatus(ok=True, logged_in=True, ready=True)

    async def aclose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_make_qq_send_whitelist_and_failure() -> None:
    client = _FakeQQClient()
    send = make_qq_send(client, "G-ALLOW")

    await send("G-ALLOW", "hello group", "group")
    assert client.calls == [("hello group", "G-ALLOW")]

    with pytest.raises(OutboundNotAllowedError):
        await send("G-OTHER", "nope", "group")
    with pytest.raises(OutboundNotAllowedError):
        await send("G-ALLOW", "nope", "user")
    assert len(client.calls) == 1

    fail_client = _FakeQQClient(ok=False, error="rate_limit")
    fail_send = make_qq_send(fail_client, "G-ALLOW")
    with pytest.raises(RuntimeError, match="QQ 发送失败"):
        await fail_send("G-ALLOW", "hi", "group")


@pytest.mark.asyncio
async def test_make_wecom_send_whitelist_and_none_client() -> None:
    client = _FakeWecomClient()
    send = make_wecom_send(cast(WecomClient, client), "C-ALLOW", frozenset({"admin-1"}))

    await send("C-ALLOW", "to group", "group")
    await send("admin-1", "to admin", "user")
    assert client.calls == [("C-ALLOW", "to group", 2), ("admin-1", "to admin", 1)]

    with pytest.raises(OutboundNotAllowedError):
        await send("C-OTHER", "nope", "group")
    with pytest.raises(OutboundNotAllowedError):
        await send("stranger", "nope", "user")
    assert len(client.calls) == 2

    none_send = make_wecom_send(None, "C-ALLOW", frozenset({"admin-1"}))
    with pytest.raises(RuntimeError, match="未启用智能机器人"):
        await none_send("C-ALLOW", "hi", "group")

    fail_send = make_wecom_send(
        cast(WecomClient, _FakeWecomClient(ok=False, error="down")),
        "C-ALLOW",
        frozenset(),
    )
    with pytest.raises(RuntimeError, match="企业微信发送失败"):
        await fail_send("C-ALLOW", "hi", "group")


@pytest.mark.asyncio
async def test_make_wechat_send_whitelist_and_failure() -> None:
    targets = (
        WechatTarget(kind=WechatTargetKind.ROOM, target="OpsRoom"),
        WechatTarget(kind=WechatTargetKind.CONTACT, target="Owner"),
    )
    client = _FakeWechatClient()
    send = make_wechat_send(client, targets)

    await send("OpsRoom", "m1", "group")
    await send("OpsRoom", "m2", "room")
    await send("Owner", "m3", "contact")
    assert [(t.kind, t.target, txt) for t, txt in client.calls] == [
        (WechatTargetKind.ROOM, "OpsRoom", "m1"),
        (WechatTargetKind.ROOM, "OpsRoom", "m2"),
        (WechatTargetKind.CONTACT, "Owner", "m3"),
    ]

    with pytest.raises(OutboundNotAllowedError):
        await send("Unknown", "nope", "room")
    with pytest.raises(OutboundNotAllowedError):
        await send("Owner", "nope", "invalid")
    assert len(client.calls) == 3

    fail_send = make_wechat_send(_FakeWechatClient(ok=False, error="blocked"), targets)
    with pytest.raises(RuntimeError, match="个人微信发送失败"):
        await fail_send("Owner", "hi", "user")


@pytest.mark.asyncio
async def test_background_task_slot_lifecycle() -> None:
    starts = 0
    stops = 0

    def _factory():
        nonlocal starts
        starts += 1

        async def _run() -> None:
            await asyncio.sleep(60)

        def _on_stop() -> None:
            nonlocal stops
            stops += 1

        return _run(), _on_stop

    slot = BackgroundTaskSlot(_factory, name="test-slot")
    assert slot.running is False
    await slot.stop()  # 未启动时幂等无异常

    await slot.start()
    assert slot.running is True
    assert starts == 1

    await slot.start()  # 幂等：不重复创建任务
    assert starts == 1

    await slot.stop()
    assert slot.running is False
    assert stops == 1

    await slot.start()  # 重启必须重新调用 factory
    assert slot.running is True
    assert starts == 2
    await slot.stop()
    assert stops == 2


@pytest.mark.asyncio
async def test_adapter_manager_send_and_stop_hook() -> None:
    events: list[str] = []
    qq_client = _FakeQQClient()

    async def _start() -> None:
        events.append("start")

    async def _stop() -> None:
        events.append("stop")

    mgr = build_default_adapter_manager(
        audit=InMemoryAuditLog(),
        qq_configured=True,
        qq_send=make_qq_send(qq_client, "G1"),
        qq_start=_start,
        qq_stop=_stop,
    )
    await mgr.start_adapter("qq_default")
    await mgr.send_by_umo("qq_default:group:G1", "ping")
    assert qq_client.calls == [("ping", "G1")]

    await mgr.stop_adapter("qq_default")
    assert events == ["start", "stop"]
    with pytest.raises(AdapterSendError):
        await mgr.send_by_umo("qq_default:group:G1", "after-stop")


def test_fastapi_toggle_controls_xianyu_slot(settings_factory) -> None:
    class _FakeLLM:
        async def complete(self, *, system: str, turns: Any) -> str:
            return "收到"

    app = create_app(settings=settings_factory(), llm=_FakeLLM())
    with TestClient(app) as client:
        assert app.state.xianyu_slot.running is True

        res_stop = client.post("/api/adapters/xianyu_default/toggle", json={"enabled": False})
        assert res_stop.status_code == 200
        assert res_stop.json()["running"] is False
        assert app.state.xianyu_slot.running is False

        res_start = client.post("/api/adapters/xianyu_default/toggle", json={"enabled": True})
        assert res_start.status_code == 200
        assert res_start.json()["running"] is True
        assert app.state.xianyu_slot.running is True


@pytest.mark.asyncio
async def test_wecom_runtime_stop_inbound_and_restart() -> None:
    class _FakeGateway:
        def __init__(self) -> None:
            self.stopped = False
            self.reopen_calls = 0

        def stop(self) -> None:
            self.stopped = True

        def reopen(self) -> None:
            self.reopen_calls += 1
            self.stopped = False

        async def run(self) -> None:
            await asyncio.sleep(60)

    class _FakeWorker:
        async def run(self) -> None:
            await asyncio.sleep(60)

    gw = _FakeGateway()
    runtime = WecomRuntime(
        client=None,
        notifier=None,
        dispatcher=None,
        gateway=cast(Any, gw),
        worker=cast(Any, _FakeWorker()),
    )
    await runtime.start()
    assert gw.reopen_calls == 1
    assert runtime.worker_task is not None and not runtime.worker_task.done()

    await runtime.stop_inbound()
    assert gw.stopped is True
    assert runtime.worker_task is None
    assert runtime.gateway_task is None

    await runtime.start()
    assert gw.reopen_calls == 2
    assert gw.stopped is False
    assert runtime.worker_task is not None and not runtime.worker_task.done()

    await runtime.aclose()
    assert runtime.worker_task is None
