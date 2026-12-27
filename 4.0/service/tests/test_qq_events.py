"""QQ 事件解析测试：群消息附件（图片）解析与上限。"""

from __future__ import annotations

from qq.events import MAX_ATTACHMENTS, parse_command_event
from qq.models import QQWebhookEvent

GROUP = "group-1"


def payload(*, attachments: object = None, content: str = "copysend buyer-1 你好") -> dict:
    data: dict[str, object] = {
        "id": "evt-1",
        "content": content,
        "group_openid": GROUP,
        "author": {"member_openid": "admin-1", "id": "admin-1"},
    }
    if attachments is not None:
        data["attachments"] = attachments
    return {"op": 0, "id": "outer-1", "t": "GROUP_AT_MESSAGE_CREATE", "d": data}


def parse(raw: dict) -> object:
    return parse_command_event(QQWebhookEvent.model_validate(raw))


def test_parses_image_attachments_and_drops_non_images() -> None:
    event = parse(
        payload(
            attachments=[
                {
                    "url": "https://cdn.example.com/a.png",
                    "width": 800,
                    "height": 600,
                    "content_type": "image/png",
                },
                {"url": "https://cdn.example.com/file.pdf", "content_type": "application/pdf"},
                {"url": "https://cdn.example.com/b.jpg", "width": "320", "height": "240"},
            ]
        )
    )

    assert event is not None
    images = event.image_attachments  # type: ignore[attr-defined]
    assert [image.url for image in images] == [
        "https://cdn.example.com/a.png",
        "https://cdn.example.com/b.jpg",
    ]
    assert images[0].width == 800
    assert images[0].height == 600
    assert images[1].width == 320  # 字符串数字也能解析


def test_attachment_count_is_capped() -> None:
    attachments = [
        {"url": f"https://cdn.example.com/{index}.png", "content_type": "image/png"}
        for index in range(MAX_ATTACHMENTS + 3)
    ]

    event = parse(payload(attachments=attachments))

    assert event is not None
    assert len(event.image_attachments) == MAX_ATTACHMENTS  # type: ignore[attr-defined]


def test_no_attachments_yields_empty_tuple() -> None:
    event = parse(payload())

    assert event is not None
    assert event.attachments == ()  # type: ignore[attr-defined]


def test_attachment_without_url_is_skipped() -> None:
    event = parse(payload(attachments=[{"content_type": "image/png"}, {"url": "  "}]))

    assert event is not None
    assert event.attachments == ()  # type: ignore[attr-defined]
