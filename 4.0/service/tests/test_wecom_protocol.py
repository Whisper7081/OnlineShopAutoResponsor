from __future__ import annotations

import json

import pytest

from wecom.events import parse_message
from wecom.protocol import respond_frame, send_frame, strip_bot_mention, truncate_utf8


def test_mention_prefix_is_removed_only_at_start() -> None:
    assert strip_bot_mention("  小助手： pause buyer-1", "小助手") == "pause buyer-1"
    assert strip_bot_mention("这句话提到小助手", "小助手") == "这句话提到小助手"


def test_utf8_truncation_never_splits_a_character() -> None:
    result = truncate_utf8("你好世界", 7)
    assert result == "你好"
    assert len(result.encode("utf-8")) <= 7


def test_frames_preserve_req_id_and_finish() -> None:
    reply = json.loads(respond_frame("req-1", "收到"))
    assert reply["cmd"] == "aibot_respond_msg"
    assert reply["headers"]["req_id"] == "req-1"
    assert reply["body"]["stream"] == {"id": "req-1", "finish": True, "content": "收到"}

    push = json.loads(send_frame("chat-1", "提醒"))
    assert push["cmd"] == "aibot_send_msg"
    assert push["body"]["chatid"] == "chat-1"
    assert push["body"]["chat_type"] == 2
    assert push["body"]["msgtype"] == "markdown"


def test_parse_target_group_text_message() -> None:
    event = parse_message(
        {
            "cmd": "aibot_msg_callback",
            "headers": {"req_id": "req-2"},
            "body": {
                "msgid": "msg-1",
                "aibotid": "bot-1",
                "chatid": "chat-1",
                "chattype": "group",
                "from": {"userid": "user-1"},
                "msgtype": "text",
                "text": {"content": "客服 pause buyer-1"},
            },
        },
        target_chat_id="chat-1",
        bot_id="bot-1",
        bot_name="客服",
    )
    assert event is not None
    assert (event.channel, event.event_id, event.sender_id, event.text) == (
        "wecom",
        "msg-1",
        "user-1",
        "pause buyer-1",
    )
    assert event.reply_token == "req-2"


@pytest.mark.parametrize(
    ("override", "target", "bot", "expected"),
    [
        ({"chattype": "single"}, "chat-1", "bot-1", False),
        ({"chatid": "chat-2"}, "chat-1", "bot-1", False),
        ({"aibotid": "other"}, "chat-1", "bot-1", False),
    ],
)
def test_parse_message_rejects_wrong_scope(override, target, bot, expected) -> None:
    body = {
        "msgid": "msg-1",
        "aibotid": "bot-1",
        "chatid": "chat-1",
        "chattype": "group",
        "from": {"userid": "user-1"},
        "msgtype": "text",
        "text": {"content": "help"},
    }
    body.update(override)
    result = parse_message(
        {"cmd": "aibot_msg_callback", "headers": {}, "body": body},
        target_chat_id=target,
        bot_id=bot,
    )
    assert (result is not None) is expected


def test_parse_mixed_message_keeps_only_text_segments() -> None:
    result = parse_message(
        {
            "cmd": "aibot_msg_callback",
            "headers": {},
            "body": {
                "msgid": "m",
                "chatid": "c",
                "chattype": "group",
                "from": {"userid": "u"},
                "msgtype": "mixed",
                "mixed": {
                    "msg_item": [
                        {"msgtype": "text", "text": {"content": "first"}},
                        {"msgtype": "image", "image": {"url": "private"}},
                        {"msgtype": "text", "text": {"content": "second"}},
                    ]
                },
            },
        },
        target_chat_id="c",
    )
    assert result is not None and result.text == "first\nsecond"
