from __future__ import annotations

import pytest

from config import ConfigError, Settings
from core.audit import InMemoryAuditLog
from session.machine import SessionMachine
from session.store import InMemorySessionStore
from wecom.notify import WecomBotNotifier, WecomWebhookNotifier
from wecom.runtime import build_wecom_runtime


def settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "llm_api_key": "test-key",
        "llm_base_url": "http://llm.invalid/v1",
        "llm_model": "test-model",
    }
    values.update(overrides)
    return Settings(**values)


def dependencies() -> tuple[SessionMachine, InMemoryAuditLog]:
    audit = InMemoryAuditLog()
    return SessionMachine(InMemorySessionStore(), audit), audit


@pytest.mark.asyncio
async def test_webhook_only_builds_notification_runtime() -> None:
    machine, audit = dependencies()
    runtime = build_wecom_runtime(
        settings(wecom_webhook_url="https://example.invalid/hook"),
        machine=machine,
        audit=audit,
        human_sender=None,  # type: ignore[arg-type]
    )

    assert runtime is not None
    assert isinstance(runtime.notifier, WecomWebhookNotifier)
    assert runtime.gateway is None
    assert runtime.worker is None
    await runtime.aclose()


@pytest.mark.asyncio
async def test_bot_runtime_builds_gateway_worker_and_dispatcher() -> None:
    machine, audit = dependencies()
    runtime = build_wecom_runtime(
        settings(
            wecom_bot_id="bot-1",
            wecom_bot_secret="secret",
            wecom_target_chat_id="chat-1",
            wecom_admin_user_ids="user-1",
        ),
        machine=machine,
        audit=audit,
        human_sender=None,  # type: ignore[arg-type]
    )

    assert runtime is not None
    assert isinstance(runtime.notifier, WecomBotNotifier)
    assert runtime.gateway is not None
    assert runtime.worker is not None
    assert runtime.dispatcher is not None
    await runtime.aclose()


def test_partial_bot_configuration_fails_before_runtime_creation() -> None:
    machine, audit = dependencies()

    with pytest.raises(ConfigError, match="WECOM_TARGET_CHAT_ID"):
        build_wecom_runtime(
            settings(wecom_bot_id="bot-1", wecom_bot_secret="secret"),
            machine=machine,
            audit=audit,
            human_sender=None,  # type: ignore[arg-type]
        )
