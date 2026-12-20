from __future__ import annotations

import pytest

from wechat.targets import WechatTarget, WechatTargetKind
from wechat_pc import PcImageSave, PcSendOutcome, PcWechatClient, SendGuard
from wechat_pc.guard import GuardPolicy

ROOM = WechatTarget(kind=WechatTargetKind.ROOM, target="运营群")


class FakeDriver:
    def __init__(self) -> None:
        self.images: list[tuple[str, str]] = []
        self.saves: list[tuple[str, int, str]] = []

    async def probe(self) -> object:
        raise AssertionError("probe 不应被调用")

    async def send_text(self, *, who: str, text: str) -> PcSendOutcome:
        raise AssertionError("send_text 不应被调用")

    async def send_image(self, *, who: str, path: str) -> PcSendOutcome:
        self.images.append((who, path))
        return PcSendOutcome(ok=True, verified=True)

    async def save_image(self, *, who: str, local_id: int, save_dir: str) -> PcImageSave:
        self.saves.append((who, local_id, save_dir))
        return PcImageSave(ok=True, path=f"{save_dir}/{who}_{local_id}.jpg")

    async def aclose(self) -> None:
        return None


@pytest.mark.asyncio
async def test_send_image_to_whitelisted_target() -> None:
    driver = FakeDriver()
    client = PcWechatClient(driver=driver, targets=(ROOM,))

    result = await client.send_image(ROOM, r"D:\图\效果图.jpg")

    assert result.ok is True
    assert driver.images == [("运营群", r"D:\图\效果图.jpg")]


@pytest.mark.asyncio
async def test_send_image_outside_whitelist_is_rejected() -> None:
    driver = FakeDriver()
    client = PcWechatClient(driver=driver, targets=(ROOM,))
    other = WechatTarget(kind=WechatTargetKind.CONTACT, target="陌生人")

    result = await client.send_image(other, r"D:\图\效果图.jpg")

    assert result.ok is False
    assert result.attempts == 0
    assert result.error == "target_not_allowed"
    assert driver.images == []


@pytest.mark.asyncio
async def test_save_image_passes_local_id_and_dir() -> None:
    driver = FakeDriver()
    client = PcWechatClient(driver=driver, targets=(ROOM,))

    saved = await client.save_image(ROOM, 42, r"D:\downloads")

    assert saved.ok is True
    assert saved.path == r"D:\downloads/运营群_42.jpg"
    assert driver.saves == [("运营群", 42, r"D:\downloads")]


@pytest.mark.asyncio
async def test_save_image_outside_whitelist_is_rejected() -> None:
    driver = FakeDriver()
    client = PcWechatClient(driver=driver, targets=(ROOM,))
    other = WechatTarget(kind=WechatTargetKind.CONTACT, target="陌生人")

    saved = await client.save_image(other, 42, r"D:\downloads")

    assert saved.ok is False
    assert saved.error == "target_not_allowed"
    assert driver.saves == []


@pytest.mark.asyncio
async def test_image_send_respects_cooldown() -> None:
    driver = FakeDriver()
    guard = SendGuard(GuardPolicy(min_interval_seconds=30.0, quiet_hours=""))
    client = PcWechatClient(driver=driver, targets=(ROOM,), guard=guard)

    first = await client.send_image(ROOM, r"D:\图\a.jpg")
    second = await client.send_image(ROOM, r"D:\图\b.jpg")

    assert first.ok is True
    assert second.ok is False
    assert second.error == "target_cooldown"
    assert len(driver.images) == 1
