#!/usr/bin/env python
"""闲鱼首次登录：把浏览器里的 Cookie 存入系统钥匙串。

在 ``service/`` 目录下运行::

    uv run python scripts/xianyu_login.py            # 粘贴 Cookie，验证后保存
    uv run python scripts/xianyu_login.py --check    # 校验已保存的 Cookie
    uv run python scripts/xianyu_login.py --clear    # 从钥匙串删除
    uv run python scripts/xianyu_login.py --store memory   # 仅调试：存进程内存

硬性约束：

- 不自动打开浏览器、不自动扫码，全部由用户手动操作；
- Cookie 只写系统钥匙串（凭据名 ``xianyu:cookie``），不写 ``.env``/日志/数据库；
- 任何路径都只回显 ``mask_cookie_string`` 的结果，绝不打印完整 Cookie；
- 保存前先用真实 mtop 登录接口验证一次，验证失败不落盘。
"""

from __future__ import annotations

import argparse
import getpass
import sys
from collections.abc import Mapping
from pathlib import Path

# 直接 `python scripts/xianyu_login.py` 运行时，sys.path[0] 是 scripts/，
# 需要把 service/ 补进来才能 import xianyu 与 pyxianyu。
_SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(_SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVICE_ROOT))

# ruff: noqa: E402  —— 上面的 sys.path 引导必须先于这些 import 执行
from pyxianyu import XianyuApis
from pyxianyu.core.exceptions import XianyuError, XianyuRequestError

from xianyu.cookie_tools import (
    CookieParseError,
    cookie_string_for_pyxianyu,
    device_id_for,
    mask_cookie_string,
    parse_cookie_string,
    validate_xianyu_cookies,
)
from xianyu.credentials import (
    XIANYU_COOKIE_SECRET,
    CredentialStoreError,
    InMemorySecretStore,
    SecretStore,
    default_secret_store,
)

_GUIDE = """
==================================================================
闲鱼首次登录：把浏览器 Cookie 存入 Windows 系统钥匙串
==================================================================
1. 用浏览器打开 https://www.goofish.com 并完成登录（扫码或账号密码均可）；
2. 按 F12 打开开发者工具，切到 Network（网络）面板；
3. 刷新页面，点任意一个 goofish.com 的请求；
4. 在 Headers -> Request Headers 里找到 Cookie，复制它的完整值；
5. 回到这里粘贴并回车（输入不会回显）。

安全提示：Cookie 等同登录凭证。本脚本只写入 Windows Credential Manager
（凭据名 xianyu:cookie），不写 .env / 日志 / 数据库；终端仅显示脱敏内容。
"""


class CookieVerificationError(RuntimeError):
    """Cookie 未能通过真实接口验证（无效、过期或接口返回失败）。"""


class NetworkUnavailableError(RuntimeError):
    """校验时连不上闲鱼接口（网络/代理问题，不能据此判定 Cookie 无效）。"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xianyu_login",
        description="闲鱼首次登录：把浏览器 Cookie 存入系统钥匙串（不自动开浏览器、不扫码）。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  uv run python scripts/xianyu_login.py\n"
            "  uv run python scripts/xianyu_login.py --check\n"
            "  uv run python scripts/xianyu_login.py --clear\n"
            "  uv run python scripts/xianyu_login.py --store memory\n"
        ),
    )
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument(
        "--check",
        action="store_true",
        help="校验钥匙串里已保存的 Cookie 是否仍然有效（会联网请求一次闲鱼接口）",
    )
    actions.add_argument(
        "--clear",
        action="store_true",
        help="从系统钥匙串删除已保存的闲鱼 Cookie",
    )
    parser.add_argument(
        "--store",
        choices=("keychain", "memory"),
        default="keychain",
        help="凭据存储位置；memory 仅调试用（仅本进程有效，退出即丢弃）",
    )
    return parser


def _masked_unb_line(unb: str) -> str:
    """只回显脱敏后的 unb（复用统一的 mask 规则，不手写截断）。"""
    return mask_cookie_string(f"unb={unb}")


def _make_store(kind: str) -> SecretStore:
    if kind == "memory":
        return InMemorySecretStore()
    return default_secret_store()


def _read_cookie_input() -> str:
    """无回显读取 Cookie。

    交互终端用 ``getpass``（不回显）；stdin 被重定向（管道/CI）时退化为 ``input``：
    这种场景本来就没有终端回显问题，而 Windows 下 ``getpass`` 在非控制台环境
    可能一直阻塞在控制台读取上。
    """
    prompt = "请粘贴 Cookie 请求头（输入不回显，粘贴后按回车）: "
    stdin = sys.stdin
    if stdin is not None and stdin.isatty():
        return getpass.getpass(prompt)
    print("[提示] 检测到 stdin 不是交互终端：直接读取一行输入（管道场景无法隐藏回显）。")
    return input(prompt)


def _verify_online(cookies: dict[str, str]) -> str:
    """用一次真实的 mtop 登录请求验证 Cookie，返回 accessToken。"""
    try:
        apis = XianyuApis(cookies, device_id_for(cookies))
        payload: dict[str, object] = apis.get_token()
    except XianyuRequestError as exc:
        raise NetworkUnavailableError(f"请求闲鱼接口失败：{exc}") from exc
    except XianyuError as exc:
        raise CookieVerificationError(f"登录接口返回失败：{exc}") from exc
    except OSError as exc:
        raise NetworkUnavailableError(f"网络/SSL 异常：{exc}") from exc

    data = payload.get("data")
    token = ""
    if isinstance(data, Mapping):
        raw_token = data.get("accessToken")
        if isinstance(raw_token, str):
            token = raw_token.strip()
    if not token:
        raise CookieVerificationError("登录接口没有返回 accessToken")
    return token


def _save(store: SecretStore) -> int:
    print(_GUIDE)
    try:
        raw = _read_cookie_input()
    except (EOFError, KeyboardInterrupt):
        print("\n[取消] 未读取到输入，未做任何修改。", file=sys.stderr)
        return 1

    try:
        cookies = parse_cookie_string(raw)
        validate_xianyu_cookies(cookies)
    except CookieParseError as exc:
        print(f"[失败] Cookie 格式不正确：{exc}", file=sys.stderr)
        print("       未写入钥匙串；请重新复制完整的 Cookie 请求头。", file=sys.stderr)
        return 1

    print("Cookie（脱敏）：" + mask_cookie_string(cookie_string_for_pyxianyu(cookies)))
    print("正在用一次真实登录请求校验 Cookie ...")
    try:
        _verify_online(cookies)
    except NetworkUnavailableError as exc:
        print(f"[失败] 网络异常，无法完成校验：{exc}", file=sys.stderr)
        print("       未写入钥匙串；请检查网络/代理后重试。", file=sys.stderr)
        return 1
    except CookieVerificationError as exc:
        print(f"[失败] Cookie 无效或已过期：{exc}", file=sys.stderr)
        print("       未写入钥匙串；请重新登录 www.goofish.com 后复制新 Cookie。", file=sys.stderr)
        return 1

    cookie_string = cookie_string_for_pyxianyu(cookies)
    try:
        store.set(XIANYU_COOKIE_SECRET, cookie_string)
    except CredentialStoreError as exc:
        print(f"[失败] 写入系统钥匙串失败：{exc}", file=sys.stderr)
        return 2

    print("[成功] 已存入系统钥匙串（凭据名 xianyu:cookie）。")
    print("Cookie（脱敏）：" + mask_cookie_string(cookie_string))
    print("当前登录用户 unb（脱敏）：" + _masked_unb_line(cookies["unb"]))
    print("后续可用 `uv run python scripts/xianyu_login.py --check` 再次校验。")
    return 0


def _check(store: SecretStore) -> int:
    try:
        raw = store.get(XIANYU_COOKIE_SECRET)
    except CredentialStoreError as exc:
        print(f"[失败] 读取系统钥匙串失败：{exc}", file=sys.stderr)
        return 2
    if not raw:
        print("[提示] 钥匙串里没有闲鱼 Cookie。", file=sys.stderr)
        print("       请先运行 `uv run python scripts/xianyu_login.py` 保存。", file=sys.stderr)
        return 1

    try:
        cookies = parse_cookie_string(raw)
        validate_xianyu_cookies(cookies)
    except CookieParseError as exc:
        print(f"[失败] 已保存的 Cookie 无法解析：{exc}", file=sys.stderr)
        print("       建议 --clear 后重新登录保存。", file=sys.stderr)
        return 1

    print("Cookie（脱敏）：" + mask_cookie_string(raw))
    print("正在用一次真实登录请求校验 Cookie ...")
    try:
        _verify_online(cookies)
    except NetworkUnavailableError as exc:
        print(f"[失败] 网络异常，暂时无法校验：{exc}", file=sys.stderr)
        print("       这不代表 Cookie 已失效，请稍后重试。", file=sys.stderr)
        return 1
    except CookieVerificationError as exc:
        print(f"[失败] Cookie 无效或已过期：{exc}", file=sys.stderr)
        print("       请重新运行本脚本（无参数）保存新的 Cookie。", file=sys.stderr)
        return 1

    print("[成功] Cookie 有效：已取得 accessToken，登录态可用于 pyxianyu。")
    print("当前登录用户 unb（脱敏）：" + _masked_unb_line(cookies["unb"]))
    return 0


def _clear(store: SecretStore) -> int:
    try:
        existed = store.get(XIANYU_COOKIE_SECRET) is not None
        store.delete(XIANYU_COOKIE_SECRET)
    except CredentialStoreError as exc:
        print(f"[失败] 清除系统钥匙串失败：{exc}", file=sys.stderr)
        return 2
    if existed:
        print("[成功] 已从系统钥匙串删除闲鱼 Cookie。")
    else:
        print("[提示] 钥匙串里本来就没有闲鱼 Cookie，无需清除。")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        store = _make_store(args.store)
    except CredentialStoreError as exc:
        print(f"[失败] 系统钥匙串不可用：{exc}", file=sys.stderr)
        print("       可用 --store memory 做临时调试（不会持久化）。", file=sys.stderr)
        return 2

    if args.store == "memory":
        print("[提示] 使用内存存储：仅本进程有效，不写入系统钥匙串。")

    if args.clear:
        return _clear(store)
    if args.check:
        return _check(store)
    return _save(store)


if __name__ == "__main__":
    raise SystemExit(main())
