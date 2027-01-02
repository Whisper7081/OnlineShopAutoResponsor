"""闲鱼登录服务层。

供 `POST /api/xianyu/login` 与 `GET /api/xianyu/status` 使用：
- 解析 + 校验 Cookie 必备键 → 真实 `get_token()` 验证 → 通过后写入系统钥匙串；
- 任何路径都不回显、不记录 Cookie 明文（异常文本会净化）。

Cookie 仍然**只**落系统钥匙串（AGENTS.md §5.3），本模块不写文件、不写 .env。
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, Protocol

from xianyu.cookie_tools import (
    CookieParseError,
    cookie_string_for_pyxianyu,
    device_id_for,
    parse_cookie_string,
    validate_xianyu_cookies,
)
from xianyu.credentials import (
    XIANYU_COOKIE_META_SECRET,
    XIANYU_COOKIE_SECRET,
    CredentialStoreError,
    SecretStore,
)

logger = logging.getLogger(__name__)

DEFAULT_LOGIN_TIMEOUT = 20.0
#: 未配置时按保存时间估算的登录态有效期（小时）；不是平台权威值，仅用于界面提示。
DEFAULT_COOKIE_TTL_HOURS = 24.0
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
    # 本地记录的保存时间与「按保存时间估算」的预计过期时间（ISO8601 UTC）；未记录为 None
    saved_at: str | None = None
    expires_at: str | None = None


@dataclass(frozen=True, slots=True)
class LoginOutcome:
    ok: bool
    unb_masked: str | None
    message: str
    saved_at: str | None = None
    expires_at: str | None = None


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(stamp: datetime) -> str:
    return stamp.astimezone(UTC).isoformat(timespec="seconds")


def _estimate_expiry(saved_at: datetime, ttl_hours: float) -> str | None:
    if ttl_hours <= 0:
        return None
    return _iso(saved_at + timedelta(hours=ttl_hours))


def _write_cookie_meta(store: SecretStore, *, saved_at: datetime, expires_at: str | None) -> None:
    """记录保存时间与预计过期时间；失败只记日志，不影响已保存的 Cookie。"""
    payload = json.dumps({"saved_at": _iso(saved_at), "expires_at": expires_at}, ensure_ascii=False)
    try:
        store.set(XIANYU_COOKIE_META_SECRET, payload)
    except CredentialStoreError as exc:
        logger.warning("登录态元数据写入钥匙串失败：%s", type(exc).__name__)


def _read_cookie_meta(store: SecretStore) -> tuple[str | None, str | None]:
    """读取保存时间/预计过期时间；缺失或损坏时返回 (None, None)，不抛错。"""
    try:
        raw = store.get(XIANYU_COOKIE_META_SECRET)
    except CredentialStoreError:
        return None, None
    if not raw:
        return None, None
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None, None
    if not isinstance(parsed, dict):
        return None, None
    saved = parsed.get("saved_at")
    expires = parsed.get("expires_at")
    return (
        saved if isinstance(saved, str) and saved else None,
        expires if isinstance(expires, str) and expires else None,
    )


class CookieValidator(Protocol):
    """吃原始 Cookie 串，返回账号 unb；无效时抛 LoginServiceError。"""

    def __call__(self, raw_cookie: str) -> str: ...


def mask_unb(unb: str) -> str:
    """账号标识脱敏：只露前 4 位；短值整体打码。"""
    text = unb.strip()
    if len(text) <= MASK_VISIBLE_CHARS:
        return "***"
    return text[:MASK_VISIBLE_CHARS] + "***"


def merge_session_cookies(cookies: dict[str, str], apis: Any) -> dict[str, str]:
    jar = getattr(getattr(apis, "session", None), "cookies", None)
    if jar is None:
        return cookies
    refreshed = jar.get_dict() if hasattr(jar, "get_dict") else dict(jar)
    merged = {**cookies, **refreshed}
    validate_xianyu_cookies(merged)
    if merged["unb"] != cookies["unb"]:
        raise LoginServiceError("登录账号不一致，请重新登录")
    return merged


def limit_http_timeout(apis: Any) -> None:
    session = getattr(apis, "session", None)
    if session is not None and hasattr(session, "request"):
        request = session.request

        def checked(*args: Any, **kwargs: Any) -> Any:
            # SDK 登录默认关闭证书校验。所有携带登录态的 HTTP 请求都必须验证 TLS。
            kwargs.update(timeout=(5, 12), verify=True, allow_redirects=False)
            return request(*args, **kwargs)

        session.request = checked


def default_validator(raw_cookie: str, *, refreshed: dict[str, str] | None = None) -> str:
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
    limit_http_timeout(apis)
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
    if refreshed is not None:
        refreshed.update(merge_session_cookies(cookies, apis))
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


def read_auth_status(
    store: SecretStore, *, ttl_hours: float = DEFAULT_COOKIE_TTL_HOURS
) -> AuthStatus:
    raw = store.get(XIANYU_COOKIE_SECRET)
    if not raw or not raw.strip():
        return AuthStatus(False, None, "尚未配置闲鱼 Cookie")
    saved_at, expires_at = _read_cookie_meta(store)
    # 元数据缺失时按钥匙串条目时间无法得知；界面只展示「未知」，不伪造过期时间
    try:
        cookies = parse_cookie_string(raw)
        validate_xianyu_cookies(cookies)
    except CookieParseError:
        return AuthStatus(
            True, None, "钥匙串中已有 Cookie，但格式无法解析，建议重新登录", saved_at, expires_at
        )
    detail = "已配置"
    if expires_at is not None:
        try:
            deadline = datetime.fromisoformat(expires_at)
        except ValueError:
            deadline = None
        if deadline is not None and deadline <= _now():
            detail = "已配置，但预计已过期（按保存时间估算），建议重新登录"
    return AuthStatus(True, mask_unb(cookies.get("unb", "")), detail, saved_at, expires_at)


def logout_cookie(store: SecretStore) -> None:
    """删除钥匙串中的 Cookie 与登录态元数据；不存在时静默成功。"""
    store.delete(XIANYU_COOKIE_SECRET)
    store.delete(XIANYU_COOKIE_META_SECRET)


async def login_with_cookie(
    raw_cookie: str,
    *,
    store: SecretStore,
    validator: CookieValidator | None = None,
    validate_timeout: float = DEFAULT_LOGIN_TIMEOUT,
    cookie_ttl_hours: float = DEFAULT_COOKIE_TTL_HOURS,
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

    check = validator or partial(default_validator, refreshed=cookies)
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

    saved_at = _now()
    expires_at = _estimate_expiry(saved_at, cookie_ttl_hours)
    _write_cookie_meta(store, saved_at=saved_at, expires_at=expires_at)
    return LoginOutcome(
        True,
        mask_unb(str(unb)),
        "已存入系统钥匙串",
        saved_at=_iso(saved_at),
        expires_at=expires_at,
    )
