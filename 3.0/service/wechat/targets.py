"""个人微信通知目标解析。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class WechatTargetKind(StrEnum):
    ROOM = "room"
    CONTACT = "contact"


@dataclass(frozen=True, slots=True)
class WechatTarget:
    """一个个人微信目标；群聊用 room，单聊用 contact。"""

    kind: WechatTargetKind
    target: str


def parse_wechat_targets(raw: str) -> tuple[WechatTarget, ...]:
    """解析逗号分隔的 `room:<群名或 ID>,contact:<昵称或 ID>` 配置。

    错误信息不回显具体联系人/群标识，避免把个人信息写进启动日志。
    """

    targets: list[WechatTarget] = []
    seen: set[WechatTarget] = set()
    for index, piece in enumerate(raw.split(","), start=1):
        item = piece.strip()
        if not item:
            continue
        kind_raw, separator, value = item.partition(":")
        if not separator:
            raise ValueError(
                f"个人微信通知目标格式错误（第 {index} 项），应为 room:<群> 或 contact:<联系人>"
            )
        kind_name = kind_raw.strip().lower()
        if kind_name == "group":
            kind_name = "room"
        try:
            kind = WechatTargetKind(kind_name)
        except ValueError as exc:
            raise ValueError(
                f"个人微信通知目标类型错误（第 {index} 项），仅支持 room 或 contact"
            ) from exc
        target = value.strip()
        if not target:
            raise ValueError(f"个人微信通知目标为空（第 {index} 项）")
        if len(target) > 128:
            raise ValueError(f"个人微信通知目标过长（第 {index} 项）")
        item_target = WechatTarget(kind=kind, target=target)
        if item_target not in seen:
            seen.add(item_target)
            targets.append(item_target)
    if not targets:
        raise ValueError("至少配置一个个人微信通知目标")
    return tuple(targets)


def matches_wechat_target(
    target: WechatTarget,
    *,
    conversation_kind: WechatTargetKind,
    conversation_id: str,
    conversation_name: str = "",
    conversation_alias: str = "",
) -> bool:
    """按 ID、群名/昵称或别名匹配已配置的个人微信会话。"""
    if target.kind is not conversation_kind:
        return False
    names = {conversation_id, conversation_name, conversation_alias}
    names.discard("")
    return target.target in names
