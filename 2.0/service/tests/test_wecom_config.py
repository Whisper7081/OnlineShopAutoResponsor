from __future__ import annotations

import pytest

from config import ConfigError, Settings


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "llm_api_key": "test-key",
        "llm_base_url": "http://llm.invalid/v1",
        "llm_model": "test-model",
    }
    values.update(overrides)
    return Settings(**values)


def test_empty_wecom_configuration_is_disabled() -> None:
    settings = make_settings()

    settings.require_wecom()

    assert settings.wecom_configured is False
    assert settings.wecom_bot_configured is False


def test_webhook_only_configuration_is_valid() -> None:
    settings = make_settings(wecom_webhook_url="https://example.invalid/hook")

    settings.require_wecom()

    assert settings.wecom_configured is True
    assert settings.wecom_bot_configured is False


def test_partial_bot_configuration_fails() -> None:
    settings = make_settings(wecom_bot_id="bot-1")

    with pytest.raises(ConfigError, match="WECOM_BOT_SECRET"):
        settings.require_wecom()


def test_bot_configuration_requires_websocket_mode() -> None:
    settings = make_settings(
        wecom_bot_id="bot-1",
        wecom_bot_secret="secret",
        wecom_target_chat_id="chat-1",
        wecom_ws_enabled=False,
    )

    with pytest.raises(ConfigError, match="URL 回调模式尚未实现"):
        settings.require_wecom()


def test_admin_ids_are_trimmed_and_empty_values_removed() -> None:
    settings = make_settings(wecom_admin_user_ids=" user-1, ,user-2,user-1 ")

    assert settings.wecom_admin_ids == frozenset({"user-1", "user-2"})
