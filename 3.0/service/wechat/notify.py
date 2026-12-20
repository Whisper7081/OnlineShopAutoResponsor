"""个人微信捞人 / 定制订单 / 告警通知实现。"""

from __future__ import annotations

import uuid

from core.audit import AuditEntry, AuditSink
from core.notify import AlertNotice, CustomizationNotice, EscalationNotice
from wechat.ports import WechatClient
from wechat.targets import WechatTarget

SUMMARY_LIMIT = 120


def _truncate(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    return text[: max(limit - 1, 0)] + "…"


def _nick(nick: str) -> str:
    return nick.strip() or "（昵称未获取）"


def format_escalation(notice: EscalationNotice, *, text_limit: int = 2000) -> str:
    lines = [
        "【个人微信·捞人】自动回复已暂停，请人工接管",
        f"买家：{_nick(notice.buyer_nick)}（{notice.buyer_id}）",
        f"商品ID：{notice.item_id or '未提供'}",
        f"原因：{notice.reason}",
        f"最后一条：{notice.last_message.strip() or '（无）'}",
        "处理完成后请在桌面端恢复自动回复。",
    ]
    return _truncate("\n".join(lines), text_limit)


def format_customization(notice: CustomizationNotice, *, text_limit: int = 2000) -> str:
    lines = [
        "【个人微信·定制订单】需要人工跟进",
        f"买家：{_nick(notice.buyer_nick)}（{notice.buyer_id}）",
        f"商品ID：{notice.item_id or '未提供'}",
        f"买家说：{notice.text.strip() or '（仅发送了图片/附件）'}",
    ]
    if notice.image_urls:
        lines.append(f"图片：{len(notice.image_urls)} 张")
        lines.extend(f"- {url}" for url in notice.image_urls[:3])
        if len(notice.image_urls) > 3:
            lines.append(f"- 其余 {len(notice.image_urls) - 3} 张省略")
    lines.append("请人工确认定制细节与报价，Agent 不承诺价格与交期。")
    return _truncate("\n".join(lines), text_limit)


def format_alert(notice: AlertNotice, *, text_limit: int = 2000) -> str:
    lines = [f"【个人微信·告警】{notice.title}"]
    if notice.detail:
        lines.append(notice.detail.strip())
    if notice.target:
        lines.append(f"对象：{notice.target}")
    lines.append("说明：仅告警，不自动处置，请人工确认。")
    return _truncate("\n".join(lines), text_limit)


class WechatNotifier:
    """通过个人微信桥接向配置的群/联系人发送通知。"""

    def __init__(
        self,
        *,
        client: WechatClient,
        targets: tuple[WechatTarget, ...],
        audit: AuditSink,
        text_limit: int = 2000,
    ) -> None:
        if not targets:
            raise ValueError("个人微信通知至少需要一个目标")
        self._client = client
        self._targets = targets
        self._audit = audit
        self._text_limit = max(text_limit, 1)

    @property
    def target_count(self) -> int:
        return len(self._targets)

    async def send_customization(self, notice: CustomizationNotice) -> bool:
        return await self._send(
            kind="customization",
            text=format_customization(notice, text_limit=self._text_limit),
            target_ref=notice.buyer_id,
            urgent=True,
        )

    async def send_escalation(self, notice: EscalationNotice) -> bool:
        return await self._send(
            kind="escalation",
            text=format_escalation(notice, text_limit=self._text_limit),
            target_ref=notice.buyer_id,
            urgent=True,
        )

    async def send_alert(self, notice: AlertNotice) -> bool:
        return await self._send(
            kind="alert",
            text=format_alert(notice, text_limit=self._text_limit),
            target_ref=notice.target or notice.kind,
            urgent=True,
        )

    async def _send(
        self, *, kind: str, text: str, target_ref: str, urgent: bool = False
    ) -> bool:
        any_ok = False
        for target in self._targets:
            request_id = uuid.uuid4().hex
            try:
                result = await self._client.send(
                    target, text, request_id=request_id, urgent=urgent
                )
                ok = result.ok
                attempts = result.attempts
                error = result.error
            except Exception as exc:
                ok = False
                attempts = 0
                error = type(exc).__name__
            any_ok = any_ok or ok
            self._audit.write(
                AuditEntry(
                    event="wechat.notify" if ok else "wechat.notify.failed",
                    actor="wechat.notify",
                    target=target_ref,
                    summary=_summary(kind, ok),
                    result="ok" if ok else "failed",
                    extra={
                        "kind": kind,
                        "target_kind": target.kind.value,
                        "attempts": str(attempts),
                        "error": (error or "")[:SUMMARY_LIMIT],
                    },
                )
            )
        return any_ok


def _summary(kind: str, ok: bool) -> str:
    label = {"escalation": "捞人", "customization": "定制订单", "alert": "告警"}.get(
        kind, "个人微信"
    )
    return f"{label}通知已发送" if ok else f"{label}通知发送失败"
