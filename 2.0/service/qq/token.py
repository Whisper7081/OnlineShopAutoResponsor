"""QQ 官方 Bot 的 AppAccessToken 缓存。

官方接口：`POST {token_url}`，请求体 `{"appId", "clientSecret"}`，
响应 `{"access_token": "...", "expires_in": "7200"}`（expires_in 是字符串）。

硬性约束：
- **凭据绝不进日志/审计**：审计只记状态码与过期时长，不记 secret、也不记完整 token；
- token 提前 `refresh_margin` 秒过期，避免临界失效；
- 并发调用只触发一次刷新（asyncio.Lock + 双检）。
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx
from pydantic import ValidationError

from core.audit import AuditEntry, AuditSink
from qq.models import AccessTokenErrorBody, AccessTokenResponse

#: 缓存有效期下限（秒），避免 expires_in 过小导致永远走刷新。
MIN_TTL_SECONDS = 1.0

#: 审计里错误摘要的最大长度。
ERROR_SUMMARY_LIMIT = 200


class AccessTokenError(RuntimeError):
    """取 token 失败；调用方据此上报审计并降级，不得静默发送。"""


@dataclass(frozen=True, slots=True)
class _CachedToken:
    value: str
    expires_at: float


class AccessTokenManager:
    """带缓存的 token 提供者；`clock` 可注入以便测试过期行为。"""

    def __init__(
        self,
        *,
        appid: str,
        secret: str,
        token_url: str,
        http: httpx.AsyncClient,
        refresh_margin: float = 60.0,
        audit: AuditSink | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not appid:
            raise ValueError("appid 不能为空")
        if not secret:
            raise ValueError("secret 不能为空")
        self._appid = appid
        self._secret = secret
        self._token_url = token_url
        self._http = http
        self._refresh_margin = max(refresh_margin, 0.0)
        self._audit = audit
        self._clock = clock
        self._cached: _CachedToken | None = None
        self._lock = asyncio.Lock()

    @property
    def appid(self) -> str:
        return self._appid

    async def get(self) -> str:
        """拿一个可用 token；命中缓存时零网络请求。"""
        cached = self._cached
        if cached is not None and self._clock() < cached.expires_at:
            return cached.value
        async with self._lock:
            cached = self._cached
            if cached is not None and self._clock() < cached.expires_at:
                return cached.value
            return await self._fetch()

    async def invalidate(self) -> None:
        """作废当前缓存（收到 401 时调用，下次 get() 会重新取）。"""
        async with self._lock:
            self._cached = None

    async def _fetch(self) -> str:
        payload = {"appId": self._appid, "clientSecret": self._secret}
        try:
            response = await self._http.post(self._token_url, json=payload)
        except httpx.HTTPError as exc:
            detail = f"{type(exc).__name__}: {exc}"
            self._audit_failure(detail)
            raise AccessTokenError("取 QQ access_token 失败：网络错误") from exc

        if response.status_code != 200:
            detail = f"HTTP {response.status_code} {_error_detail(response)}"
            self._audit_failure(detail)
            raise AccessTokenError(f"取 QQ access_token 失败：{detail}")

        try:
            parsed = AccessTokenResponse.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            self._audit_failure(f"响应解析失败: {type(exc).__name__}")
            raise AccessTokenError("取 QQ access_token 失败：响应不是合法 JSON") from exc

        if not parsed.access_token:
            self._audit_failure("响应缺少 access_token")
            raise AccessTokenError("取 QQ access_token 失败：响应缺少 access_token")

        ttl = max(float(parsed.ttl_seconds) - self._refresh_margin, MIN_TTL_SECONDS)
        self._cached = _CachedToken(value=parsed.access_token, expires_at=self._clock() + ttl)
        self._write(
            event="qq.token.fetched",
            summary=f"access_token 已刷新，缓存 {ttl:.0f}s",
            result="ok",
            extra={"ttl_seconds": f"{ttl:.0f}"},
        )
        return parsed.access_token

    def _audit_failure(self, detail: str) -> None:
        self._write(
            event="qq.token.failed",
            summary=detail[:ERROR_SUMMARY_LIMIT],
            result="failed",
        )

    def _write(
        self,
        *,
        event: str,
        summary: str,
        result: str,
        extra: dict[str, str] | None = None,
    ) -> None:
        if self._audit is None:
            return
        self._audit.write(
            AuditEntry(
                event=event,
                actor="qq",
                target="access_token",
                summary=summary,
                result=result,
                extra=extra or {},
            )
        )


def _error_detail(response: httpx.Response) -> str:
    """错误体摘要；只取 code/message，避免把请求体回显进日志。"""
    try:
        body = AccessTokenErrorBody.model_validate(response.json())
    except (ValueError, ValidationError):
        return "（无错误详情）"
    parts = [f"code={body.code}"] if body.code is not None else []
    if body.message:
        parts.append(f"message={body.message}")
    return " ".join(parts) or "（无错误详情）"
