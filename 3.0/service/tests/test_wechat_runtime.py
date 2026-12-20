from __future__ import annotations

import pytest

from config import ConfigError, Settings
from core.audit import InMemoryAuditLog
from session.machine import SessionMachine
from session.store import InMemorySessionStore
from wechat.ports import WechatSendResult, WechatStatus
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


def test_wechat_admin_without_targets_fails_fast() -> None:
    with pytest.raises(ConfigError, match="WECHAT_NOTIFY_TARGETS"):
        build_wechat_runtime(
            _settings(wechat_admin_user_ids="admin-1"),
            audit=InMemoryAuditLog(),
        )


def test_wechat_invalid_target_fails_without_echoing_identifier() -> None:
    with pytest.raises(ConfigError) as error:
        build_wechat_runtime(
            _settings(wechat_notify_targets="secret-target"),
            audit=InMemoryAuditLog(),
        )

    assert "格式错误" in str(error.value)
    assert "secret-target" not in str(error.value)


def test_wechat_builds_runtime_with_targets_and_notifier() -> None:
    runtime = build_wechat_runtime(
        _settings(wechat_notify_targets="room:运营群,contact:老板"),
        audit=InMemoryAuditLog(),
        pc_driver=FakeDriver(),
    )

    assert runtime is not None
    assert runtime.notifier is not None
    assert runtime.notifier.target_count == 2
    assert runtime.targets == (
        WechatTarget(kind=WechatTargetKind.ROOM, target="运营群"),
        WechatTarget(kind=WechatTargetKind.CONTACT, target="老板"),
    )


class FakeDriver:
    async def probe(self) -> object:
        raise AssertionError("probe 不应被调用")

    async def send_text(self, *, who: str, text: str) -> object:
        raise AssertionError("send_text 不应被调用")

    async def send_image(self, *, who: str, path: str) -> object:
        raise AssertionError("send_image 不应被调用")

    async def save_image(self, *, who: str, local_id: int, save_dir: str) -> object:
        raise AssertionError("save_image 不应被调用")

    async def aclose(self) -> None:
        return None


class FakeClient:
    def __init__(self) -> None:
        self.status_result = WechatStatus(ok=True, logged_in=True, ready=True)
        self.closed = False

    async def send(
        self,
        target: WechatTarget,
        text: str,
        *,
        request_id: str | None = None,
        urgent: bool = False,
    ) -> WechatSendResult:
        del urgent
        return WechatSendResult(ok=True, attempts=1, request_id=request_id or "x")

    async def status(self) -> WechatStatus:
        return self.status_result

    async def aclose(self) -> None:
        self.closed = True


def test_wechat_runtime_can_inject_fake_client() -> None:
    client = FakeClient()
    runtime = build_wechat_runtime(
        _settings(wechat_notify_targets="room:运营群"),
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
