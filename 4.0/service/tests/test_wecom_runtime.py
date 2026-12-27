from __future__ import annotations

import pytest

from config import ConfigError, Settings
from core.audit import InMemoryAuditLog
from core.channel import WECOM_PROFILE
from session.machine import SessionMachine
from session.store import InMemorySessionStore
from wecom.client import WecomClient
from wecom.gateway import WecomGateway
from wecom.notify import WecomBotNotifier, WecomWebhookNotifier
from wecom.runtime import build_wecom_runtime
from wecom.worker import WecomWorker


class DummySender:
    async def send_to(self, buyer_id: str, text: str) -> str:
        return "mid-1"

    async def send_image_to(
        self, buyer_id: str, image_url: str, *, width: int = 0, height: int = 0
    ) -> str:
        return "mid-img-1"


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "llm_api_key": "test-key",
        "llm_base_url": "http://llm.invalid/v1",
        "llm_model": "test-model",
    }
    values.update(overrides)
    return Settings(**values)


def _deps() -> tuple[SessionMachine, InMemoryAuditLog, DummySender]:
    audit = InMemoryAuditLog()
    machine = SessionMachine(InMemorySessionStore(), audit=audit)
    return machine, audit, DummySender()


@pytest.mark.asyncio
async def test_build_wecom_runtime_disabled_returns_none() -> None:
    machine, audit, sender = _deps()

    runtime = build_wecom_runtime(
        _settings(),
        machine=machine,
        audit=audit,
        human_sender=sender,
    )

    assert runtime is None


@pytest.mark.asyncio
async def test_build_wecom_runtime_rejects_partial_and_disabled_ws() -> None:
    machine, audit, sender = _deps()

    with pytest.raises(ConfigError, match="WECOM_BOT_SECRET"):
        build_wecom_runtime(
            _settings(wecom_bot_id="bot-1"),
            machine=machine,
            audit=audit,
            human_sender=sender,
        )

    with pytest.raises(ConfigError, match="URL 回调模式未配置"):
        build_wecom_runtime(
            _settings(
                wecom_bot_id="bot-1",
                wecom_bot_secret="secret",
                wecom_target_chat_id="chat-1",
                wecom_ws_enabled=False,
            ),
            machine=machine,
            audit=audit,
            human_sender=sender,
        )


@pytest.mark.asyncio
async def test_build_wecom_runtime_webhook_only() -> None:
    machine, audit, sender = _deps()

    runtime = build_wecom_runtime(
        _settings(wecom_webhook_url="https://example.invalid/hook?key=secret"),
        machine=machine,
        audit=audit,
        human_sender=sender,
    )

    assert runtime is not None
    assert isinstance(runtime.notifier, WecomWebhookNotifier)
    assert runtime.client is None
    assert runtime.gateway is None
    assert runtime.worker is None
    assert runtime.dispatcher is None
    await runtime.aclose()


@pytest.mark.asyncio
async def test_build_wecom_runtime_full_bot_and_transport_selection() -> None:
    machine, audit, sender = _deps()

    runtime_auto = build_wecom_runtime(
        _settings(
            wecom_bot_id="bot-1",
            wecom_bot_secret="secret",
            wecom_target_chat_id="chat-1",
            wecom_webhook_url="https://example.invalid/hook?key=secret",
            wecom_notify_transport="auto",
        ),
        machine=machine,
        audit=audit,
        human_sender=sender,
    )
    assert runtime_auto is not None
    assert isinstance(runtime_auto.gateway, WecomGateway)
    assert isinstance(runtime_auto.client, WecomClient)
    assert isinstance(runtime_auto.worker, WecomWorker)
    assert runtime_auto.dispatcher is not None
    assert runtime_auto.dispatcher._profile == WECOM_PROFILE
    assert isinstance(runtime_auto.notifier, WecomWebhookNotifier)
    await runtime_auto.aclose()

    runtime_bot = build_wecom_runtime(
        _settings(
            wecom_bot_id="bot-1",
            wecom_bot_secret="secret",
            wecom_target_chat_id="chat-1",
            wecom_webhook_url="https://example.invalid/hook?key=secret",
            wecom_notify_transport="bot",
        ),
        machine=machine,
        audit=audit,
        human_sender=sender,
    )
    assert runtime_bot is not None
    assert isinstance(runtime_bot.notifier, WecomBotNotifier)
    await runtime_bot.aclose()
