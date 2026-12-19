from __future__ import annotations

import pytest

from core.audit import InMemoryAuditLog
from scripts import wechat_check
from wechat.bridge import WechatBridgeStatus, WechatSendResult
from wechat.targets import WechatTarget, WechatTargetKind


class _FakeClient:
    def __init__(self, results: list[bool]) -> None:
        self._results = list(results)
        self.sent: list[tuple[WechatTarget, str]] = []

    async def send(
        self, target: WechatTarget, text: str, *, request_id: str | None = None
    ) -> WechatSendResult:
        self.sent.append((target, text))
        ok = self._results.pop(0)
        return WechatSendResult(
            ok=ok,
            attempts=1,
            request_id=request_id or "test-request",
            error=None if ok else "send_failed",
        )

    async def status(self) -> WechatBridgeStatus:
        return WechatBridgeStatus(ok=True, logged_in=True, ready=True)

    async def aclose(self) -> None:
        return None


class _FakeRuntime:
    def __init__(self, results: list[bool]) -> None:
        self.client = _FakeClient(results)
        self.targets = (
            WechatTarget(kind=WechatTargetKind.ROOM, target="secret-room"),
            WechatTarget(kind=WechatTargetKind.CONTACT, target="secret-contact"),
        )
        self.closed = False

    async def status(self) -> WechatBridgeStatus:
        return WechatBridgeStatus(ok=True, logged_in=True, ready=True)

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_check_send_reports_results_without_echoing_targets(
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime = _FakeRuntime([True, True])
    audit = InMemoryAuditLog()

    assert await wechat_check._send(runtime, "自检文本", audit) is True

    output = capsys.readouterr().out
    assert "2/2" in output
    assert "secret-room" not in output
    assert "secret-contact" not in output
    assert [target.target for target, _ in runtime.client.sent] == [
        "secret-room",
        "secret-contact",
    ]
    assert audit.events() == ["wechat.selftest", "wechat.selftest"]
    assert all(entry.target == "" for entry in audit.entries)
    assert "secret-room" not in str(audit.entries)


@pytest.mark.asyncio
async def test_check_send_fails_when_any_target_fails(capsys: pytest.CaptureFixture[str]) -> None:
    runtime = _FakeRuntime([True, False])
    audit = InMemoryAuditLog()

    assert await wechat_check._send(runtime, "自检文本", audit) is False

    output = capsys.readouterr().out
    assert "1/2" in output
    assert "send_failed" in output
    assert audit.events() == ["wechat.selftest", "wechat.selftest.failed"]
