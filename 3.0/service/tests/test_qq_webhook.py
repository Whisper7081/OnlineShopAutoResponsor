"""QQ webhook 接口测试：配置校验、白名单、指令执行、非目标群/未知事件忽略、自然语言确认。"""

from __future__ import annotations

import json
import time
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from config import ConfigError, Settings
from main import create_app
from pipeline import CUSTOMIZATION_REPLY
from qq.signature import derive_seed, sign_event_body
from tests.fakes import FakeLLM, RecordingQQBotClient
from xianyu.mock import MockXianyuChannel
from xianyu.protocol import ItemInfo

GROUP = "group-1"
SECRET = "sekret"
SIGNATURE_TIMESTAMP = "1700000000"


def _fresh_timestamp() -> str:
    """QQ webhook 签名时间戳需在允许偏差内；测试每次生成当前时间戳。"""
    return str(int(time.time()))


def post_event(client: TestClient, payload: dict[str, object]) -> object:
    """带 Ed25519 签名提交 webhook 事件（与官方签名体 timestamp + 原始 body 一致）。"""
    timestamp = _fresh_timestamp()
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    signature = sign_event_body(SECRET, body=body, timestamp=timestamp)
    return client.post(
        "/api/qq/events",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Signature-Ed25519": signature,
            "X-Signature-Timestamp": timestamp,
        },
    )


def qq_settings(settings_factory: Callable[..., Settings], **extra: object) -> Settings:
    base: dict[str, object] = {
        "qq_bot_appid": "app-1",
        "qq_bot_secret": "sekret",
        "qq_target_group_openid": GROUP,
        "qq_admin_user_ids": "admin-1, admin-2",
    }
    base.update(extra)
    return settings_factory(**base)


def event_payload(
    text: str,
    *,
    member: str = "admin-1",
    group: str = GROUP,
    event_id: str = "evt-1",
    event_type: str = "GROUP_AT_MESSAGE_CREATE",
    attachments: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    return {
        "op": 0,
        "id": "outer-id",
        "t": event_type,
        "d": _event_data(
            text, member=member, group=group, event_id=event_id, attachments=attachments
        ),
    }


def _event_data(
    text: str,
    *,
    member: str,
    group: str,
    event_id: str,
    attachments: list[dict[str, object]] | None,
) -> dict[str, object]:
    data: dict[str, object] = {
        "id": event_id,
        "content": text,
        "group_openid": group,
        "author": {"member_openid": member, "id": member},
    }
    if attachments is not None:
        data["attachments"] = attachments
    return data


def test_status_reports_unconfigured(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(settings=settings_factory(), channel=MockXianyuChannel(), llm=FakeLLM([]))

    with TestClient(app) as client:
        status = client.get("/api/qq/status").json()
        healthy = client.get("/healthz").json()

    assert status["configured"] is False
    assert status["commands_ready"] is False
    assert healthy["qq_configured"] is False


def test_webhook_rejects_when_unconfigured(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(settings=settings_factory(), channel=MockXianyuChannel(), llm=FakeLLM([]))

    with TestClient(app) as client:
        response = post_event(client, event_payload("/pause buyer-1"))

    assert response.status_code == 409


def test_partial_qq_config_fails_startup(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = settings_factory(qq_bot_appid="app-1")  # 只填了 AppID
    app = create_app(settings=settings, channel=MockXianyuChannel(), llm=FakeLLM([]))

    with pytest.raises(ConfigError, match="QQ"), TestClient(app):
        pass


def test_ws_enabled_without_qq_config_fails_startup(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = settings_factory(qq_ws_enabled=True)
    app = create_app(settings=settings, channel=MockXianyuChannel(), llm=FakeLLM([]))

    with pytest.raises(ConfigError, match="QQ_WS_ENABLED"), TestClient(app):
        pass


def test_ws_enabled_runs_and_shuts_down_cleanly(
    settings_factory: Callable[..., Settings],
) -> None:
    """QQ_WS_ENABLED=true 时启动应成功、状态可见，退出时后台任务能干净取消。"""
    settings = settings_factory(
        qq_bot_appid="app-1",
        qq_bot_secret="sekret",
        qq_target_group_openid=GROUP,
        qq_admin_user_ids="admin-1",
        qq_ws_enabled=True,
        qq_ws_url="ws://127.0.0.1:9/websocket",  # 不可达，只验证生命周期
        qq_token_url="http://127.0.0.1:9/token",
        qq_send_timeout_seconds=1.0,
    )
    app = create_app(
        settings=settings,
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=RecordingQQBotClient(),
    )

    with TestClient(app) as client:
        status = client.get("/api/qq/status").json()
        assert status["configured"] is True
        assert status["ws_enabled"] is True
        # 网关不可达：连接状态应如实反映为未连接（不假装在线）
        assert status["ws_connected"] is False


def test_status_reports_configured(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=RecordingQQBotClient(),
    )

    with TestClient(app) as client:
        status = client.get("/api/qq/status").json()
        healthy = client.get("/healthz").json()

    assert status["configured"] is True
    assert status["group_configured"] is True
    assert status["admin_count"] == 2
    assert status["commands_ready"] is True
    assert status["api_base"].startswith("https://")
    assert status["ws_connected"] is False  # 未开启 WS
    assert status["last_ws_event_at"] is None
    assert status["last_ws_error"] is None
    assert healthy["qq_configured"] is True


def test_admin_pause_command_pauses_and_replies(
    settings_factory: Callable[..., Settings],
) -> None:
    channel = MockXianyuChannel()
    qq_client = RecordingQQBotClient()
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=channel,
        llm=FakeLLM([]),
        qq_client=qq_client,
    )

    with TestClient(app) as client:
        response = post_event(client, event_payload("/pause buyer-1"))
        session = client.get("/api/sessions/buyer-1").json()

        assert response.status_code == 200
        body = response.json()
        assert body["handled"] is True
        assert body["replied"] is True
        assert session["state"] == "paused"
        assert any("已暂停" in text for text in qq_client.sent_texts)
        # 指令回复走被动回复：带上触发消息的 id（不消耗主动消息额度）
        assert qq_client.reply_to_ids == ["evt-1"]


def test_admin_resume_command_restores_session(
    settings_factory: Callable[..., Settings],
) -> None:
    qq_client = RecordingQQBotClient()
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=qq_client,
    )

    with TestClient(app) as client:
        client.post("/api/sessions/buyer-1/pause", json={"actor": "desktop"})
        response = post_event(client, event_payload("resume buyer-1"))
        session = client.get("/api/sessions/buyer-1").json()

    assert response.json()["handled"] is True
    assert session["state"] == "auto"
    assert any("已恢复" in text for text in qq_client.sent_texts)


def test_non_admin_command_is_ignored(
    settings_factory: Callable[..., Settings],
) -> None:
    qq_client = RecordingQQBotClient()
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=qq_client,
    )

    with TestClient(app) as client:
        response = post_event(client, event_payload("pause buyer-1", member="stranger"))
        session = client.get("/api/sessions/buyer-1").json()

    body = response.json()
    assert body["handled"] is False
    assert body["reason"] == "not_admin"
    assert session["state"] == "auto"
    assert any("被拒绝" in text for text in qq_client.sent_texts)


def test_callback_validation_returns_signed_plain_token(
    settings_factory: Callable[..., Settings],
) -> None:
    settings = qq_settings(settings_factory, qq_validation_token="validation-123")
    app = create_app(
        settings=settings,
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=RecordingQQBotClient(),
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/qq/events",
            headers={"X-Xianyu-Validation-Token": "validation-123"},
            json={"op": 13, "d": {"plain_token": "abc", "event_ts": "123"}},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["plain_token"] == "abc"
    assert len(body["signature"]) == 128
    # 用同一 Secret 派生公钥验签：签名体为 event_ts + plain_token
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    public_key = Ed25519PrivateKey.from_private_bytes(derive_seed(SECRET)).public_key()
    public_key.verify(bytes.fromhex(body["signature"]), b"123abc")


def test_callback_validation_requires_configured_token(
    settings_factory: Callable[..., Settings],
) -> None:
    """未配置一次性令牌时 op=13 必须拒绝，避免成为 Ed25519 签名预言机。"""
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=RecordingQQBotClient(),
    )
    with TestClient(app) as client:
        no_token = client.post(
            "/api/qq/events",
            json={"op": 13, "d": {"plain_token": "forged-body", "event_ts": "123"}},
        )
        wrong_token = client.post(
            "/api/qq/events",
            headers={"X-Xianyu-Validation-Token": "wrong"},
            json={"op": 13, "d": {"plain_token": "forged-body", "event_ts": "123"}},
        )
    assert no_token.status_code == 403
    assert wrong_token.status_code == 403
    assert "qq.webhook.validation_denied" in [
        entry.event for entry in app.state.audit.read_all()
    ]


def test_event_with_stale_or_future_timestamp_is_rejected(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=RecordingQQBotClient(),
    )
    body = json.dumps(event_payload("/pause buyer-1"), ensure_ascii=False).encode("utf-8")
    stale_ts = str(int(time.time()) - 3600)
    stale_sig = sign_event_body(SECRET, body=body, timestamp=stale_ts)
    with TestClient(app) as client:
        stale = client.post(
            "/api/qq/events",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Signature-Ed25519": stale_sig,
                "X-Signature-Timestamp": stale_ts,
            },
        )
    assert stale.status_code == 401


def test_replayed_signed_event_is_rejected(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=RecordingQQBotClient(),
    )
    payload = event_payload("/status buyer-1", event_id="evt-replay")
    timestamp = _fresh_timestamp()
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    signature = sign_event_body(SECRET, body=body, timestamp=timestamp)
    headers = {
        "Content-Type": "application/json",
        "X-Signature-Ed25519": signature,
        "X-Signature-Timestamp": timestamp,
    }
    with TestClient(app) as client:
        first = client.post("/api/qq/events", content=body, headers=headers)
        replay = client.post("/api/qq/events", content=body, headers=headers)
    assert first.status_code == 200
    assert replay.status_code == 409


def test_event_without_signature_is_rejected(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=RecordingQQBotClient(),
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/qq/events",
            json=event_payload("/pause buyer-1"),
        )
        events = [entry.event for entry in client.app.state.audit.read_all()]

    assert response.status_code == 401
    assert "qq.webhook.signature_denied" in events


def test_event_with_tampered_signature_is_rejected(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=RecordingQQBotClient(),
    )
    body = json.dumps(event_payload("/pause buyer-1"), ensure_ascii=False).encode("utf-8")

    with TestClient(app) as client:
        response = client.post(
            "/api/qq/events",
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Signature-Ed25519": "0" * 128,
                "X-Signature-Timestamp": _fresh_timestamp(),
            },
        )
        state = client.get("/api/sessions/buyer-1").json()["state"]

    assert response.status_code == 401
    assert state == "auto"


def test_unsupported_event_is_ignored(
    settings_factory: Callable[..., Settings],
) -> None:
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=RecordingQQBotClient(),
    )

    with TestClient(app) as client:
        response = post_event(
            client, event_payload("pause buyer-1", event_type="C2C_MESSAGE_CREATE")
        )

    assert response.status_code == 200
    assert response.json()["handled"] is False
    assert response.json()["reason"] == "unsupported_event"


def test_other_group_is_ignored(
    settings_factory: Callable[..., Settings],
) -> None:
    qq_client = RecordingQQBotClient()
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=MockXianyuChannel(),
        llm=FakeLLM([]),
        qq_client=qq_client,
    )

    with TestClient(app) as client:
        response = post_event(client, event_payload("/pause buyer-1", group="other-group"))
        session = client.get("/api/sessions/buyer-1").json()

    assert response.json()["handled"] is False
    assert response.json()["reason"] == "other_group"
    assert session["state"] == "auto"
    assert qq_client.sent_texts == []


def test_reply_command_sends_to_xianyu_buyer(
    settings_factory: Callable[..., Settings],
) -> None:
    """群里 /reply → 经闲鱼通道代发给买家 → 记为真人回复并暂停自动回复。"""
    channel = MockXianyuChannel()
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=channel,
        llm=FakeLLM([]),
        qq_client=RecordingQQBotClient(),
    )

    with TestClient(app) as client:
        response = post_event(client, event_payload("reply buyer-1 亲，可以定制刻字，稍等"))
        session = client.get("/api/sessions/buyer-1").json()

    assert response.json()["handled"] is True
    assert channel.sent == [("buyer-1", "亲，可以定制刻字，稍等")]
    assert session["state"] == "paused"
    assert any("human:" in item for item in session["messages"])


def test_note_then_resume_feeds_human_reply_to_agent(
    settings_factory: Callable[..., Settings],
) -> None:
    """完整闭环：群里 /note 登记真人口径 → /resume → 自动回复注入该口径。"""
    channel = MockXianyuChannel()
    llm = FakeLLM(["好的，稍后给您确认发货时间。"])
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=channel,
        llm=llm,
        qq_client=RecordingQQBotClient(),
    )

    with TestClient(app) as client:
        noted = post_event(client, event_payload("/note buyer-1 已和买家说好明天发货"))
        assert noted.json()["handled"] is True
        assert client.get("/api/sessions/buyer-1").json()["state"] == "paused"

        resumed = post_event(client, event_payload("resume buyer-1", event_id="evt-2"))
        assert resumed.json()["handled"] is True

        replied = client.post(
            "/api/simulate/inbound",
            json={"msg_id": "sim-note", "buyer_id": "buyer-1", "text": "什么时候发货"},
        )
        assert replied.json()["status"] == "replied"

    assert len(llm.calls) == 1
    _, turns = llm.calls[0]
    joined = "\n".join(turn.content for turn in turns)
    assert "[口径基准]" in joined
    assert "已和买家说好明天发货" in joined
    assert channel.sent_texts == ["好的，稍后给您确认发货时间。"]


def test_natural_language_requires_confirmation(
    settings_factory: Callable[..., Settings],
) -> None:
    """自然语言指令：先回显提议（不执行），群里回 yes 才执行。"""
    llm = FakeLLM(
        [
            json.dumps(
                {
                    "kind": "pause",
                    "buyer_id": "buyer-1",
                    "content": None,
                    "reason": "管理员要求先停止自动回复",
                },
                ensure_ascii=False,
            )
        ]
    )
    qq_client = RecordingQQBotClient()
    app = create_app(
        settings=qq_settings(settings_factory, qq_nl_enabled=True),
        channel=MockXianyuChannel(),
        llm=llm,
        qq_client=qq_client,
    )

    with TestClient(app) as client:
        proposed = post_event(client, event_payload("帮我把 buyer-1 暂停一下", event_id="nl-1"))
        assert proposed.json()["reason"] == "nl_proposed"
        # 提议阶段不执行任何状态变更
        assert client.get("/api/sessions/buyer-1").json()["state"] == "auto"

        confirmed = post_event(client, event_payload("yes", event_id="nl-2"))
        assert confirmed.json()["handled"] is True
        assert client.get("/api/sessions/buyer-1").json()["state"] == "paused"

    assert any("确认" in text for text in qq_client.sent_texts)
    assert any("已暂停" in text for text in qq_client.sent_texts)


def test_natural_language_disabled_ignores_chat(
    settings_factory: Callable[..., Settings],
) -> None:
    llm = FakeLLM([])  # 若被调用会抛 LLMError
    app = create_app(
        settings=qq_settings(settings_factory, qq_nl_enabled=False),
        channel=MockXianyuChannel(),
        llm=llm,
        qq_client=RecordingQQBotClient(),
    )

    with TestClient(app) as client:
        response = post_event(client, event_payload("帮我把 buyer-1 暂停一下"))
        state = client.get("/api/sessions/buyer-1").json()["state"]

    assert response.json()["handled"] is False
    assert response.json()["reason"] == "not_command"
    assert state == "auto"
    assert llm.calls == []


def test_chat_answers_in_group(
    settings_factory: Callable[..., Settings],
) -> None:
    llm = FakeLLM(["内部答疑：定制需要先确认材质与刻字内容。"])
    qq_client = RecordingQQBotClient()
    app = create_app(
        settings=qq_settings(settings_factory, qq_nl_enabled=False, qq_chat_enabled=True),
        channel=MockXianyuChannel(),
        llm=llm,
        qq_client=qq_client,
    )

    with TestClient(app) as client:
        response = post_event(client, event_payload("这个商品能定制吗"))
        session = client.get("/api/sessions/buyer-1").json()
        audit_events = [entry.event for entry in client.app.state.audit.read_all()]

    assert response.json()["reason"] == "chat"
    assert any("内部答疑" in text for text in qq_client.sent_texts)
    # 群答疑不写买家会话历史、不改状态
    assert session["state"] == "auto"
    assert session["messages"] == []
    assert "qq.chat" in audit_events


def test_chat_with_buyer_context_injects_session_and_item(
    settings_factory: Callable[..., Settings],
) -> None:
    buyer_id = "123456789"
    channel = MockXianyuChannel()
    channel.register_item(ItemInfo(item_id="item-1", title="手工皮具钱包 定制刻字", price="168.00"))
    llm = FakeLLM(["建议先按商品详情回答定制问题。", "该会话目前正常，可以继续自动回复。"])
    qq_client = RecordingQQBotClient()
    app = create_app(
        settings=qq_settings(
            settings_factory,
            qq_nl_enabled=False,
            qq_chat_enabled=True,
            qq_chat_context_enabled=True,
        ),
        channel=channel,
        llm=llm,
        qq_client=qq_client,
    )

    with TestClient(app) as client:
        inbound = client.post(
            "/api/simulate/inbound",
            json={
                "msg_id": "sim-ctx-1",
                "buyer_id": buyer_id,
                "buyer_nick": "小明",
                "text": "这个能刻字吗",
                "item_id": "item-1",
            },
        )
        assert inbound.json()["status"] == "replied"

        response = post_event(client, event_payload(f"{buyer_id} 现在什么情况", event_id="ctx-1"))

    assert response.json()["reason"] == "chat"
    assert any("可以继续自动回复" in text for text in qq_client.sent_texts)
    # 第二次 LLM 调用是群答疑：提示词里应带买家上下文（会话 + 商品标题）
    assert len(llm.calls) == 2
    _, turns = llm.calls[1]
    context_block = turns[0].content
    assert "[买家上下文]" in context_block
    assert buyer_id in context_block
    assert "商品标题：手工皮具钱包 定制刻字" in context_block
    assert "能刻字吗" in context_block


def test_copysend_forwards_text_and_images_to_xianyu(
    settings_factory: Callable[..., Settings],
) -> None:
    """群指令 copysend：文字+图片原样转发给买家，记为真人回复并暂停自动回复。"""
    channel = MockXianyuChannel()
    qq_client = RecordingQQBotClient()
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=channel,
        llm=FakeLLM([]),
        qq_client=qq_client,
    )
    payload = event_payload(
        "copysend buyer-1 亲，效果图如图",
        event_id="copy-1",
        attachments=[
            {
                "url": "https://cdn.example.com/a.png",
                "width": 800,
                "height": 600,
                "content_type": "image/png",
            },
            {"url": "https://cdn.example.com/b.jpg", "content_type": "image/jpeg"},
            {"url": "https://cdn.example.com/file.pdf", "content_type": "application/pdf"},
        ],
    )

    with TestClient(app) as client:
        response = post_event(client, payload)
        session = client.get("/api/sessions/buyer-1").json()
        events = [entry.event for entry in client.app.state.audit.read_all()]

    body = response.json()
    assert body["handled"] is True
    assert body["replied"] is True
    assert channel.sent == [("buyer-1", "亲，效果图如图")]
    # 非图片附件（pdf）被忽略，只转发两张图
    assert channel.sent_images == [
        ("buyer-1", "https://cdn.example.com/a.png"),
        ("buyer-1", "https://cdn.example.com/b.jpg"),
    ]
    assert session["state"] == "paused"
    assert session["pause_reason"] == "qq_human_copy"
    assert "qq.copysend" in events
    assert qq_client.reply_to_ids == ["copy-1"]


def test_customization_forward_sends_images_to_group(
    settings_factory: Callable[..., Settings],
) -> None:
    """买家发定制图：先回复固定话术，再把图片以图片消息真发到 QQ 群 + 文字摘要。"""
    channel = MockXianyuChannel()
    qq_client = RecordingQQBotClient()
    app = create_app(
        settings=qq_settings(settings_factory),
        channel=channel,
        llm=FakeLLM([]),
        qq_client=qq_client,
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/simulate/inbound",
            json={
                "msg_id": "img-1",
                "buyer_id": "buyer-1",
                "buyer_nick": "小明",
                "text": "",
                "image_urls": [
                    "https://img.example/a.jpg",
                    "https://img.example/b.jpg",
                ],
            },
        )
        events = [entry.event for entry in client.app.state.audit.read_all()]

    assert response.json()["status"] == "customization_forwarded"
    assert channel.sent_texts == [CUSTOMIZATION_REPLY]
    assert qq_client.sent_images == [
        "https://img.example/a.jpg",
        "https://img.example/b.jpg",
    ]
    assert any("定制订单" in text for text in qq_client.sent_texts)
    assert events.count("qq.notify.image") == 2
