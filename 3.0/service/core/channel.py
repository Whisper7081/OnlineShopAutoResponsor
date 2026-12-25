"""通道无关的内部事件与派发配置；不包含平台连接或凭据。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


def format_umo(instance_id: str, target_type: str, target_id: str) -> str:
    """生成统一消息寻址 UMO：`<instance>:<target_type>:<target_id>`。"""
    inst = instance_id.strip()
    ttype = target_type.strip()
    tid = target_id.strip()
    if not inst or not ttype or not tid:
        raise ValueError("UMO 组成部分不能为空")
    if ":" in inst or ":" in ttype:
        raise ValueError("instance_id 与 target_type 不能包含 ':'")
    return f"{inst}:{ttype}:{tid}"


def parse_umo(umo: str) -> tuple[str, str, str]:
    """解析 UMO 为 `(instance_id, target_type, target_id)`；非法格式抛 ValueError。"""
    parts = umo.strip().split(":", 2)
    if len(parts) != 3 or not all(p.strip() for p in parts):
        raise ValueError(f"非法 UMO 格式: {umo!r}")
    return parts[0].strip(), parts[1].strip(), parts[2].strip()


@dataclass(frozen=True, slots=True)
class ChannelAttachment:
    url: str
    width: int = 0
    height: int = 0
    content_type: str = ""
    aes_key: str = ""


class ImageAttachment(Protocol):
    @property
    def url(self) -> str: ...

    @property
    def width(self) -> int: ...

    @property
    def height(self) -> int: ...

    @property
    def content_type(self) -> str: ...


class CommandEvent(Protocol):
    @property
    def event_id(self) -> str: ...

    @property
    def sender_id(self) -> str: ...

    @property
    def group_openid(self) -> str: ...

    @property
    def text(self) -> str: ...

    @property
    def image_attachments(self) -> tuple[ImageAttachment, ...]: ...


@dataclass(frozen=True, slots=True)
class ChannelEvent:
    channel: str
    event_id: str
    conversation_id: str
    sender_id: str
    text: str
    attachments: tuple[ChannelAttachment, ...] = ()
    is_group: bool = True
    reply_token: str = ""
    raw_type: str = ""
    instance_id: str = ""
    target_type: str = ""

    @property
    def umo(self) -> str:
        """统一寻址标识；未显式指定 instance_id/target_type 时按 channel/is_group 推导。"""
        inst = self.instance_id.strip() or self.channel.strip()
        if self.target_type.strip():
            ttype = self.target_type.strip()
        elif self.channel == "xianyu":
            ttype = "buyer"
        else:
            ttype = "group" if self.is_group else "user"
        return format_umo(inst, ttype, self.conversation_id)

    @property
    def group_openid(self) -> str:
        return self.conversation_id

    @property
    def image_attachments(self) -> tuple[ChannelAttachment, ...]:
        return tuple(a for a in self.attachments if a.content_type.startswith("image/"))


@dataclass(frozen=True, slots=True)
class ChannelProfile:
    name: str = "qq"
    audit_prefix: str = "qq"
    actor_prefix: str = "qq"
    pause_reason_prefix: str = "qq_"
    display_name: str = "QQ"
    admin_setting: str = "QQ_ADMIN_USER_IDS"


QQ_PROFILE = ChannelProfile()
WECOM_PROFILE = ChannelProfile(
    name="wecom",
    audit_prefix="wecom",
    actor_prefix="wecom",
    pause_reason_prefix="wecom_",
    display_name="企业微信",
    admin_setting="WECOM_ADMIN_USER_IDS",
)
WECHAT_PROFILE = ChannelProfile(
    name="wechat",
    audit_prefix="wechat",
    actor_prefix="wechat",
    pause_reason_prefix="wechat_",
    display_name="个人微信",
    admin_setting="WECHAT_ADMIN_USER_IDS",
)
