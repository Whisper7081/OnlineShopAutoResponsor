"""个人微信桥接自检。

用法（在 ``service/`` 目录下）：

    python scripts/wechat_check.py
    python scripts/wechat_check.py --wait-login 120
    python scripts/wechat_check.py --send "个人微信桥接自检"

脚本只读取后端环境变量，不打印口令、二维码或联系人/群标识；``--send`` 会向全部已配置
通知目标发送同一条测试消息并写入既有审计日志，请先确认真实账号与测试群范围。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from pathlib import Path

_SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(_SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICE_ROOT))

from config import ConfigError, Settings, get_settings  # noqa: E402
from core.audit import AuditEntry, AuditSink, JsonlAuditLog  # noqa: E402
from wechat.bridge import WechatBridgeStatus  # noqa: E402
from wechat.runtime import WechatRuntime, build_wechat_runtime  # noqa: E402

MAX_WAIT_LOGIN_SECONDS = 300.0
MAX_SEND_CHARS = 4000


def _say(message: str) -> None:
    print(message, flush=True)


def _print_status(status: WechatBridgeStatus) -> None:
    _say(
        "  桥接状态："
        f"已登录={'是' if status.logged_in else '否'} · "
        f"发送就绪={'是' if status.ready else '否'} · "
        f"最近错误={status.error or '无'}"
    )


async def _wait_login(runtime: WechatRuntime, seconds: float) -> WechatBridgeStatus:
    budget = min(max(seconds, 1.0), MAX_WAIT_LOGIN_SECONDS)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + budget
    _say(f"  等待扫码登录与桥接就绪，最多 {budget:.0f}s …")
    while True:
        status = await runtime.status()
        if status.logged_in and status.ready:
            return status
        if loop.time() >= deadline:
            return status
        await asyncio.sleep(2.0)


async def _send(runtime: WechatRuntime, text: str, audit: AuditSink) -> bool:
    succeeded = 0
    for index, target in enumerate(runtime.targets, start=1):
        result = await runtime.client.send(target, text, request_id=uuid.uuid4().hex)
        audit.write(
            AuditEntry(
                event="wechat.selftest" if result.ok else "wechat.selftest.failed",
                actor="wechat.selftest",
                summary="个人微信桥接自检发送成功" if result.ok else "个人微信桥接自检发送失败",
                result="ok" if result.ok else "failed",
                extra={
                    "kind": "selftest",
                    "target_kind": target.kind.value,
                    "attempts": str(result.attempts),
                    "error": result.error or "",
                },
            )
        )
        if result.ok:
            succeeded += 1
            _say(f"  第 {index} 个目标：发送成功（尝试 {result.attempts} 次）")
        else:
            _say(
                f"  第 {index} 个目标：发送失败（错误 {result.error or '未知'}，"
                f"尝试 {result.attempts} 次）"
            )
    _say(f"  发送结果：{succeeded}/{len(runtime.targets)} 个目标成功；已写入审计日志")
    return succeeded == len(runtime.targets)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="个人微信桥接接入自检")
    parser.add_argument(
        "--wait-login",
        type=float,
        default=0.0,
        metavar="SECONDS",
        help="轮询等待扫码登录与桥接就绪，最多 300 秒",
    )
    parser.add_argument(
        "--send",
        metavar="TEXT",
        default=None,
        help="登录就绪后向全部已配置目标发送一条测试消息（会写入审计）",
    )
    return parser.parse_args(argv)


async def _run(settings: Settings, args: argparse.Namespace) -> int:
    audit = JsonlAuditLog(settings.audit_log_path)
    runtime = build_wechat_runtime(settings, audit=audit)
    if runtime is None:
        _say("个人微信未配置。请先设置 WECHAT_BRIDGE_URL 与 WECHAT_NOTIFY_TARGETS。")
        return 1
    try:
        _say("个人微信桥接自检")
        _say(f"  已配置通知目标：{len(runtime.targets)} 个（标识不显示）")
        _say(
            f"  指令管理员：{len(settings.wechat_admin_ids)} 人；"
            f"允许全员：{'是' if settings.wechat_allow_all_members else '否'}"
        )
        status = await runtime.status()
        _print_status(status)
        if args.wait_login > 0:
            status = await _wait_login(runtime, float(args.wait_login))
            _print_status(status)
        if args.send is None:
            _say("未发送测试消息。使用 --send 或 --wait-login 继续验证真实链路。")
            return 0

        text = str(args.send).strip()
        if not text:
            _say("测试消息不能为空。")
            return 1
        if len(text) > min(settings.wechat_notify_text_limit, MAX_SEND_CHARS):
            _say(
                f"测试消息过长：上限 {min(settings.wechat_notify_text_limit, MAX_SEND_CHARS)} 字。"
            )
            return 1
        if not (status.logged_in and status.ready):
            _say("桥接尚未登录或未就绪，无法发送；请先扫码登录并等待 ready。")
            return 1
        return 0 if await _send(runtime, text, audit) else 1
    finally:
        await runtime.aclose()


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(list(sys.argv[1:] if argv is None else argv))
    try:
        settings = get_settings()
        settings.require_wechat()
        if not settings.wechat_configured:
            raise ValueError("未配置 WECHAT_BRIDGE_URL 或 WECHAT_NOTIFY_TARGETS")
        return asyncio.run(_run(settings, args))
    except KeyboardInterrupt:
        _say("已中断。")
        return 1
    except (ConfigError, ValueError) as exc:
        # 配置层错误只含变量名或固定提示，不回显联系人标识或原始环境值。
        _say(f"自检失败：{exc}")
        return 1
    except Exception as exc:
        _say(f"自检失败：{type(exc).__name__}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
