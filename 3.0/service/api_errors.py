"""HTTP 错误响应协议：稳定错误码 + 可读 detail。

契约（所有 `/api/*` 与 `/healthz` 错误响应）：

    {"code": "<稳定错误码>", "detail": <可读说明或校验详情>}

- `code` 是调用方（桌面端）做分支判断的唯一依据，不得随文案变化；
- `detail` 面向人阅读，不参与业务判断，不得透出凭据或内部堆栈；
- 未显式指定错误码时按 HTTP 状态兜底映射（见 `_STATUS_CODES`）；
- 新增业务错误场景时，在 `ErrorCode` 中登记稳定码，并用 `api_error()` 抛出。
"""

from __future__ import annotations

from enum import StrEnum

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

__all__ = [
    "ApiError",
    "ErrorCode",
    "api_error",
    "error_code_for",
    "error_payload",
    "install_error_contract",
]


class ErrorCode(StrEnum):
    """稳定错误码清单；新增场景在此登记，禁止在路由里手写字符串。"""

    # 通用（按 HTTP 状态兜底）
    BAD_REQUEST = "bad_request"
    UNAUTHORIZED = "unauthorized"
    FORBIDDEN = "forbidden"
    NOT_FOUND = "not_found"
    METHOD_NOT_ALLOWED = "method_not_allowed"
    CONFLICT = "conflict"
    VALIDATION_ERROR = "validation_error"
    RATE_LIMITED = "rate_limited"
    BAD_GATEWAY = "bad_gateway"
    SERVICE_UNAVAILABLE = "service_unavailable"
    GATEWAY_TIMEOUT = "gateway_timeout"
    REQUEST_FAILED = "request_failed"
    INTERNAL_ERROR = "internal_error"

    # 会话状态
    SESSION_STATE_CONFLICT = "session_state_conflict"
    SESSION_CLOSED = "session_closed"

    # 补偿任务
    RECOVERY_JOB_BUSY = "recovery_job_busy"
    RECOVERY_NOT_NOTICE = "recovery_not_notice"
    RECOVERY_RETRY_EXHAUSTED = "recovery_retry_exhausted"

    # 通道 / 登录 / 同步
    CHANNEL_NOT_CONFIGURED = "channel_not_configured"
    CHANNEL_NOT_CONNECTED = "channel_not_connected"
    SYNC_TIMEOUT = "sync_timeout"
    SYNC_FAILED = "sync_failed"
    MOCK_ONLY = "mock_only"
    LOGIN_INVALID = "login_invalid"

    # 配置 / 模块
    FEATURE_DISABLED = "feature_disabled"
    CONFIG_INVALID = "config_invalid"
    PROVIDER_INJECTED = "provider_injected"


_STATUS_CODES: dict[int, str] = {
    400: ErrorCode.BAD_REQUEST.value,
    401: ErrorCode.UNAUTHORIZED.value,
    403: ErrorCode.FORBIDDEN.value,
    404: ErrorCode.NOT_FOUND.value,
    405: ErrorCode.METHOD_NOT_ALLOWED.value,
    409: ErrorCode.CONFLICT.value,
    422: ErrorCode.VALIDATION_ERROR.value,
    429: ErrorCode.RATE_LIMITED.value,
    502: ErrorCode.BAD_GATEWAY.value,
    503: ErrorCode.SERVICE_UNAVAILABLE.value,
    504: ErrorCode.GATEWAY_TIMEOUT.value,
}


def error_code_for(status: int) -> str:
    """把 HTTP 状态映射为兜底错误码；未列出的 5xx 归为 internal_error。"""
    if status in _STATUS_CODES:
        return _STATUS_CODES[status]
    return ErrorCode.INTERNAL_ERROR.value if status >= 500 else ErrorCode.REQUEST_FAILED.value


def error_payload(status: int, detail: object, code: str | None = None) -> dict[str, object]:
    return {"code": code or error_code_for(status), "detail": detail}


class ApiError(Exception):
    """带稳定错误码的 HTTP 错误；由统一异常处理器输出协议结构。"""

    def __init__(self, status_code: int, code: ErrorCode, detail: object) -> None:
        super().__init__(str(detail))
        self.status_code = status_code
        self.code = code.value
        self.detail = detail


def api_error(status_code: int, code: ErrorCode, detail: object) -> ApiError:
    """路由内抛出稳定错误码的简写。"""
    return ApiError(status_code, code, detail)


def install_error_contract(app: FastAPI) -> None:
    """统一 HTTPException 与 ApiError 的错误体：`{"code": str, "detail": ...}`。"""

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(exc.status_code, exc.detail),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(exc.status_code, exc.detail, exc.code),
        )
