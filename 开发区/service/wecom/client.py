"""企业微信智能机器人回复与主动推送客户端。"""

from __future__ import annotations

from dataclasses import dataclass

from core.audit import AuditEntry, AuditSink
from wecom.gateway import WecomGateway
from wecom.protocol import new_req_id, respond_frame, send_frame


@dataclass(frozen=True, slots=True)
class WecomSendOutcome:
    ok: bool
    attempts: int = 0
    error: str | None = None


class WecomClient:
    def __init__(
        self,
        *,
        gateway: WecomGateway,
        audit: AuditSink,
        max_attempts: int = 3,
        timeout: float = 10.0,
    ) -> None:
        self._gateway = gateway
        self._audit = audit
        self._attempts = min(max(max_attempts, 1), 3)
        self._timeout = timeout

    async def respond(self, req_id: str, text: str) -> WecomSendOutcome:
        return await self._send(
            respond_frame(req_id, text), req_id=req_id, event="wecom.send.reply"
        )

    async def send_markdown(
        self, chat_id: str, text: str, *, chat_type: int = 2
    ) -> WecomSendOutcome:
        req_id = new_req_id()
        return await self._send(
            send_frame(chat_id, text, chat_type=chat_type, req_id=req_id),
            req_id=req_id,
            event="wecom.send.push",
        )

    async def _send(self, payload: str, *, req_id: str, event: str) -> WecomSendOutcome:
        error = ""
        attempts = 0
        for attempt in range(1, self._attempts + 1):
            attempts = attempt
            try:
                response = await self._gateway.request(payload, req_id=req_id)
                code = response.get("errcode", 0)
                if code in (0, None):
                    self._audit.write(
                        AuditEntry(event=event, actor="wecom", summary="消息发送成功", result="ok")
                    )
                    return WecomSendOutcome(ok=True)
                error = f"errcode={code}"
                if isinstance(code, int) and 40000 <= code < 50000:
                    break
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"[:200]
            if attempt < self._attempts:
                continue
        self._audit.write(
            AuditEntry(
                event="wecom.send.failed",
                actor="wecom",
                summary=error or "发送失败",
                result="failed",
            )
        )
        return WecomSendOutcome(ok=False, attempts=attempts, error=error or "发送失败")
