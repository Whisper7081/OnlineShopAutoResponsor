"""QQ Bot 接入自检（一条命令验证凭据、抓 group_openid / 管理员 openid）。

用法（在 `service/` 目录下）：

    uv run python scripts/qq_check.py                  # 只校验配置 + 取 access_token
    uv run python scripts/qq_check.py --watch 60       # 连官方 WebSocket 收真实群事件，
                                                       # 打印 group_openid 与发送者 openid
    uv run python scripts/qq_check.py --send "自检"     # 向目标群发一条测试消息

安全约定：
- 只读 `service/.env` / 环境变量，**不打印 AppSecret，也不打印 access_token**；
- 退出码：0 = 通过，1 = 配置或网络问题，2 = 凭据被平台拒绝（AppID/AppSecret 不对）。

本脚本不落任何数据，只是把 `qq.token` / `qq.gateway` / `qq.client` 串起来跑一遍，
常用于首次接入时确认「凭据对不对 / 机器人是否收到群消息 / 能不能发出去」。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# 直接 `python scripts/qq_check.py` 运行时，sys.path[0] 是 scripts/，
# 需要把 service/ 补进来才能 import config / qq。
_SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(_SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICE_ROOT))

import httpx  # noqa: E402  —— 上面的 sys.path 引导必须先执行

from config import ConfigError, Settings, get_settings  # noqa: E402
from core.audit import AuditEntry, AuditSink  # noqa: E402
from qq.client import HttpQQBotClient  # noqa: E402
from qq.events import GROUP_MESSAGE_EVENT_TYPES, parse_command_event  # noqa: E402
from qq.gateway import INTENT_GROUP_AND_C2C, QQGateway  # noqa: E402
from qq.models import QQWebhookEvent  # noqa: E402
from qq.token import AccessTokenError, AccessTokenManager  # noqa: E402

#: 单次等待/请求的上限，避免自检脚本卡死。
MAX_WATCH_SECONDS = 300.0
MASK_KEEP_HEAD = 4
MASK_KEEP_TAIL = 2


def _mask(value: str) -> str:
    """只保留首尾几位，避免把完整标识写进终端历史。"""
    if len(value) <= MASK_KEEP_HEAD + MASK_KEEP_TAIL:
        return value[:2] + "***"
    return f"{value[:MASK_KEEP_HEAD]}***{value[-MASK_KEEP_TAIL:]}"


def _say(message: str) -> None:
    print(message, flush=True)


class ConsoleAudit(AuditSink):
    """把连接生命周期审计打到终端（内容不含密钥/ token）。"""

    def write(self, entry: AuditEntry) -> None:
        if entry.event.startswith("qq.ws."):
            _say(f"  [ws] {entry.event}: {entry.summary}")


def _build_token_manager(
    settings: Settings, http: httpx.AsyncClient, audit: AuditSink
) -> AccessTokenManager:
    return AccessTokenManager(
        appid=settings.qq_bot_appid,
        secret=settings.qq_bot_secret.get_secret_value(),
        token_url=settings.qq_token_url,
        http=http,
        refresh_margin=settings.qq_token_refresh_margin_seconds,
        audit=audit,
    )


async def _check_token(
    settings: Settings, http: httpx.AsyncClient, audit: AuditSink
) -> AccessTokenManager | None:
    _say("1) 取 access_token …")
    tokens = _build_token_manager(settings, http, audit)
    try:
        await tokens.get()
    except AccessTokenError as exc:
        _say(f"   ✗ 失败：{exc}")
        _say("   → 检查 AppID/AppSecret 是否正确、IP 白名单是否包含本机出口 IP，")
        _say("     以及网络能否访问 bots.qq.com")
        return None
    _say("   ✓ 取 token 成功（已缓存，不再打印 token 本身）")
    return tokens


async def _watch_events(
    settings: Settings,
    tokens: AccessTokenManager,
    audit: AuditSink,
    seconds: float,
) -> bool:
    _say(f"2) 连接 WebSocket 网关，最多等待 {seconds:.0f}s 收一条群消息 …")
    _say("   → 请在目标群里 @机器人 发一句话（例如 /help）")
    gateway = QQGateway(
        token_provider=tokens,
        audit=audit,
        url=settings.qq_ws_url,
        intents=settings.qq_ws_intents or INTENT_GROUP_AND_C2C,
    )
    budget = max(1.0, min(seconds, MAX_WATCH_SECONDS))

    async def consume() -> bool:
        ready = False
        async for event in gateway.events():
            if event.op != 0:
                continue
            if event.event_type == "READY":
                ready = True
                _say("   ✓ 已连上网关（READY），开始等群消息")
                continue
            if event.event_type not in GROUP_MESSAGE_EVENT_TYPES:
                continue
            payload = QQWebhookEvent(
                op=0, t=event.event_type, id=event.event_id, d=dict(event.data)
            )
            command = parse_command_event(payload)
            if command is None:
                continue
            _say("   ✓ 收到群消息：")
            _say(f"     group_openid  = {command.group_openid}")
            _say("                     ↑ 填 QQ_TARGET_GROUP_OPENID")
            _say(f"     发送者 openid = {command.sender_id}")
            _say("                     ↑ 填 QQ_ADMIN_USER_IDS")
            _say(f"     内容          = {command.text[:80]}")
            if command.group_openid == settings.qq_target_group_openid:
                _say("     （与当前 .env 的 QQ_TARGET_GROUP_OPENID 一致）")
            else:
                _say("     （与当前 .env 不一致，请按上面的值更新后重启服务）")
            return True
        if not ready:
            _say("   ✗ 网关未进入 READY 就断开了，看上面的 [ws] 审计排查")
        return False

    try:
        received = await asyncio.wait_for(consume(), timeout=budget)
    except TimeoutError:
        _say("   ✗ 超时没收到群消息，请确认：")
        _say("     - 机器人已被添加进目标群（群设置 → 群机器人）")
        _say("     - 消息是 @机器人 发的（普通群聊不会推给机器人）")
        _say(f"     - QQ_WS_INTENTS 含群聊位（当前 {settings.qq_ws_intents}，应为 33554432）")
        return False
    finally:
        gateway.stop()
    return received


async def _send_test(
    settings: Settings,
    tokens: AccessTokenManager,
    http: httpx.AsyncClient,
    audit: AuditSink,
    text: str,
) -> bool:
    _say(f"3) 向目标群 {_mask(settings.qq_target_group_openid)} 发一条测试消息 …")
    client = HttpQQBotClient(
        api_base=settings.qq_api_base,
        group_openid=settings.qq_target_group_openid,
        token_manager=tokens,
        http=http,
        audit=audit,
        max_attempts=settings.qq_max_send_attempts,
        text_limit=settings.qq_notify_text_limit,
        timeout=settings.qq_send_timeout_seconds,
    )
    try:
        outcome = await client.send_group_message(text)
    finally:
        await client.aclose()
    if outcome.ok:
        message_id = outcome.message_id or "未返回"
        _say(f"   ✓ 发送成功（message_id={message_id}，尝试 {outcome.attempts} 次）")
        return True
    _say(f"   ✗ 发送失败（尝试 {outcome.attempts} 次）：{outcome.error}")
    _say("   → 常见原因：IP 白名单、主动消息额度用尽、机器人未进群或群已解散")
    return False


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="QQ Bot 接入自检（不打印任何密钥）")
    parser.add_argument(
        "--watch",
        type=float,
        default=0.0,
        metavar="SECONDS",
        help=f"连 WebSocket 收一条群消息并打印 openid（最多 {MAX_WATCH_SECONDS:.0f}s）",
    )
    parser.add_argument("--send", metavar="TEXT", default=None, help="向目标群发一条测试消息")
    return parser.parse_args(argv)


async def _run(settings: Settings, args: argparse.Namespace) -> int:
    _say("QQ Bot 接入自检")
    _say(f"  AppID         = {_mask(settings.qq_bot_appid)}")
    secret_state = "已配置" if settings.qq_bot_secret.get_secret_value() else "未配置"
    _say(f"  AppSecret     = {secret_state}")
    _say(f"  目标群 openid = {_mask(settings.qq_target_group_openid)}")
    _say(f"  管理员白名单  = {len(settings.qq_admin_ids)} 人")
    _say(f"  发消息域名    = {settings.qq_api_base}")
    _say(f"  WebSocket     = {settings.qq_ws_url}（QQ_WS_ENABLED={settings.qq_ws_enabled}）")

    audit = ConsoleAudit()
    timeout = httpx.Timeout(settings.qq_send_timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as http:
        tokens = await _check_token(settings, http, audit)
        if tokens is None:
            return 2
        ok = True
        if args.watch > 0:
            ok = await _watch_events(settings, tokens, audit, float(args.watch)) and ok
        if args.send:
            ok = await _send_test(settings, tokens, http, audit, str(args.send)) and ok
    if ok:
        _say("结论：自检通过。")
        return 0
    _say("结论：存在未通过项，见上面输出。")
    return 1


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(list(sys.argv[1:] if argv is None else argv))
    try:
        settings = get_settings()
        settings.require_qq()
    except ConfigError as exc:
        _say(f"配置不完整：{exc}")
        _say("→ 先把 QQ_BOT_APPID / QQ_BOT_SECRET / QQ_TARGET_GROUP_OPENID 填进 service/.env")
        return 1
    try:
        return asyncio.run(_run(settings, args))
    except KeyboardInterrupt:
        _say("已中断。")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
