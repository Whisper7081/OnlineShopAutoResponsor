"""企业微信智能机器人接入自检。

用法（在 ``service/`` 目录下）：

    uv run python scripts/wecom_check.py
    uv run python scripts/wecom_check.py --watch 60
    uv run python scripts/wecom_check.py --send "企微自检"

脚本不会打印 Bot Secret、webhook URL 或请求 token。
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys
from pathlib import Path

_SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(_SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICE_ROOT))

from config import ConfigError, Settings, get_settings  # noqa: E402
from core.audit import AuditEntry, AuditSink  # noqa: E402
from wecom.client import WecomClient  # noqa: E402
from wecom.events import parse_message  # noqa: E402
from wecom.gateway import WecomGateway  # noqa: E402

MAX_WATCH_SECONDS = 300.0


def _say(message: str) -> None:
    print(message, flush=True)


def _mask(value: str) -> str:
    value = value.strip()
    if len(value) <= 6:
        return value[:2] + "***" if value else "未配置"
    return f"{value[:4]}***{value[-2:]}"


class ConsoleAudit(AuditSink):
    def write(self, entry: AuditEntry) -> None:
        if entry.event.startswith("wecom.ws."):
            _say(f"  [ws] {entry.event}: {entry.summary}")


def _gateway(settings: Settings, audit: AuditSink) -> WecomGateway:
    return WecomGateway(
        bot_id=settings.wecom_bot_id,
        secret=settings.wecom_bot_secret.get_secret_value(),
        audit=audit,
        url=settings.wecom_ws_url,
        heartbeat_seconds=settings.wecom_ws_heartbeat_seconds,
        timeout=settings.wecom_send_timeout_seconds,
    )


async def _wait_connected(gateway: WecomGateway, seconds: float) -> bool:
    deadline = asyncio.get_running_loop().time() + max(1.0, seconds)
    while asyncio.get_running_loop().time() < deadline:
        if gateway.connected:
            return True
        await asyncio.sleep(0.1)
    return False


async def _watch(settings: Settings, audit: AuditSink, seconds: float) -> bool:
    budget = min(max(seconds, 1.0), MAX_WATCH_SECONDS)
    gateway = _gateway(settings, audit)
    task = asyncio.create_task(gateway.run(), name="wecom-check-gateway")
    try:
        _say(f"1) 等待企微长连接，最多 {budget:.0f}s …")
        if not await _wait_connected(gateway, budget):
            _say("   ✗ 长连接未建立，请检查 BotID、Secret 和网络")
            return False
        _say("   ✓ 长连接已建立；请在目标群 @机器人 发送一条消息")
        async def consume() -> bool:
            async for payload in gateway.events():
                event = parse_message(
                    payload,
                    target_chat_id=settings.wecom_target_chat_id,
                    bot_id=settings.wecom_bot_id,
                )
                if event is None:
                    continue
                _say("   ✓ 收到目标群消息：")
                _say(f"     chatid    = {_mask(event.conversation_id)}")
                _say(f"     userid    = {_mask(event.sender_id)}")
                _say(f"     内容      = {event.text[:80]}")
                _say("     userid 可填入 WECOM_ADMIN_USER_IDS")
                return True
            return False
        try:
            return await asyncio.wait_for(consume(), timeout=budget)
        except TimeoutError:
            _say("   ✗ 超时未收到目标群消息，请确认机器人已进群且消息带 @")
            return False
    finally:
        gateway.stop()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


async def _send(settings: Settings, audit: AuditSink, text: str) -> bool:
    gateway = _gateway(settings, audit)
    task = asyncio.create_task(gateway.run(), name="wecom-check-gateway")
    try:
        _say(f"2) 向目标群 {_mask(settings.wecom_target_chat_id)} 发送测试消息 …")
        if not await _wait_connected(gateway, settings.wecom_send_timeout_seconds * 2):
            _say("   ✗ 长连接未建立，无法发送")
            return False
        client = WecomClient(
            gateway=gateway,
            audit=audit,
            max_attempts=settings.wecom_max_send_attempts,
            timeout=settings.wecom_send_timeout_seconds,
        )
        outcome = await client.send_markdown(settings.wecom_target_chat_id, text)
        if outcome.ok:
            _say("   ✓ 发送成功")
            return True
        _say(f"   ✗ 发送失败：{outcome.error or '未知错误'}")
        return False
    finally:
        gateway.stop()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="企业微信智能机器人接入自检")
    parser.add_argument("--watch", type=float, default=0.0, metavar="SECONDS")
    parser.add_argument("--send", metavar="TEXT", default=None)
    return parser.parse_args(argv)


async def _run(settings: Settings, args: argparse.Namespace) -> int:
    _say("企业微信智能机器人接入自检")
    _say(f"  BotID       = {_mask(settings.wecom_bot_id)}")
    secret_state = "已配置" if settings.wecom_bot_secret.get_secret_value() else "未配置"
    _say(f"  Bot Secret  = {secret_state}")
    _say(f"  目标群      = {_mask(settings.wecom_target_chat_id)}")
    _say(f"  管理员      = {len(settings.wecom_admin_ids)} 人")
    audit = ConsoleAudit()
    if args.watch > 0:
        return 0 if await _watch(settings, audit, float(args.watch)) else 1
    if args.send:
        return 0 if await _send(settings, audit, str(args.send)) else 1
    _say("配置完整，未执行网络操作。使用 --watch 或 --send 继续。")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(list(sys.argv[1:] if argv is None else argv))
    try:
        settings = get_settings()
        settings.require_wecom()
        if not settings.wecom_bot_configured:
            raise ConfigError("未配置 WECOM_BOT_ID、WECOM_BOT_SECRET、WECOM_TARGET_CHAT_ID")
    except ConfigError as exc:
        _say(f"配置不完整：{exc}")
        return 1
    try:
        return asyncio.run(_run(settings, args))
    except KeyboardInterrupt:
        _say("已中断。")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
