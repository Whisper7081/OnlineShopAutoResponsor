"""企业微信智能机器人回复与主动推送客户端。"""

from __future__ import annotations

import base64
import hashlib
from collections.abc import Mapping
from dataclasses import dataclass

from core.audit import AuditEntry, AuditSink
from wecom.gateway import WecomGateway
from wecom.media import split_upload_chunks
from wecom.protocol import (
    new_req_id,
    respond_frame,
    send_frame,
    send_media_frame,
    upload_media_chunk_frame,
    upload_media_finish_frame,
    upload_media_init_frame,
)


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

    async def send_image(
        self, chat_id: str, media_id: str, *, chat_type: int = 2
    ) -> WecomSendOutcome:
        req_id = new_req_id()
        return await self._send(
            send_media_frame(chat_id, "image", media_id, chat_type=chat_type, req_id=req_id),
            req_id=req_id,
            event="wecom.send.image",
        )

    async def send_file(
        self, chat_id: str, media_id: str, *, chat_type: int = 2
    ) -> WecomSendOutcome:
        req_id = new_req_id()
        return await self._send(
            send_media_frame(chat_id, "file", media_id, chat_type=chat_type, req_id=req_id),
            req_id=req_id,
            event="wecom.send.file",
        )

    async def upload_media(
        self, data: bytes, *, media_type: str = "image", filename: str = "image.png"
    ) -> str | None:
        try:
            chunks = split_upload_chunks(data)
            md5 = hashlib.md5(data).hexdigest()
            init_req_id = new_req_id()
            init_resp = await self._gateway.request(
                upload_media_init_frame(
                    media_type, filename, len(data), len(chunks), md5, req_id=init_req_id
                ),
                req_id=init_req_id,
            )
            _check_ok(init_resp, "init")
            upload_id = _extract_field(init_resp, "upload_id")
            if not upload_id:
                raise RuntimeError("init 回执缺少 upload_id")

            for index, chunk in enumerate(chunks):
                chunk_req_id = new_req_id()
                encoded = base64.b64encode(chunk).decode("ascii")
                chunk_resp = await self._gateway.request(
                    upload_media_chunk_frame(upload_id, index, encoded, req_id=chunk_req_id),
                    req_id=chunk_req_id,
                )
                _check_ok(chunk_resp, f"chunk[{index}]")

            finish_req_id = new_req_id()
            finish_resp = await self._gateway.request(
                upload_media_finish_frame(upload_id, req_id=finish_req_id),
                req_id=finish_req_id,
            )
            _check_ok(finish_resp, "finish")
            media_id = _extract_field(finish_resp, "media_id")
            if not media_id:
                raise RuntimeError("finish 回执缺少 media_id")
            self._audit.write(
                AuditEntry(
                    event="wecom.media.upload",
                    actor="wecom",
                    summary=f"素材上传成功 type={media_type} chunks={len(chunks)}",
                    result="ok",
                )
            )
            return media_id
        except Exception as exc:
            self._audit.write(
                AuditEntry(
                    event="wecom.media.failed",
                    actor="wecom",
                    summary=f"{type(exc).__name__}: {exc}"[:200],
                    result="failed",
                )
            )
            return None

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


def _check_ok(response: Mapping[str, object], stage: str) -> None:
    code = response.get("errcode", 0)
    if code not in (0, None):
        raise RuntimeError(f"{stage} 失败 errcode={code}")


def _extract_field(response: Mapping[str, object], field: str) -> str:
    body = response.get("body")
    if isinstance(body, Mapping):
        value = body.get(field)
        if isinstance(value, str) and value:
            return value
    top = response.get(field)
    return top if isinstance(top, str) else ""
