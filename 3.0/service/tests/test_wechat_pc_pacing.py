from __future__ import annotations

import random
from datetime import datetime

import pytest

from wechat.targets import WechatTarget, WechatTargetKind
from wechat_pc import HumanPacer, PacingPolicy, PcSendOutcome, PcWechatClient
from wechat_pc.pacing import parse_active_hours

ROOM = WechatTarget(kind=WechatTargetKind.ROOM, target="运营群")


class Clock:
    def __init__(self, wall: datetime) -> None:
        self.wall = wall

    def __call__(self) -> datetime:
        return self.wall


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


def test_delay_grows_with_text_length() -> None:
    policy = PacingPolicy(
        base_delay_seconds=5.0,
        per_char_seconds=0.1,
        jitter_ratio=0.0,
        long_pause_probability=0.0,
        active_hours="",
    )
    pacer = HumanPacer(policy)

    assert pacer.delay_for("") == pytest.approx(5.0)
    assert pacer.delay_for("回复十一个字左右的内容") == pytest.approx(5.0 + 11 * 0.1)


def test_delay_is_clamped_and_never_negative() -> None:
    policy = PacingPolicy(
        base_delay_seconds=100.0,
        per_char_seconds=1.0,
        max_delay_seconds=45.0,
        jitter_ratio=0.0,
        long_pause_probability=0.0,
        active_hours="",
    )
    pacer = HumanPacer(policy)

    assert pacer.delay_for("任意文本") == 45.0


def test_jitter_stays_within_ratio() -> None:
    policy = PacingPolicy(
        base_delay_seconds=10.0,
        per_char_seconds=0.0,
        jitter_ratio=0.3,
        long_pause_probability=0.0,
        active_hours="",
    )
    pacer = HumanPacer(policy, rng=random.Random(7))

    for _ in range(50):
        delay = pacer.delay_for("x")
        assert 7.0 <= delay <= 13.0


def test_disabled_pacing_returns_zero() -> None:
    pacer = HumanPacer(PacingPolicy(enabled=False))

    assert pacer.delay_for("任意文本") == 0.0
    assert pacer.should_skip() is False


def test_typing_speed_matches_120_chars_per_minute() -> None:
    policy = PacingPolicy(
        base_delay_seconds=0.0,
        per_char_seconds=0.5,
        jitter_ratio=0.0,
        long_pause_probability=0.0,
        active_hours="",
    )
    pacer = HumanPacer(policy)

    # 0.5s/字 = 120 字/分钟
    assert pacer.delay_for("字" * 100) == pytest.approx(50.0)


def test_long_pause_is_inserted_by_probability() -> None:
    policy = PacingPolicy(
        base_delay_seconds=3.0,
        per_char_seconds=0.0,
        jitter_ratio=0.0,
        long_pause_probability=1.0,
        long_pause_seconds=45.0,
        max_delay_seconds=90.0,
        active_hours="",
    )
    pacer = HumanPacer(policy)

    assert pacer.delay_for("x") == pytest.approx(48.0)


def test_active_hours_window() -> None:
    policy = PacingPolicy(active_hours="09:00-12:00,13:30-18:00")
    inside = HumanPacer(policy, wall_clock=Clock(datetime(2026, 12, 20, 10, 0)))
    lunch = HumanPacer(policy, wall_clock=Clock(datetime(2026, 12, 20, 12, 30)))
    evening = HumanPacer(policy, wall_clock=Clock(datetime(2026, 12, 20, 21, 0)))

    assert inside.in_active_hours() is True
    assert lunch.in_active_hours() is False
    assert evening.in_active_hours() is False


def test_skip_probability() -> None:
    always = HumanPacer(PacingPolicy(skip_probability=1.0), rng=random.Random(1))
    never = HumanPacer(PacingPolicy(skip_probability=0.0), rng=random.Random(1))

    assert always.should_skip() is True
    assert never.should_skip() is False


def test_parse_active_hours_rejects_invalid_format() -> None:
    assert parse_active_hours("") == []
    assert parse_active_hours("09:00-12:00,13:30-18:00") == [(540, 720), (810, 1080)]
    with pytest.raises(ValueError, match="HH:MM-HH:MM"):
        parse_active_hours("上午")


@pytest.mark.asyncio
async def test_client_waits_before_sending() -> None:
    delays: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        delays.append(seconds)

    pacer = HumanPacer(
        PacingPolicy(
            base_delay_seconds=2.0,
            per_char_seconds=0.0,
            jitter_ratio=0.0,
            long_pause_probability=0.0,
            active_hours="",
        )
    )
    driver = FakeDriver()
    client = PcWechatClient(driver=driver, targets=(ROOM,), pacer=pacer, sleep=fake_sleep)

    result = await client.send(ROOM, "你好")

    assert result.ok is True
    assert delays == [2.0]
    assert driver.calls == [("运营群", "你好")]


@pytest.mark.asyncio
async def test_client_refuses_outside_active_hours() -> None:
    pacer = HumanPacer(
        PacingPolicy(active_hours="09:00-12:00"),
        wall_clock=Clock(datetime(2026, 12, 20, 22, 0)),
    )
    driver = FakeDriver()
    client = PcWechatClient(driver=driver, targets=(ROOM,), pacer=pacer)

    result = await client.send(ROOM, "深夜回复")

    assert result.ok is False
    assert result.attempts == 0
    assert result.error == "outside_active_hours"
    assert driver.calls == []
