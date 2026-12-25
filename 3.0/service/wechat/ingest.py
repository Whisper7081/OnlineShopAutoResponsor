"""个人微信入站消息处理：只允许已配置会话进入共享指令派发器。"""

from __future__ import annotations

from core.audit import AuditEntry, AuditSink
from core.channel import ChannelEvent
from core.unified_pipeline import ChannelDispatchResult, UnifiedPipeline, UnifiedStatus
from wechat.models import WechatEventResponse, WechatInboundEvent
from wechat.runtime import WechatRuntime
from wechat.targets import WechatTargetKind, matches_wechat_target


async def handle_wechat_event(
    *,
    runtime: WechatRuntime,
    audit: AuditSink,
    payload: WechatInboundEvent,
    pipeline: UnifiedPipeline | None = None,
) -> WechatEventResponse:
    if runtime.dispatcher is None:
        audit.write(
            AuditEntry(
                event="wechat.event.ignored",
                actor="wechat",
                summary="个人微信指令派发器未装配",
                result="skipped",
            )
        )
        return WechatEventResponse(ok=False, reason="commands_disabled")

    dispatcher = runtime.dispatcher
    kind = WechatTargetKind(payload.conversation_kind)
    event = ChannelEvent(
        channel="wechat",
        event_id=payload.event_id,
        conversation_id=payload.conversation_id,
        sender_id=payload.sender_id,
        text=payload.text,
        is_group=kind is WechatTargetKind.ROOM,
        raw_type=payload.msg_type,
        instance_id="wechat_default",
    )

    async def _process_one(ev: ChannelEvent) -> ChannelDispatchResult:
        allowed = any(
            matches_wechat_target(
                target,
                conversation_kind=kind,
                conversation_id=payload.conversation_id,
                conversation_name=payload.conversation_name,
                conversation_alias=payload.conversation_alias,
            )
            for target in runtime.targets
        )
        if not allowed:
            audit.write(
                AuditEntry(
                    event="wechat.event.ignored",
                    actor="wechat",
                    summary="非允许的个人微信会话，已忽略",
                    result="skipped",
                )
            )
            return ChannelDispatchResult(handled=False, reason="other_conversation")

        outcome = await dispatcher.handle(ev)
        return ChannelDispatchResult(
            handled=outcome.handled,
            reply=outcome.reply,
            reason=outcome.reason or "",
        )

    if pipeline is not None:
        unified = await pipeline.dispatch_channel(event, handler=_process_one)
        if unified.status is UnifiedStatus.ADAPTER_STOPPED:
            return WechatEventResponse(handled=False, reason="adapter_stopped")
        return WechatEventResponse(
            handled=unified.status is UnifiedStatus.COMMAND_HANDLED,
            reason=unified.reason,
            reply=unified.reply,
        )

    result = await _process_one(event)
    return WechatEventResponse(
        handled=result.handled,
        reason=result.reason,
        reply=result.reply,
    )
