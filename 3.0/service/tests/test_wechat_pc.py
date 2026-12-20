from __future__ import annotations

import pytest

from config import ConfigError, Settings
from core.audit import InMemoryAuditLog
from session.machine import SessionMachine
from session.store import InMemorySessionStore
from wechat.ports import WechatStatus
from wechat.runtime import build_wechat_runtime
from wechat.targets import WechatTarget, WechatTargetKind
from wechat_pc import (
    GuardPolicy,
    HumanPacer,
    PacingPolicy,
    PcProbe,
    PcSendOutcome,
    PcWechatClient,
    SendGuard,
)

ROOM = WechatTarget(kind=WechatTargetKind.ROOM, target="运营群")


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "llm_api_key": "test-key",
        "llm_base_url": "http://llm.invalid/v1",
        "llm_model": "test-model",
    }
    values.update(overrides)
    return Settings(**values)


class FakeDriver:
    def __init__(
        self,
        *,
        probe: PcProbe | None = None,
        outcome: PcSendOutcome | None = None,
    ) -> None:
        self.probe_result = probe or PcProbe(ok=True, logged_in=True, ready=True)
        self.send_outcome = outcome or PcSendOutcome(ok=True, verified=True)
        self.calls: list[tuple[str, str]] = []
        self.closed = False

    async def probe(self) -> PcProbe:
        return self.probe_result

    async def send_text(self, *, who: str, text: str) -> PcSendOutcome:
        self.calls.append((who, text))
        return self.send_outcome

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_pc_client_sends_to_whitelisted_target() -> None:
    driver = FakeDriver()
    client = PcWechatClient(driver=driver, targets=(ROOM,))

    result = await client.send(ROOM, "你好", request_id="req-1")

    assert result.ok is True
    assert result.attempts == 1
    assert result.request_id == "req-1"
    assert driver.calls == [("运营群", "你好")]


@pytest.mark.asyncio
async def test_pc_client_rejects_target_outside_whitelist() -> None:
    driver = FakeDriver()
    client = PcWechatClient(driver=driver, targets=(ROOM,))
    other = WechatTarget(kind=WechatTargetKind.CONTACT, target="未在名单内")

    result = await client.send(other, "不应发出")

    assert result.ok is False
    assert result.attempts == 0
    assert result.error == "target_not_allowed"
    assert driver.calls == []


@pytest.mark.asyncio
async def test_pc_client_propagates_driver_failure() -> None:
    driver = FakeDriver(outcome=PcSendOutcome(ok=False, error="pc_send_unconfirmed"))
    client = PcWechatClient(driver=driver, targets=(ROOM,))

    result = await client.send(ROOM, "hi")

    assert result.ok is False
    assert result.error == "pc_send_unconfirmed"


@pytest.mark.asyncio
async def test_pc_client_status() -> None:
    probe = PcProbe(ok=False, logged_in=False, ready=False, error="pc_client_unavailable")
    driver = FakeDriver(probe=probe)
    client = PcWechatClient(driver=driver, targets=(ROOM,))

    status = await client.status()
    assert status == WechatStatus(
        ok=False, logged_in=False, ready=False, error="pc_client_unavailable"
    )


def test_pc_runtime_uses_pc_client() -> None:
    runtime = build_wechat_runtime(
        _settings(wechat_notify_targets="room:运营群"),
        audit=InMemoryAuditLog(),
        pc_driver=FakeDriver(),
    )

    assert runtime is not None
    assert isinstance(runtime.client, PcWechatClient)
    assert runtime.notifier is not None


def test_pc_runtime_requires_targets_when_admin_configured() -> None:
    with pytest.raises(ConfigError, match="WECHAT_NOTIFY_TARGETS"):
        build_wechat_runtime(
            _settings(wechat_admin_user_ids="admin-1"),
            audit=InMemoryAuditLog(),
            pc_driver=FakeDriver(),
        )


class FakeIntentParser:
    async def parse(self, text: str) -> None:
        raise AssertionError("本用例不解析消息")


def test_wechat_runtime_enables_natural_language_by_default() -> None:
    runtime = build_wechat_runtime(
        _settings(wechat_notify_targets="room:运营群"),
        audit=InMemoryAuditLog(),
        machine=SessionMachine(InMemorySessionStore(), InMemoryAuditLog()),
        pc_driver=FakeDriver(),
        intent_parser=FakeIntentParser(),
    )

    assert runtime is not None
    assert runtime.dispatcher is not None
    assert runtime.dispatcher.natural_language_enabled is True


@pytest.mark.asyncio
async def test_urgent_send_skips_pacing_and_cooldown() -> None:
    delays: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        delays.append(seconds)

    guard = SendGuard(GuardPolicy(min_interval_seconds=30.0, quiet_hours=""))
    pacer = HumanPacer(
        PacingPolicy(
            base_delay_seconds=10.0,
            per_char_seconds=0.0,
            jitter_ratio=0.0,
            long_pause_probability=0.0,
            active_hours="",
        )
    )
    driver = FakeDriver()
    client = PcWechatClient(
        driver=driver, targets=(ROOM,), guard=guard, pacer=pacer, sleep=fake_sleep
    )

    first = await client.send(ROOM, "普通回复")
    second = await client.send(ROOM, "捞人告警", urgent=True)

    assert first.ok is True
    assert second.ok is True
    assert delays == [10.0]
    assert driver.calls == [("运营群", "普通回复"), ("运营群", "捞人告警")]
