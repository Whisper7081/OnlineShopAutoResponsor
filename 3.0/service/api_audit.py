"""业务 HTTP 写操作审计：先记操作意图，后记结果，不读取请求正文。"""

from __future__ import annotations

import asyncio
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.responses import Response

from core.audit import AuditEntry


def install_write_audit(app: FastAPI) -> None:
    @app.middleware("http")
    async def audit_write(request: Request, call_next: object) -> Response:
        from collections.abc import Awaitable, Callable
        from typing import cast

        dispatch = cast(Callable[[Request], Awaitable[Response]], call_next)
        path = request.url.path
        if (
            request.method not in {"POST", "PUT", "PATCH", "DELETE"}
            or not path.startswith("/api/")
            or path in {"/api/qq/events", "/api/wecom/events"}
        ):
            return await dispatch(request)
        audit = getattr(request.app.state, "audit", None)
        if audit is None:
            return JSONResponse(status_code=503, content={"detail": "审计服务尚未就绪"})
        operation_id = uuid4().hex
        extra = {"operation_id": operation_id, "method": request.method, "path": path}
        try:
            await asyncio.to_thread(
                audit.write,
                AuditEntry(
                    event="api.write.started",
                    actor="desktop",
                    target=path,
                    result="started",
                    summary="业务写操作开始",
                    extra=extra,
                ),
            )
        except Exception:
            return JSONResponse(status_code=503, content={"detail": "审计不可用，操作未执行"})
        status = 500
        try:
            response = await dispatch(request)
            status = response.status_code
            return response
        finally:
            # 意图已持久化；若完成记录失败，保留 started 供核对，不自动重放业务操作。
            await asyncio.to_thread(
                audit.write,
                AuditEntry(
                    event="api.write.finished",
                    actor="desktop",
                    target=path,
                    result="ok" if status < 400 else "error",
                    summary="业务写操作结束",
                    extra={**extra, "status": status},
                ),
            )
