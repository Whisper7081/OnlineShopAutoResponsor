from __future__ import annotations

from datetime import datetime

import pytest

from wechat.targets import WechatTarget, WechatTargetKind
from wechat_pc import PcSendOutcome, PcWechatClient, SendGuard
from wechat_pc.guard import GuardPolicy, parse_quiet_hours

ROOM = WechatTarget(kind=WechatTargetKind.ROOM, target="运营群")
CONTACT = WechatTarget(kind=WechatTargetKind.CONTACT, target="老板")


class Clock:
    def __init__(self, *, wall: datetime | None = None, now: float = 1000.0) -> None:
        self.now = now
        self.wall = wall or datetime(2026, 12, 20, 12, 0)

    def __call__(self) -> float:
        return self.now

    def tick(self, seconds: float) -> None:
        self.now += seconds


def _guard(clock: Clock, **overrides: object) -> SendGuard:
    values: dict[str, object] = {"quiet_hours": ""}
    values.update(overrides)
    return SendGuard(GuardPolicy(**values), clock=clock, wall_clock=lambda: clock.wall)


def test_per_target_cooldown_blocks_second_send() -> None:
    clock = Clock()
    guard = _guard(clock)

    assert guard.check(ROOM, "第一条") is None
    guard.record_success(ROOM, "第一条")
    assert guard.check(ROOM, "第二条") == "target_cooldown"

    clock.tick(31)
    assert guard.check(ROOM, "第二条") is None


def test_per_minute_rate_limit() -> None:
    clock = Clock()
    guard = _guard(clock, min_interval_seconds=0.0, max_per_minute=2)

    guard.record_success(ROOM, "a")
    guard.record_success(CONTACT, "b")

    assert guard.check(ROOM, "c") == "rate_limited"


def test_daily_limit() -> None:
    clock = Clock()
    guard = _guard(
        clock, min_interval_seconds=0.0, max_per_minute=100, max_per_day=2
    )

    guard.record_success(ROOM, "a")
    guard.record_success(CONTACT, "b")

    assert guard.check(ROOM, "c") == "daily_limit"


def test_duplicate_text_is_suppressed_per_target() -> None:
    clock = Clock()
    guard = _guard(clock, min_interval_seconds=0.0, max_per_minute=100)

    guard.record_success(ROOM, "已为您登记")

    assert guard.check(ROOM, "已为您登记") == "duplicate_text"
    assert guard.check(ROOM, "稍等，我确认一下") is None
    assert guard.check(CONTACT, "已为您登记") is None


def test_quiet_hours_block_sends_at_night() -> None:
    clock = Clock(wall=datetime(2026, 12, 20, 23, 30))
    guard = _guard(clock, quiet_hours="23:00-08:00")

    assert guard.check(ROOM, "夜间不打扰") == "quiet_hours"

    clock.wall = datetime(2026, 12, 20, 12, 0)
    assert guard.check(ROOM, "白天可以") is None


def test_breaker_opens_after_repeated_failures() -> None:
    clock = Clock()
    guard = _guard(clock, breaker_failures=3, breaker_cooldown_seconds=900)

    guard.record_failure()
    guard.record_failure()
    guard.record_failure()

    assert guard.check(ROOM, "熔断中") == "send_circuit_open"

    clock.tick(901)
    assert guard.check(ROOM, "恢复") is None


def test_urgent_bypasses_quiet_hours() -> None:
    clock = Clock(wall=datetime(2026, 12, 20, 23, 30))
    guard = _guard(clock, quiet_hours="23:00-08:00")

    assert guard.check(ROOM, "告警") == "quiet_hours"
    assert guard.check(ROOM, "告警", urgent=True) is None


def test_urgent_bypasses_target_cooldown_and_dedupe() -> None:
    clock = Clock()
    guard = _guard(clock, min_interval_seconds=30.0, dedupe_seconds=600.0)
    guard.record_success(ROOM, "同一句话")

    assert guard.check(ROOM, "同一句话") == "target_cooldown"
    assert guard.check(ROOM, "同一句话", urgent=True) is None


def test_parse_quiet_hours_rejects_invalid_format() -> None:
    assert parse_quiet_hours("") is None
    assert parse_quiet_hours("23:00-08:00") == (1380, 480)
    with pytest.raises(ValueError, match="HH:MM-HH:MM"):
        parse_quiet_hours("晚上")
    with pytest.raises(ValueError, match="HH:MM-HH:MM"):
        parse_quiet_hours("25:00-08:00")


class FakeDriver:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def probe(self) -> object:
        raise AssertionError("probe 不应被调用")

    async def send_text(self, *, who: str, text: str) -> PcSendOutcome:
        self.calls.append((who, text))
        return PcSendOutcome(ok=True, verified=True)

    async def aclose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_client_returns_guard_reason_without_calling_driver() -> None:
    clock = Clock()
    driver = FakeDriver()
    guard = _guard(clock)
    client = PcWechatClient(driver=driver, targets=(ROOM,), guard=guard)

    first = await client.send(ROOM, "第一条")
    second = await client.send(ROOM, "第二条")

    assert first.ok is True
    assert second.ok is False
    assert second.attempts == 0
    assert second.error == "target_cooldown"
    assert driver.calls == [("运营群", "第一条")]
