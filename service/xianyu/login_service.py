"""闲鱼登录服务层。

供 `POST /api/xianyu/login` 与 `GET /api/xianyu/status` 使用：
- 解析 + 校验 Cookie 必备键 → 真实 `get_token()` 验证 → 通过后写入系统钥匙串；
- 任何路径都不回显、不记录 Cookie 明文（异常文本会净化）。

Cookie 仍然**只**落系统钥匙串（AGENTS.md §5.3），本模块不写文件、不写 .env。
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Protocol

from xianyu.cookie_tools import (
    CookieParseError,
    cookie_string_for_pyxianyu,
    device_id_for,
    parse_cookie_string,
    validate_xianyu_cookies,
)
from xianyu.credentials import XIANYU_COOKIE_SECRET, CredentialStoreError, SecretStore

logger = logging.getLogger(__name__)

DEFAULT_LOGIN_TIMEOUT = 20.0
MASK_VISIBLE_CHARS = 4
MESSAGE_LIMIT = 300
HIDDEN_COOKIE = "[cookie 已隐藏]"
HIDDEN_VALUE = "[已隐藏]"


class LoginServiceError(RuntimeError):
    """Cookie 校验/写入失败；消息可直接展示给用户（不含 Cookie）。"""


@dataclass(frozen=True, slots=True)
class AuthStatus:
    cookie_configured: bool
    unb_masked: str | None
    detail: str


@dataclass(frozen=True, slots=True)
class LoginOutcome:
    ok: bool
    unb_masked: str | None
    message: str


class CookieValidator(Protocol):
    """吃原始 Cookie 串，返回账号 unb；无效时抛 LoginServiceError。"""

    def __call__(self, raw_cookie: str) -> str: ...


def mask_unb(unb: str) -> str:
    """账号标识脱敏：只露前 4 位；短值整体打码。"""
    text = unb.strip()
    if len(text) <= MASK_VISIBLE_CHARS:
        return "***"
    return text[:MASK_VISIBLE_CHARS] + "***"


def default_validator(raw_cookie: str) -> str:
    """真实网络校验：拿一次 token，顺带确认登录态可用。"""
    try:
        from pyxianyu import XianyuApis
    except ImportError as exc:
        raise LoginServiceError(
            "未安装 pyxianyu（先执行 uv sync --extra xianyu），无法在线校验 Cookie"
        ) from exc

    cookies = parse_cookie_string(raw_cookie)
    validate_xianyu_cookies(cookies)
    apis = XianyuApis(dict(cookies), device_id_for(cookies))
    try:
        payload = apis.get_token()
    except Exception as exc:  # 网络/接口层失败统一转成可读错误
        raise LoginServiceError(f"Cookie 校验请求失败：{type(exc).__name__}") from exc
    data = payload.get("data") if isinstance(payload, dict) else None
    token = data.get("accessToken") if isinstance(data, dict) else None
    if not isinstance(token, str) or not token.strip():
        raise LoginServiceError("Cookie 无效或已过期，请在浏览器重新登录后再取一次")
    unb = cookies.get("unb", "")
    if not unb:
        raise LoginServiceError("Cookie 中缺少账号标识（unb）")
    return unb


def _scrub(text: str, raw_cookie: str) -> str:
    """把异常文本里的 Cookie 明文/各值替换掉，防止经错误信息泄漏。"""
    cleaned = text
    stripped = raw_cookie.strip()
    if stripped:
        cleaned = cleaned.replace(stripped, HIDDEN_COOKIE)
    try:
        cookies = parse_cookie_string(raw_cookie)
    except CookieParseError:
        return cleaned[:MESSAGE_LIMIT]
    for value in cookies.values():
        if value:
            cleaned = cleaned.replace(value, HIDDEN_VALUE)
    return cleaned[:MESSAGE_LIMIT]


def read_auth_status(store: SecretStore) -> AuthStatus:
    raw = store.get(XIANYU_COOKIE_SECRET)
    if not raw or not raw.strip():
        return AuthStatus(False, None, "尚未配置闲鱼 Cookie")
    try:
        cookies = parse_cookie_string(raw)
        validate_xianyu_cookies(cookies)
    except CookieParseError:
        return AuthStatus(True, None, "钥匙串中已有 Cookie，但格式无法解析，建议重新登录")
    return AuthStatus(True, mask_unb(cookies.get("unb", "")), "已配置")


async def login_with_cookie(
    raw_cookie: str,
    *,
    store: SecretStore,
    validator: CookieValidator | None = None,
    validate_timeout: float = DEFAULT_LOGIN_TIMEOUT,
) -> LoginOutcome:
    """解析校验 → 真实验证（线程池 + 超时）→ 通过才写钥匙串。"""
    raw = raw_cookie.strip()
    if not raw:
        return LoginOutcome(False, None, "Cookie 不能为空")

    try:
        cookies = parse_cookie_string(raw)
        validate_xianyu_cookies(cookies)
    except CookieParseError as exc:
        return LoginOutcome(False, None, _scrub(f"Cookie 格式不正确：{exc}", raw))

    check = validator or default_validator
    try:
        unb = await asyncio.wait_for(
            asyncio.to_thread(check, raw), timeout=max(validate_timeout, 0.01)
        )
    except TimeoutError:
        return LoginOutcome(False, None, "验证超时，请检查网络或稍后重试")
    except LoginServiceError as exc:
        return LoginOutcome(False, None, _scrub(str(exc), raw))
    except Exception as exc:  # 校验器不可控：只记录类型，不回显内容
        logger.warning("Cookie 校验异常：%s", type(exc).__name__)
        return LoginOutcome(False, None, _scrub(f"Cookie 验证失败：{exc}", raw))

    try:
        store.set(XIANYU_COOKIE_SECRET, cookie_string_for_pyxianyu(cookies))
    except CredentialStoreError as exc:
        return LoginOutcome(False, None, _scrub(f"无法写入系统钥匙串：{exc}", raw))

    return LoginOutcome(True, mask_unb(str(unb)), "已存入系统钥匙串")