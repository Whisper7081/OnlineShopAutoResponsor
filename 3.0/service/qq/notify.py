"""QQ 群通知实现：捞人报告 / 定制订单转发 / 异常告警。

三条链路对应 `core.notify.Notifier`，格式化与发送都在这里；
发送结果落审计（`qq.notify`），失败只返回 False —— 通知通道不能打断主链路。
"""

from __future__ import annotations

from core.audit import AuditEntry, AuditSink
from core.notify import (
    AlertNotice,
    CustomizationNotice,
    EscalationNotice,
    ReplyReportBatch,
    ReplyReportNotice,
)
from qq.client import QQBotClient

#: 审计摘要上限。
SUMMARY_LIMIT = 120
#: 单条通知最多列出的图片数量，避免消息过长。
MAX_LISTED_IMAGES = 3
#: 定制通知里真正以图片消息发出的最大张数（其余只列 URL）。
MAX_SENT_IMAGES = 3


def _truncate(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    return text[: max(limit - 1, 0)] + "…"


def _nick(nick: str) -> str:
    return nick.strip() or "（昵称未获取）"


def format_customization(notice: CustomizationNotice, *, text_limit: int = 800) -> str:
    """定制订单转发模板：只描述事实，不替人工做价格/交期判断。"""
    lines = [
        "【定制订单】需要人工跟进",
        f"买家：{_nick(notice.buyer_nick)}（{notice.buyer_id}）",
        f"商品ID：{notice.item_id or '未提供'}",
        f"买家说：{notice.text.strip() or '（仅发送了图片/附件）'}",
    ]
    if notice.image_urls:
        lines.append(f"图片：{len(notice.image_urls)} 张")
        lines.extend(f"- {url}" for url in notice.image_urls[:MAX_LISTED_IMAGES])
        if len(notice.image_urls) > MAX_LISTED_IMAGES:
            lines.append(f"- 其余 {len(notice.image_urls) - MAX_LISTED_IMAGES} 张省略")
    lines.append("建议：请人工确认定制细节与报价；Agent 不承诺价格与交期。")
    return _truncate("\n".join(lines), text_limit)


def format_escalation(notice: EscalationNotice, *, text_limit: int = 800) -> str:
    """捞人报告模板：说清为什么需要人接管、怎么恢复。"""
    nick = notice.buyer_nick.strip()
    if nick:
        target = f'"{nick}"' if " " in nick else nick
        resume_line = f"恢复方式：群里发送 resume {target}（或 resume {notice.buyer_id}）"
    else:
        resume_line = f"恢复方式：群里发送 resume {notice.buyer_id}"
    lines = [
        "【捞人】自动回复已暂停，请人工接管",
        f"买家：{_nick(notice.buyer_nick)}（{notice.buyer_id}）",
        f"商品ID：{notice.item_id or '未提供'}",
        f"原因：{notice.reason}",
        f"最后一条：{notice.last_message.strip() or '（无）'}",
        resume_line,
    ]
    return _truncate("\n".join(lines), text_limit)


def format_alert(notice: AlertNotice, *, text_limit: int = 800) -> str:
    """异常告警模板：仅告警，明确要求人工确认。"""
    lines = [f"【告警】{notice.title}"]
    if notice.detail:
        lines.append(notice.detail.strip())
    if notice.target:
        lines.append(f"对象：{notice.target}")
    lines.append("说明：仅告警，不自动处置，请人工确认。")
    return _truncate("\n".join(lines), text_limit)


_CHANNEL_LABELS = {
    "xianyu": "闲鱼",
    "wecom": "企业微信",
    "wechat": "个人微信",
    "qq": "QQ",
}


def format_reply_report(notice: ReplyReportNotice, *, text_limit: int = 800) -> str:
    """回复汇报模板：谁在哪个渠道回了什么，只陈述事实。"""
    label = _CHANNEL_LABELS.get(notice.channel, notice.channel)
    lines = [
        f"【回复汇报】{label}",
        f"对象：{notice.target_ref}",
        f"内容：{notice.text.strip() or '（空）'}",
        f"操作者：{notice.actor}",
    ]
    return _truncate("\n".join(lines), text_limit)


def format_reply_batch(batch: ReplyReportBatch, *, text_limit: int = 800) -> str:
    """合并汇报模板：一条消息里列出窗口内的多条回复，超长省略。"""
    total = len(batch.notices)
    lines = [f"【回复汇报】本时段 {total} 条"]
    for notice in batch.notices[:12]:
        label = _CHANNEL_LABELS.get(notice.channel, notice.channel)
        mode = "人工" if notice.mode != "auto" else "自动"
        snippet = notice.text.strip().replace("\n", " ")[:60]
        lines.append(f"· {label} {notice.target_ref}（{mode}）：{snippet or '（空）'}")
    if total > 12:
        lines.append(f"… 其余 {total - 12} 条省略")
    return _truncate("\n".join(lines), text_limit)


class QQGroupNotifier:
    """`Notifier` 的 QQ 群实现。"""

    def __init__(
        self,
        *,
        client: QQBotClient,
        group_openid: str,
        audit: AuditSink,
        text_limit: int = 800,
    ) -> None:
        if not group_openid:
            raise ValueError("group_openid 不能为空，无法确定通知目标群")
        self._client = client
        self._group_openid = group_openid
        self._audit = audit
        self._text_limit = text_limit

    @property
    def group_openid(self) -> str:
        return self._group_openid

    # ------------------------------------------------------------------ 三条链路
    async def send_customization(self, notice: CustomizationNotice) -> bool:
        """定制通知：先把买家图真发到群里，再发文字摘要。

        图片失败不影响文字（文字里本来也带 URL 兜底）；是否成功以文字消息为准。
        """
        if notice.image_urls:
            await self._send_images(notice)
        return await self._send(
            kind="customization",
            text=format_customization(notice, text_limit=self._text_limit),
            target=notice.buyer_id,
        )

    async def send_escalation(self, notice: EscalationNotice) -> bool:
        return await self._send(
            kind="escalation",
            text=format_escalation(notice, text_limit=self._text_limit),
            target=notice.buyer_id,
        )

    async def send_alert(self, notice: AlertNotice) -> bool:
        return await self._send(
            kind="alert",
            text=format_alert(notice, text_limit=self._text_limit),
            target=notice.target or notice.kind,
        )

    async def send_reply_report(self, notice: ReplyReportNotice) -> bool:
        return await self._send(
            kind="reply_report",
            text=format_reply_report(notice, text_limit=self._text_limit),
            target=notice.target_ref,
        )

    async def send_reply_batch(self, batch: ReplyReportBatch) -> bool:
        return await self._send(
            kind="reply_report",
            text=format_reply_batch(batch, text_limit=self._text_limit),
            target=f"batch:{len(batch.notices)}",
        )

    # ------------------------------------------------------------------ 内部
    async def _send_images(self, notice: CustomizationNotice) -> None:
        """把买家图以图片消息发到群里；单张失败只记审计，不抛异常。"""
        for url in notice.image_urls[:MAX_SENT_IMAGES]:
            attempts = 0
            error: str | None = None
            try:
                outcome = await self._client.send_group_image(url, group_openid=self._group_openid)
                ok = outcome.ok
                attempts = outcome.attempts
                error = outcome.error
            except Exception as exc:  # 通知通道异常绝不上抛
                ok = False
                error = f"{type(exc).__name__}: {exc}"
            self._write(
                event="qq.notify.image",
                kind="customization",
                target=notice.buyer_id,
                result="ok" if ok else "failed",
                summary="定制图片转发" if ok else "定制图片转发失败",
                attempts=attempts,
                error=error,
            )

    async def _send(self, *, kind: str, text: str, target: str) -> bool:
        try:
            outcome = await self._client.send_group_message(text, group_openid=self._group_openid)
        except Exception as exc:  # 通知失败绝不能抛进管线；按失败落审计
            detail = f"{type(exc).__name__}: {exc}"
            self._write(
                kind=kind,
                target=target,
                result="failed",
                summary=detail[:SUMMARY_LIMIT],
                attempts=0,
                error=detail,
            )
            return False

        self._write(
            kind=kind,
            target=target,
            result="ok" if outcome.ok else "failed",
            summary=text.splitlines()[0] if text else kind,
            attempts=outcome.attempts,
            error=outcome.error,
        )
        return outcome.ok

    def _write(
        self,
        *,
        kind: str,
        target: str,
        result: str,
        summary: str,
        attempts: int,
        error: str | None,
        event: str = "qq.notify",
    ) -> None:
        self._audit.write(
            AuditEntry(
                event=event,
                actor="notifier",
                target=target,
                summary=summary[:SUMMARY_LIMIT],
                result=result,
                extra={
                    "kind": kind,
                    "attempts": str(attempts),
                    "error": (error or "")[:SUMMARY_LIMIT],
                },
            )
        )
