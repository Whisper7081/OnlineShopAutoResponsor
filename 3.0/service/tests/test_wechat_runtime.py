from __future__ import annotations

import httpx
import pytest

from config import ConfigError, Settings
from core.audit import InMemoryAuditLog
from session.machine import SessionMachine
from session.store import InMemorySessionStore
from wechat.bridge import WechatBridgeStatus, WechatSendResult
from wechat.runtime import build_wechat_runtime
from wechat.targets import WechatTarget, WechatTargetKind


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "llm_api_key": "test-key",
        "llm_base_url": "http://llm.invalid/v1",
        "llm_model": "test-model",
    }
    values.update(overrides)
    return Settings(**values)


def test_wechat_disabled_returns_none() -> None:
    assert build_wechat_runtime(_settings(), audit=InMemoryAuditLog()) is None


@pytest.mark.parametrize(
    ("overrides", "missing"),
    [
        ({"wechat_notify_targets": "room:运营群"}, "WECHAT_BRIDGE_URL"),
        ({"wechat_bridge_url": "http://127.0.0.1:8787"}, "WECHAT_NOTIFY_TARGETS"),
        ({"wechat_bridge_token": "secret"}, "WECHAT_BRIDGE_URL"),
    ],
)
def test_wechat_partial_configuration_fails_fast(
    overrides: dict[str, object], missing: str
) -> None:
    with pytest.raises(ConfigError, match=missing):
        build_wechat_runtime(_settings(**overrides), audit=InMemoryAuditLog())


def test_wechat_invalid_target_fails_without_echoing_identifier() -> None:
    with pytest.raises(ConfigError) as error:
        build_wechat_runtime(
            _settings(
                wechat_bridge_url="http://127.0.0.1:8787",
                wechat_notify_targets="secret-target",
            ),
            audit=InMemoryAuditLog(),
        )

    assert "格式错误" in str(error.value)
    assert "secret-target" not in str(error.value)


def test_wechat_builds_runtime_with_targets_and_notifier() -> None:
    runtime = build_wechat_runtime(
        _settings(
            wechat_bridge_url="http://127.0.0.1:8787",
            wechat_notify_targets="room:运营群,contact:老板",
        ),
        audit=InMemoryAuditLog(),
    )

    assert runtime is not None
    assert runtime.notifier is not None
    assert runtime.notifier.target_count == 2
    assert runtime.targets == (
        WechatTarget(kind=WechatTargetKind.ROOM, target="运营群"),
        WechatTarget(kind=WechatTargetKind.CONTACT, target="老板"),
    )


def test_wechat_invalid_bridge_url_fails_with_config_error() -> None:
    with pytest.raises(ConfigError, match="http://"):
        build_wechat_runtime(
            _settings(
                wechat_bridge_url="localhost:8787",
                wechat_notify_targets="room:运营群",
            ),
            audit=InMemoryAuditLog(),
        )


class FakeClient:
    def __init__(self) -> None:
        self.status_result = WechatBridgeStatus(
            ok=True, logged_in=True, ready=True, error=None
        )
        self.closed = False

    async def send(
        self, target: WechatTarget, text: str, *, request_id: str | None = None
    ) -> WechatSendResult:
        return WechatSendResult(ok=True, attempts=1, request_id=request_id or "x")

    async def status(self) -> WechatBridgeStatus:
        return self.status_result

    async def aclose(self) -> None:
        self.closed = True


def test_wechat_runtime_can_inject_fake_bridge() -> None:
    client = FakeClient()
    runtime = build_wechat_runtime(
        _settings(
            wechat_bridge_url="http://127.0.0.1:8787",
            wechat_notify_targets="room:运营群",
        ),
        audit=InMemoryAuditLog(),
        client=client,
    )

    assert runtime is not None
    assert runtime.client is client


def test_wechat_runtime_builds_command_dispatcher_when_machine_supplied() -> None:
    audit = InMemoryAuditLog()
    machine = SessionMachine(InMemorySessionStore(), audit)
    runtime = build_wechat_runtime(
        _settings(
            wechat_bridge_url="http://127.0.0.1:8787",
            wechat_notify_targets="room:运营群",
            wechat_admin_user_ids="admin-1,admin-2",
        ),
        audit=audit,
        machine=machine,
        client=FakeClient(),
    )

    assert runtime is not None
    assert runtime.dispatcher is not None
    assert runtime.dispatcher.admin_count == 2
    assert runtime.commands_ready is True


@pytest.mark.asyncio
async def test_wechat_runtime_enforces_recipient_whitelist_on_outbound_send() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"ok": True})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    runtime = build_wechat_runtime(
        _settings(
            wechat_bridge_url="http://127.0.0.1:8787",
            wechat_notify_targets="room:允许群",
        ),
        audit=InMemoryAuditLog(),
        http=http,
    )
    assert runtime is not None
    result = await runtime.client.send(
        WechatTarget(kind=WechatTargetKind.CONTACT, target="未在名单内"),
        "不应发出",
        request_id="allowlist-test",
    )
    await runtime.aclose()

    assert result.ok is False
    assert result.attempts == 0
    assert result.error == "target_not_allowed"
    assert calls == 0
