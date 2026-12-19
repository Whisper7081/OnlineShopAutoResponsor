from __future__ import annotations

import pytest

from wechat.targets import WechatTarget, WechatTargetKind, parse_wechat_targets


def test_parse_targets_supports_rooms_contacts_alias_and_deduplicates() -> None:
    targets = parse_wechat_targets(
        " room:运营群, contact:老板, room:运营群, group:售后群,  "
    )

    assert targets == (
        WechatTarget(kind=WechatTargetKind.ROOM, target="运营群"),
        WechatTarget(kind=WechatTargetKind.CONTACT, target="老板"),
        WechatTarget(kind=WechatTargetKind.ROOM, target="售后群"),
    )


@pytest.mark.parametrize(
    "raw",
    [
        "secret-target",
        "other:secret-target",
        "room:",
        "room:" + "x" * 129,
        " , ",
    ],
)
def test_invalid_targets_do_not_echo_identifier(raw: str) -> None:
    with pytest.raises(ValueError) as error:
        parse_wechat_targets(raw)

    assert "secret-target" not in str(error.value)
