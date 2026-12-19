"""企业微信机器人与 webhook 通知器。"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable

import httpx

from core.audit import AuditEntry, AuditSink
from core.notify import AlertNotice, CustomizationNotice, EscalationNotice
from wecom.client import WecomClient
from wecom.media import (
    MAX_BOT_IMAGE_BYTES,
    MAX_SENT_IMAGES,
    MAX_WEBHOOK_IMAGE_BYTES,
    build_webhook_image_payload,
    download_media,
)


class WecomWebhookNotifier:
    def __init__(
        self,
        *,
        webhook_url: str,
        audit: AuditSink,
        text_limit: int = 4000,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._url = webhook_url
        self._audit = audit
        self._limit = max(text_limit, 1)
        self._http = http or httpx.AsyncClient(timeout=10.0)
        self._owns_http = http is None
        self._clock = clock
        self._sent: deque[float] = deque()

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def send_customization(self, notice: CustomizationNotice) -> bool:
        text = (
            f"【定制订单】{notice.buyer_nick or notice.buyer_id}：{notice.text or '请人工查看附件'}"
        )
        ok = await self._send(text)
        if ok and notice.image_urls:
            for url in notice.image_urls[:MAX_SENT_IMAGES]:
                await self.send_image_url(url)
        return ok

    async def send_image_url(self, url: str) -> bool:
        now = self._clock()
        while self._sent and now - self._sent[0] >= 60.0:
            self._sent.popleft()
        if len(self._sent) >= 20:
            self._audit.write(
                AuditEntry(
                    event="wecom.notify.failed",
                    actor="wecom.webhook",
                    summary="webhook 已达到每分钟 20 条限额",
                    result="failed",
                )
            )
            return False
        try:
            data, _content_type = await download_media(
                url, http=self._http, max_bytes=MAX_WEBHOOK_IMAGE_BYTES
            )
            payload = build_webhook_image_payload(data)
            response = await self._http.post(self._url, json=payload)
            response.raise_for_status()
            body = response.json()
            ok = isinstance(body, dict) and body.get("errcode", 0) == 0
            summary = (
                "webhook 图片通知已发送"
                if ok
                else (
                    "企微 webhook errcode="
                    f"{body.get('errcode') if isinstance(body, dict) else 'invalid'}"
                )
            )
        except Exception as exc:
            ok = False
            summary = type(exc).__name__
        if ok:
            self._sent.append(now)
        self._audit.write(
            AuditEntry(
                event="wecom.notify.image" if ok else "wecom.notify.failed",
                actor="wecom.webhook",
                summary=summary,
                result="ok" if ok else "failed",
            )
        )
        return ok

    async def send_escalation(self, notice: EscalationNotice) -> bool:
        text = (
            f"【捞人】{notice.buyer_nick or notice.buyer_id}：{notice.reason}。"
            f"请人工接管后发送 resume {notice.buyer_id}。"
        )
        return await self._send(text)

    async def send_alert(self, notice: AlertNotice) -> bool:
        text = f"【告警】{notice.title}\n{notice.detail}\n仅告警，请人工确认。"
        return await self._send(text)

    async def _send(self, text: str) -> bool:
        now = self._clock()
        while self._sent and now - self._sent[0] >= 60.0:
            self._sent.popleft()
        if len(self._sent) >= 20:
            self._audit.write(
                AuditEntry(
                    event="wecom.notify.failed",
                    actor="wecom.webhook",
                    summary="webhook 已达到每分钟 20 条限额",
                    result="failed",
                )
            )
            return False
        content = text[: self._limit]
        try:
            response = await self._http.post(
                self._url, json={"msgtype": "markdown", "markdown": {"content": content}}
            )
            response.raise_for_status()
            data = response.json()
            ok = isinstance(data, dict) and data.get("errcode", 0) == 0
            summary = (
                "webhook 通知已发送"
                if ok
                else (
                    "企微 webhook errcode="
                    f"{data.get('errcode') if isinstance(data, dict) else 'invalid'}"
                )
            )
        except Exception as exc:
            ok = False
            # HTTP client exceptions may include the webhook URL, which contains a secret key.
            summary = type(exc).__name__
        if ok:
            self._sent.append(now)
        self._audit.write(
            AuditEntry(
                event="wecom.notify" if ok else "wecom.notify.failed",
                actor="wecom.webhook",
                summary=summary,
                result="ok" if ok else "failed",
            )
        )
        return ok


class WecomBotNotifier:
    def __init__(
        self,
        *,
        client: WecomClient,
        target_chat_id: str,
        audit: AuditSink,
        text_limit: int = 4000,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self._client = client
        self._target = target_chat_id
        self._audit = audit
        self._limit = max(text_limit, 1)
        self._http = http
        self._owns_http = False

    async def aclose(self) -> None:
        if self._owns_http and self._http is not None:
            await self._http.aclose()

    async def send_customization(self, notice: CustomizationNotice) -> bool:
        ok = await self._send(
            f"【定制订单】{notice.buyer_nick or notice.buyer_id}：{notice.text or '请人工查看附件'}"
        )
        if ok and notice.image_urls and self._http is not None:
            for url in notice.image_urls[:MAX_SENT_IMAGES]:
                await self.send_image_url(url)
        return ok

    async def send_image_url(self, url: str) -> bool:
        if self._http is None:
            return False
        try:
            data, content_type = await download_media(
                url, http=self._http, max_bytes=MAX_BOT_IMAGE_BYTES
            )
            ext = "jpg" if "jpeg" in content_type or "jpg" in content_type else "png"
            media_id = await self._client.upload_media(
                data, media_type="image", filename=f"image.{ext}"
            )
            if not media_id:
                raise RuntimeError("媒体上传失败")
            result = await self._client.send_image(self._target, media_id)
            ok = result.ok
            summary = "智能机器人图片通知已发送" if ok else (result.error or "发送失败")
        except Exception as exc:
            ok = False
            summary = type(exc).__name__
        self._audit.write(
            AuditEntry(
                event="wecom.notify.image" if ok else "wecom.notify.failed",
                actor="wecom.bot",
                summary=summary,
                result="ok" if ok else "failed",
            )
        )
        return ok

    async def send_escalation(self, notice: EscalationNotice) -> bool:
        return await self._send(
            f"【捞人】{notice.buyer_nick or notice.buyer_id}：{notice.reason}。"
            f"请人工接管后发送 resume {notice.buyer_id}。"
        )

    async def send_alert(self, notice: AlertNotice) -> bool:
        return await self._send(f"【告警】{notice.title}\n{notice.detail}\n仅告警，请人工确认。")

    async def _send(self, text: str) -> bool:
        try:
            result = await self._client.send_markdown(self._target, text[: self._limit])
            ok = result.ok
            summary = "智能机器人通知已发送" if ok else (result.error or "发送失败")
        except Exception as exc:
            ok = False
            summary = type(exc).__name__
        self._audit.write(
            AuditEntry(
                event="wecom.notify" if ok else "wecom.notify.failed",
                actor="wecom.bot",
                summary=summary,
                result="ok" if ok else "failed",
            )
        )
        return ok

