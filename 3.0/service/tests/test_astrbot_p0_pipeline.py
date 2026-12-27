"""AstrBot P0-2：UnifiedPipeline 主链路装配与 Webhook/跨渠道停止门禁离线测试。"""

from __future__ import annotations

import base64
import json
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from agent.guard import check_reply
from agent.llm_tool_model import SingleTurnAgentRunner
from core.adapters import AdapterHealth, AdapterManager, ConfigFieldSchema
from core.agent import InMemoryTraceStore
from core.audit import InMemoryAuditLog
from core.channel import ChannelEvent
from core.unified_pipeline import (
    ChannelDispatchResult,
    UnifiedPipeline,
    UnifiedStatus,
)
from main import create_app
from qq.signature import sign_event_body
from tests.fakes import FakeLLM, RecordingQQBotClient
from wechat.ingest import handle_wechat_event
from wechat.models import WechatInboundEvent
from wechat.ports import WechatSendResult, WechatStatus
from wechat.runtime import build_wechat_runtime
from wechat.targets import WechatTarget
from wecom.crypto import WecomCallbackCrypto

QQ_GROUP = "group-1"
QQ_SECRET = "sekret"
QQ_VALIDATION_TOKEN = "validation-token-1"

WECOM_ENCODING_KEY = (
    base64.b64encode(b"abcdefghijklmnopqrstuvwxyz012345").decode("ascii").rstrip("=")
)
WECOM_TOKEN = "wecom-callback-token"


class _StubAdapter:
    def __init__(self, instance_id: str, channel: str) -> None:
        self._instance_id = instance_id
        self._channel = channel
        self.sent: list[tuple[str, str, str]] = []

    @property
    def instance_id(self) -> str:
        return self._instance_id

    @property
    def channel(self) -> str:
        return self._channel

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    def health(self) -> AdapterHealth:
        return AdapterHealth(
            instance_id=self._instance_id,
            channel=self._channel,
            running=True,
            healthy=True,
        )

    async def send_to(self, target_id: str, text: str, *, target_type: str = "") -> None:
        self.sent.append((target_type, target_id, text))

    def config_schema(self) -> tuple[ConfigFieldSchema, ...]:
        return ()


def _sign_qq_post(client: TestClient, payload: dict[str, object]) -> Any:
    timestamp = str(int(time.time()))
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    sig = sign_event_body(QQ_SECRET, body=body, timestamp=timestamp)
    return client.post(
        "/api/qq/events",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Signature-Ed25519": sig,
            "X-Signature-Timestamp": timestamp,
        },
    )


@pytest.mark.asyncio
async def test_unified_pipeline_stop_gate_does_not_pollute_dedupe() -> None:
    audit = InMemoryAuditLog()
    traces = InMemoryTraceStore()
    mgr = AdapterManager(audit=audit)
    adapter = _StubAdapter("xianyu_default", "xianyu")
    mgr.register(adapter)
    runner = SingleTurnAgentRunner(llm=FakeLLM(["好的，收到"]), base_system_prompt="[规则]")
    pipeline = UnifiedPipeline(
        adapters=mgr,
        agent=runner,
        guard_check=check_reply,
        audit=audit,
        traces=traces,
    )
    ev = ChannelEvent(
        channel="xianyu",
        event_id="evt-gate-1",
        conversation_id="b-1",
        sender_id="b-1",
        text="在吗",
        is_group=False,
        instance_id="xianyu_default",
    )

    # 未启动时拦截，且不写去重窗口
    stopped = await pipeline.handle(ev)
    assert stopped.status is UnifiedStatus.ADAPTER_STOPPED
    assert "pipeline.adapter_stopped" in audit.events()
    assert adapter.sent == []

    # dispatch_channel 同样拦截
    called = False

    async def _handler(_ev: ChannelEvent) -> ChannelDispatchResult:
        nonlocal called
        called = True
        return ChannelDispatchResult(handled=True, reply="ok")

    dispatched = await pipeline.dispatch_channel(ev, handler=_handler)
    assert dispatched.status is UnifiedStatus.ADAPTER_STOPPED
    assert called is False

    # 启动后，同一 event_id 可正常处理
    await mgr.start_adapter("xianyu_default")
    ok_res = await pipeline.handle(ev)
    assert ok_res.status is UnifiedStatus.REPLIED
    assert adapter.sent == [("buyer", "b-1", "好的，收到")]


def test_qq_webhook_respects_adapter_stop_gate(settings_factory) -> None:
    qq_client = RecordingQQBotClient()
    app = create_app(
        settings=settings_factory(
            qq_bot_appid="app-1",
            qq_bot_secret=QQ_SECRET,
            qq_target_group_openid=QQ_GROUP,
            qq_admin_user_ids="admin-1",
            qq_validation_token=QQ_VALIDATION_TOKEN,
        ),
        llm=FakeLLM(["ok"]),
        qq_client=qq_client,
    )
    pause_payload: dict[str, object] = {
        "op": 0,
        "id": "outer-1",
        "t": "GROUP_AT_MESSAGE_CREATE",
        "d": {
            "id": "evt-qq-1",
            "content": "/pause buyer-1",
            "group_openid": QQ_GROUP,
            "author": {"member_openid": "admin-1"},
        },
    }
    with TestClient(app) as client:
        # 1. 运行中：正常执行并被动回复
        res_on = _sign_qq_post(client, pause_payload)
        assert res_on.status_code == 200
        assert res_on.json()["handled"] is True
        assert qq_client.reply_to_ids == ["evt-qq-1"]

        # 2. 停止 qq_default
        tog_off = client.post("/api/adapters/qq_default/toggle", json={"enabled": False})
        assert tog_off.status_code == 200
        assert tog_off.json()["running"] is False

        # op=13 地址校验不受停止影响
        val_res = client.post(
            "/api/qq/events",
            headers={"X-Xianyu-Validation-Token": QQ_VALIDATION_TOKEN},
            json={"op": 13, "d": {"plain_token": "tok-1", "event_ts": "123"}},
        )
        assert val_res.status_code == 200
        assert "signature" in val_res.json()

        # 停止后合法签名事件被拦截，会话状态不变
        resume_payload: dict[str, object] = {
            "op": 0,
            "id": "outer-2",
            "t": "GROUP_AT_MESSAGE_CREATE",
            "d": {
                "id": "evt-qq-2",
                "content": "/resume buyer-1",
                "group_openid": QQ_GROUP,
                "author": {"member_openid": "admin-1"},
            },
        }
        res_off = _sign_qq_post(client, resume_payload)
        assert res_off.status_code == 200
        assert res_off.json()["handled"] is False
        assert res_off.json()["reason"] == "adapter_stopped"
        assert client.get("/api/sessions/buyer-1").json()["state"] == "paused"
        assert "pipeline.adapter_stopped" in [
            e["event"] for e in client.get("/api/audit").json()["entries"]
        ]

        # 3. 恢复 qq_default 后同一事件正常执行（用新时间戳重新签名，旧签名重放会被拒绝）
        tog_on = client.post("/api/adapters/qq_default/toggle", json={"enabled": True})
        assert tog_on.status_code == 200
        resumed_payload = {
            **resume_payload,
            "d": {**resume_payload["d"], "id": "evt-qq-3"},  # type: ignore[dict-item]
        }
        res_again = _sign_qq_post(client, resumed_payload)
        assert res_again.status_code == 200
        assert res_again.json()["handled"] is True
        assert client.get("/api/sessions/buyer-1").json()["state"] == "auto"


def test_wecom_callback_respects_adapter_stop_gate(settings_factory) -> None:
    crypto = WecomCallbackCrypto(
        token=WECOM_TOKEN, encoding_aes_key=WECOM_ENCODING_KEY, receive_id="bot-1"
    )
    app = create_app(
        settings=settings_factory(
            wecom_callback_token=WECOM_TOKEN,
            wecom_callback_encoding_aes_key=WECOM_ENCODING_KEY,
            wecom_callback_receive_id="bot-1",
            wecom_target_chat_id="chat-1",
            wecom_admin_user_ids="admin-1",
            wecom_ws_enabled=False,
        ),
        llm=FakeLLM(["ok"]),
    )
    inner = json.dumps(
        {
            "cmd": "aibot_msg_callback",
            "headers": {"req_id": "req-wc-1"},
            "body": {
                "msgid": "msg-wc-1",
                "chattype": "group",
                "chatid": "chat-1",
                "from": {"userid": "admin-1"},
                "msgtype": "text",
                "text": {"content": "/help"},
            },
        },
        ensure_ascii=False,
    )
    packet = crypto.encrypt(inner, timestamp="1700000002", nonce="n1")
    with TestClient(app) as client:
        # 停止 wecom_default -> 静默返回 ok，不执行指令，写审计
        tog_off = client.post("/api/adapters/wecom_default/toggle", json={"enabled": False})
        assert tog_off.status_code == 200
        res_off = client.post(
            "/api/wecom/events",
            params={
                "msg_signature": packet["msgsignature"],
                "timestamp": packet["timestamp"],
                "nonce": packet["nonce"],
            },
            json={"encrypt": packet["encrypt"]},
        )
        assert res_off.status_code == 200
        assert res_off.json() == {"errcode": 0, "errmsg": "ok"}
        assert "pipeline.adapter_stopped" in [
            e["event"] for e in client.get("/api/audit").json()["entries"]
        ]

        # 重新启动 -> 正常返回加密 stream 回复
        tog_on = client.post("/api/adapters/wecom_default/toggle", json={"enabled": True})
        assert tog_on.status_code == 200
        res_on = client.post(
            "/api/wecom/events",
            params={
                "msg_signature": packet["msgsignature"],
                "timestamp": packet["timestamp"],
                "nonce": packet["nonce"],
            },
            json={"encrypt": packet["encrypt"]},
        )
        assert res_on.status_code == 200
        assert "encrypt" in res_on.json()


@pytest.mark.asyncio
async def test_wechat_ingest_respects_adapter_stop_gate(settings_factory) -> None:
    class _FakeClient:
        async def send(
            self,
            target: WechatTarget,
            text: str,
            *,
            request_id: str | None = None,
            urgent: bool = False,
        ) -> WechatSendResult:
            return WechatSendResult(ok=True, attempts=1, request_id="r1")

        async def status(self) -> WechatStatus:
            return WechatStatus(ok=True, logged_in=True, ready=True)

        async def aclose(self) -> None:
            return None

    from session.machine import SessionMachine
    from session.store import InMemorySessionStore

    audit = InMemoryAuditLog()
    machine = SessionMachine(InMemorySessionStore(), audit)
    settings = settings_factory(
        wechat_notify_targets="room:OpsRoom",
        wechat_admin_user_ids="admin-1",
    )
    runtime = build_wechat_runtime(
        settings, audit=audit, machine=machine, client=_FakeClient()
    )
    assert runtime is not None

    mgr = AdapterManager(audit=audit)
    mgr.register(_StubAdapter("wechat_default", "wechat"))
    pipeline = UnifiedPipeline(
        adapters=mgr,
        agent=SingleTurnAgentRunner(llm=FakeLLM(["ok"]), base_system_prompt="[规则]"),
        guard_check=check_reply,
        audit=audit,
    )
    payload = WechatInboundEvent(
        event_id="wc-evt-1",
        conversation_kind="room",
        conversation_id="OpsRoom",
        conversation_name="OpsRoom",
        sender_id="admin-1",
        text="/pause buyer-wc",
    )
    res_stopped = await handle_wechat_event(
        runtime=runtime, audit=audit, payload=payload, pipeline=pipeline
    )
    assert res_stopped.handled is False
    assert res_stopped.reason == "adapter_stopped"
    assert (await machine.get("buyer-wc")).state.value == "auto"

    await mgr.start_adapter("wechat_default")
    res_ok = await handle_wechat_event(
        runtime=runtime, audit=audit, payload=payload, pipeline=pipeline
    )
    assert res_ok.handled is True
    assert (await machine.get("buyer-wc")).state.value == "paused"


def test_app_assembles_unified_pipeline_with_single_turn_runner(settings_factory) -> None:
    app = create_app(
        settings=settings_factory(agent_tool_calling_enabled=False),
        llm=FakeLLM(["您好，请问需要什么款式？"]),
    )
    with TestClient(app) as client:
        pipeline = app.state.unified_pipeline
        assert isinstance(pipeline, UnifiedPipeline)
        assert isinstance(app.state.pipeline_agent, SingleTurnAgentRunner)
        assert client.get("/healthz").status_code == 200


@pytest.mark.asyncio
async def test_dispatch_channel_enforces_paused_gate_and_guards_handler_reply() -> None:
    """生产渠道入口 dispatch_channel 也必须过 paused 门禁与后置护栏。"""
    audit = InMemoryAuditLog()
    mgr = AdapterManager(audit=audit)
    mgr.register(_StubAdapter("xianyu_default", "xianyu"))
    await mgr.start_adapter("xianyu_default")
    calls: list[str] = []

    async def _handler(ev: ChannelEvent) -> ChannelDispatchResult:
        calls.append(ev.event_id)
        return ChannelDispatchResult(handled=True, reply="最低价包邮，今天保证发货！")

    pipeline = UnifiedPipeline(
        adapters=mgr,
        agent=SingleTurnAgentRunner(llm=FakeLLM(["ok"]), base_system_prompt="[规则]"),
        guard_check=check_reply,
        audit=audit,
        get_session_state=lambda _umo: "paused",
    )
    ev = ChannelEvent(
        channel="xianyu",
        event_id="evt-dispatch-paused",
        conversation_id="b-paused",
        sender_id="b-paused",
        text="能便宜吗",
        is_group=False,
        instance_id="xianyu_default",
    )
    out = await pipeline.dispatch_channel(ev, handler=_handler)
    assert out.status is UnifiedStatus.PAUSED_SKIPPED
    assert out.reply is None
    # 渠道 handler 仍可记录入站，但不得把自动回复透传出去
    assert calls == ["evt-dispatch-paused"]

    auto = UnifiedPipeline(
        adapters=mgr,
        agent=SingleTurnAgentRunner(llm=FakeLLM(["ok"]), base_system_prompt="[规则]"),
        guard_check=check_reply,
        audit=audit,
    )
    ev2 = ChannelEvent(
        channel="xianyu",
        event_id="evt-dispatch-guard",
        conversation_id="b-auto",
        sender_id="b-auto",
        text="能便宜吗",
        is_group=False,
        instance_id="xianyu_default",
    )
    out2 = await auto.dispatch_channel(ev2, handler=_handler)
    assert out2.status is UnifiedStatus.GUARD_BLOCKED
    assert out2.reply == "稍等，我帮您确认一下"
    assert "pipeline.guard_blocked" in audit.events()
