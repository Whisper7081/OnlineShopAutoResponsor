"""对外通知协议（捞人 / 定制订单转发 / 异常告警）。

放在 `core/` 而不是 `qq/`，是为了让管线只依赖抽象：
- `service/qq/` 实现本协议（QQ 群）；
- 管线不 import 任何 QQ 细节，换通知通道不改业务逻辑；
- 反向依赖被禁止（`service/qq/` 不得 import `service/agent/`）。

所有 Notifier 实现必须遵守：发送失败只能返回 False + 落审计，**不得抛异常**，
否则通知通道故障会拖垮自动回复主链路。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True, slots=True)
class CustomizationNotice:
    """定制订单转发：买家发来图片/附件或提到“定制”时触发。"""

    buyer_id: str
    buyer_nick: str
    text: str
    item_id: str | None = None
    image_urls: tuple[str, ...] = ()
    msg_id: str | None = None


@dataclass(frozen=True, slots=True)
class EscalationNotice:
    """捞人报告：Agent 不确定/护栏拦截/LLM 失败，已暂停自动回复。"""

    buyer_id: str
    buyer_nick: str
    reason: str
    last_message: str = ""
    item_id: str | None = None
    msg_id: str | None = None


@dataclass(frozen=True, slots=True)
class AlertNotice:
    """异常告警：仅告警，不自动处置（等人工确认）。"""

    kind: str
    title: str
    detail: str = ""
    target: str = ""
    extra: dict[str, str] = field(default_factory=dict)


class Notifier(Protocol):
    """通知通道抽象；实现方负责格式化、发送与审计。"""

    async def send_customization(self, notice: CustomizationNotice) -> bool:
        """转发定制订单；返回是否送达。"""
        ...

    async def send_escalation(self, notice: EscalationNotice) -> bool:
        """发送捞人报告；返回是否送达。"""
        ...

    async def send_alert(self, notice: AlertNotice) -> bool:
        """发送异常告警；返回是否送达。"""
        ...
