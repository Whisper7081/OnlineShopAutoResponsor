"""QQ 群消息发送客户端（官方 Bot API）。

约束（见 AGENTS.md §5.7、§6）：
- 发送失败必须落审计；
- 自动重试**不超过 3 次**（含第一次尝试），非幂等场景不做无限重试；
- 发送失败**不抛异常**：QQ 只是通知通道，故障不得拖垮自动回复主链路；
- 401 视为 token 失效 → 作废缓存后重试，其它 4xx 不重试；
- 审计/日志里绝不出现 AppSecret 与完整 access_token。
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol

import httpx

from core.audit import AuditEntry, AuditSink
from qq.models import MSG_TYPE_TEXT, SendMessageResponse, SendOutcome
from qq.token import AccessTokenError, AccessTokenManager

#: 硬性重试上限（AGENTS.md §5.7：不自动重试超过 3 次）。
HARD_MAX_ATTEMPTS = 3

#: 审计摘要在字符数上的上限。
SUMMARY_LIMIT = 120
DETAIL_LIMIT = 200


class QQBotClient(Protocol):
    """发送客户端的抽象；测试用假实现替换，不触网。"""

    async def send_group_message(
        self,
        text: str,
        *,
        group_openid: str | None = None,
        reply_to_msg_id: str | None = None,
        msg_seq: int = 1,
    ) -> SendOutcome:
        """发一条群文本消息；失败返回 ok=False，不抛异常。

        `reply_to_msg_id` 非空时走**被动回复**（带触发消息的 `msg_id` + `msg_seq`），
        可避免消耗主动消息额度；为空则是主动推送。
        """
        ...

    async def aclose(self) -> None: ...


def _clip(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: max(limit - 1, 0)] + "…"


class HttpQQBotClient:
    """`POST {api_base}/v2/groups/{group_openid}/messages` 的真实实现。"""

    def __init__(
        self,
        *,
        api_base: str,
        group_openid: str,
        audit: AuditSink,
        appid: str = "",
        secret: str = "",
        token_url: str = "",
        token_manager: AccessTokenManager | None = None,
        max_attempts: int = HARD_MAX_ATTEMPTS,
        text_limit: int = 800,
        timeout: float = 10.0,
        http: httpx.AsyncClient | None = None,
        retry_backoff_seconds: float = 0.2,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not api_base.strip():
            raise ValueError("api_base 不能为空")
        if not group_openid:
            raise ValueError("group_openid 不能为空，无法确定通知目标群")
        self._api_base = api_base.rstrip("/")
        self._group_openid = group_openid
        self._audit = audit
        self._max_attempts = min(max(max_attempts, 1), HARD_MAX_ATTEMPTS)
        self._text_limit = max(text_limit, 1)
        self._sleep = sleep
        self._retry_backoff = max(retry_backoff_seconds, 0.0)
        self._http = http if http is not None else httpx.AsyncClient(timeout=timeout)
        self._owns_http = http is None
        if token_manager is not None:
            self._tokens = token_manager
        else:
            if not appid or not secret or not token_url:
                raise ValueError("未注入 token_manager 时必须提供 appid / secret / token_url")
            self._tokens = AccessTokenManager(
                appid=appid,
                secret=secret,
                token_url=token_url,
                http=self._http,
                audit=audit,
            )

    @property
    def api_base(self) -> str:
        return self._api_base

    @property
    def group_openid(self) -> str:
        return self._group_openid

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    # ------------------------------------------------------------------ 发送
    async def send_group_message(
        self,
        text: str,
        *,
        group_openid: str | None = None,
        reply_to_msg_id: str | None = None,
        msg_seq: int = 1,
    ) -> SendOutcome:
        target = group_openid or self._group_openid
        content = _clip(text, self._text_limit)
        if not content:
            self._audit_failed(attempts=0, error="空消息，未发送", target=target)
            return SendOutcome(ok=False, attempts=0, error="空消息，未发送")

        body: dict[str, object] = {"content": content, "msg_type": MSG_TYPE_TEXT}
        if reply_to_msg_id:
            # 被动回复：官方要求带触发消息的 msg_id 与 msg_seq（同一条消息多次回复时递增）
            body["msg_id"] = reply_to_msg_id
            body["msg_seq"] = max(msg_seq, 1)

        last_error = ""
        attempts = 0
        for attempt in range(1, self._max_attempts + 1):
            attempts = attempt
            try:
                token = await self._tokens.get()
            except AccessTokenError as exc:
                last_error = f"token: {exc}"
                if attempt < self._max_attempts:
                    await self._backoff(attempt)
                    continue
                break

            try:
                response = await self._http.post(
                    f"{self._api_base}/v2/groups/{target}/messages",
                    json=body,
                    headers={"Authorization": f"QQBot {token}"},
                )
            except httpx.HTTPError as exc:
                last_error = f"network: {type(exc).__name__}"
                if attempt < self._max_attempts:
                    self._audit_retry(target, attempt, "network")
                    await self._backoff(attempt)
                    continue
                break

            if 200 <= response.status_code < 300:
                message_id = _response_message_id(response)
                self._audit.write(
                    AuditEntry(
                        event="qq.send",
                        actor="qq",
                        target=target,
                        summary=_clip(content, SUMMARY_LIMIT),
                        result="ok",
                        extra={
                            "attempts": str(attempts),
                            "message_id": message_id or "",
                            "passive": "1" if reply_to_msg_id else "0",
                        },
                    )
                )
                return SendOutcome(ok=True, message_id=message_id, attempts=attempts)

            status = response.status_code
            detail = _clip(response.text, DETAIL_LIMIT)
            last_error = f"HTTP {status}: {detail}"
            if status == 401:
                # token 失效：作废缓存，下一次尝试重新取
                await self._tokens.invalidate()
                if attempt < self._max_attempts:
                    self._audit_retry(target, attempt, "token_expired")
                    continue
                break
            if _retryable_status(status):
                if attempt < self._max_attempts:
                    self._audit_retry(target, attempt, f"HTTP {status}")
                    await self._backoff(attempt)
                    continue
                break
            # 其它 4xx 属于确定性错误（权限/参数），重试无意义
            break

        self._audit_failed(attempts=attempts, error=last_error, target=target)
        return SendOutcome(ok=False, attempts=attempts, error=last_error)

    async def _backoff(self, attempt: int) -> None:
        if self._retry_backoff <= 0:
            return
        await self._sleep(min(self._retry_backoff * attempt, 5.0))

    # ------------------------------------------------------------------ 审计
    def _audit_retry(self, target: str, attempt: int, reason: str) -> None:
        self._audit.write(
            AuditEntry(
                event="qq.send.retry",
                actor="qq",
                target=target,
                summary=f"第 {attempt} 次发送失败（{reason}），准备重试",
                result="retry",
                extra={"attempt": str(attempt), "reason": reason},
            )
        )

    def _audit_failed(self, *, attempts: int, error: str, target: str) -> None:
        self._audit.write(
            AuditEntry(
                event="qq.send.failed",
                actor="qq",
                target=target,
                summary=_clip(error, SUMMARY_LIMIT),
                result="failed",
                extra={"attempts": str(attempts)},
            )
        )


def _retryable_status(status: int) -> bool:
    return status == 429 or status >= 500


def _response_message_id(response: httpx.Response) -> str | None:
    try:
        parsed = SendMessageResponse.model_validate(response.json())
    except (ValueError, TypeError):
        return None
    return parsed.id or None
