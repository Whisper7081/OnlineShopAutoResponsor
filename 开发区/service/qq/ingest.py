"""事件处理入口：webhook 与 WebSocket 两条接入方式共用同一套业务逻辑。

处理顺序：
1. 解析报文 → 指令事件（不支持的报文忽略并审计）；
2. 只接受配置的目标群（其它群忽略并审计）；
3. 交给 `CommandDispatcher`（白名单 / 幂等 / 状态机）；
4. 有回复则发回触发的群。

这样无论事件来自 `POST /api/qq/events` 还是 WebSocket 推送，行为完全一致。
"""

from __future__ import annotations

from core.audit import AuditEntry, AuditSink
from qq.events import parse_command_event
from qq.models import QQEventResponse, QQWebhookEvent
from qq.runtime import QQRuntime


async def handle_event(
    *, runtime: QQRuntime, audit: AuditSink, payload: QQWebhookEvent
) -> QQEventResponse:
    event = parse_command_event(payload)
    if event is None:
        audit.write(
            AuditEntry(
                event="qq.event.ignored",
                actor="qq",
                summary=f"不支持的事件 op={payload.op} t={payload.t or '-'}",
                result="skipped",
            )
        )
        return QQEventResponse(ok=True, handled=False, reason="unsupported_event")

    if event.group_openid != runtime.group_openid:
        # 只处理配置的目标群，其它群的消息一律不执行
        audit.write(
            AuditEntry(
                event="qq.event.ignored",
                actor=f"qq:{event.sender_id}",
                target=event.group_openid,
                summary="非目标群的消息，已忽略",
                result="skipped",
            )
        )
        return QQEventResponse(ok=True, handled=False, reason="other_group")

    outcome = await runtime.dispatcher.handle(event)
    replied = False
    if outcome.reply:
        # 指令回复走**被动回复**（带触发消息 msg_id），不消耗主动消息额度
        sent = await runtime.client.send_group_message(
            outcome.reply,
            group_openid=event.group_openid,
            reply_to_msg_id=event.event_id or None,
        )
        replied = sent.ok
    return QQEventResponse(
        ok=True, handled=outcome.handled, replied=replied, reason=outcome.reason
    )
