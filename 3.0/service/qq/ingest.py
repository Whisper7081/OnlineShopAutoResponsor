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
from core.channel import ChannelEvent
from core.unified_pipeline import ChannelDispatchResult, UnifiedPipeline, UnifiedStatus
from qq.events import parse_command_event
from qq.models import QQEventResponse, QQWebhookEvent
from qq.runtime import QQRuntime


async def handle_event(
    *,
    runtime: QQRuntime,
    audit: AuditSink,
    payload: QQWebhookEvent,
    pipeline: UnifiedPipeline | None = None,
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

    async def _process_one() -> ChannelDispatchResult:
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
            return ChannelDispatchResult(handled=False, reason="other_group")

        outcome = await runtime.dispatcher.handle(event)
        return ChannelDispatchResult(
            handled=outcome.handled,
            reply=outcome.reply,
            reason=outcome.reason or "",
        )

    if pipeline is not None:
        ch_event = ChannelEvent(
            channel="qq",
            event_id=event.event_id,
            conversation_id=event.group_openid,
            sender_id=event.sender_id,
            text=event.text,
            is_group=True,
            instance_id="qq_default",
            target_type="group",
        )
        unified = await pipeline.dispatch_channel(
            ch_event, handler=lambda _ev: _process_one()
        )
        if unified.status is UnifiedStatus.ADAPTER_STOPPED:
            return QQEventResponse(
                ok=True, handled=False, replied=False, reason="adapter_stopped"
            )
        result = ChannelDispatchResult(
            handled=unified.status is UnifiedStatus.COMMAND_HANDLED,
            reply=unified.reply,
            reason=unified.reason,
        )
    else:
        result = await _process_one()

    if result.reason == "other_group":
        return QQEventResponse(ok=True, handled=False, reason="other_group")

    replied = False
    if result.reply:
        # 指令回复走**被动回复**（带触发消息 msg_id），不消耗主动消息额度
        sent = await runtime.client.send_group_message(
            result.reply,
            group_openid=event.group_openid,
            reply_to_msg_id=event.event_id or None,
        )
        replied = sent.ok
    return QQEventResponse(ok=True, handled=result.handled, replied=replied, reason=result.reason)
