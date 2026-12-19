"""个人微信入站消息处理：只允许已配置会话进入共享指令派发器。"""

from __future__ import annotations

from core.audit import AuditEntry, AuditSink
from core.channel import ChannelEvent
from wechat.models import WechatEventResponse, WechatInboundEvent
from wechat.runtime import WechatRuntime
from wechat.targets import WechatTargetKind, matches_wechat_target


async def handle_wechat_event(
    *,
    runtime: WechatRuntime,
    audit: AuditSink,
    payload: WechatInboundEvent,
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

    kind = WechatTargetKind(payload.conversation_kind)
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
        return WechatEventResponse(handled=False, reason="other_conversation")

    event = ChannelEvent(
        channel="wechat",
        event_id=payload.event_id,
        conversation_id=payload.conversation_id,
        sender_id=payload.sender_id,
        text=payload.text,
        is_group=kind is WechatTargetKind.ROOM,
        raw_type=payload.msg_type,
    )
    outcome = await runtime.dispatcher.handle(event)
    return WechatEventResponse(
        handled=outcome.handled,
        reason=outcome.reason,
        reply=outcome.reply,
    )
