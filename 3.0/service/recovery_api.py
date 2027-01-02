"""人工核对投递结果的应用接口；永远不自动重发买家消息。"""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from api_errors import ErrorCode, api_error
from core.audit import AuditEntry
from core.recovery import public_job

router = APIRouter(prefix="/api/recovery", tags=["recovery"])


class RecoveryJobView(BaseModel):
    id: str
    buyer_id: str
    kind: str
    part: str
    state: str
    attempts: int
    updated_at: str
    reason: str


class RecoveryResponse(BaseModel):
    count: int
    jobs: list[RecoveryJobView]


class ResolveRequest(BaseModel):
    resolution: Literal["confirmed", "cancelled"]


@router.get("", response_model=RecoveryResponse)
async def list_recovery(request: Request) -> RecoveryResponse:
    jobs = await request.app.state.recovery.list()
    return RecoveryResponse(count=len(jobs), jobs=[RecoveryJobView(**public_job(j)) for j in jobs])


@router.post("/{job_id}/resolve", response_model=RecoveryJobView)
async def resolve_recovery(
    request: Request, job_id: str, payload: ResolveRequest
) -> RecoveryJobView:
    store = request.app.state.recovery
    job = await store.get(job_id)
    if job is None:
        raise api_error(404, ErrorCode.NOT_FOUND, "没有该补偿任务")
    if job["state"] in {"sending", "processing"}:
        raise api_error(409, ErrorCode.RECOVERY_JOB_BUSY, "操作仍在执行，请等待结束")
    await store.update(job_id, "resolved", reason=payload.resolution)
    request.app.state.audit.write(
        AuditEntry(
            event="delivery.resolved",
            actor="desktop",
            target=job["buyer_id"],
            summary="人工已核对投递结果",
            extra={"job_id": job_id, "resolution": payload.resolution},
        )
    )
    result = await store.get(job_id)
    assert result is not None
    return RecoveryJobView(**public_job(result))


@router.post("/{job_id}/retry-notification", response_model=RecoveryJobView)
async def retry_notification(request: Request, job_id: str) -> RecoveryJobView:
    store = request.app.state.recovery
    job = await store.get(job_id)
    if job is None:
        raise api_error(404, ErrorCode.NOT_FOUND, "没有该补偿任务")
    if job["kind"] != "notice" or job["state"] not in {"pending", "unknown"}:
        raise api_error(409, ErrorCode.RECOVERY_NOT_NOTICE, "仅允许补发未确认的通知")
    if job["attempts"] >= 3:
        raise api_error(
            409, ErrorCode.RECOVERY_RETRY_EXHAUSTED, "已达到通知补偿次数上限，请人工处理"
        )
    await request.app.state.agent.retry_notification(job_id)
    result = await store.get(job_id)
    assert result is not None
    return RecoveryJobView(**public_job(result))
