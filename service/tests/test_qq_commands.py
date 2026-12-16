"""群指令解析测试：宽容前缀、参数校验、普通聊天不误判。"""

from __future__ import annotations

import pytest

from qq.commands import USAGE_TEXT, Command, CommandKind, parse_command


@pytest.mark.parametrize(
    ("text", "kind", "buyer_id"),
    [
        ("pause buyer-1", CommandKind.PAUSE, "buyer-1"),
        ("resume buyer-1", CommandKind.RESUME, "buyer-1"),
        ("status buyer-1", CommandKind.STATUS, "buyer-1"),
        ("/pause buyer-1", CommandKind.PAUSE, "buyer-1"),
        ("／resume buyer-1", CommandKind.RESUME, "buyer-1"),
        ("  /STATUS  buyer-1  ", CommandKind.STATUS, "buyer-1"),
        ("<@!123456789> pause buyer-1", CommandKind.PAUSE, "buyer-1"),
        (" <@!abc> /resume buyer-1", CommandKind.RESUME, "buyer-1"),
        ("pause 1234567890", CommandKind.PAUSE, "1234567890"),
        ("pause user_01.a@b", CommandKind.PAUSE, "user_01.a@b"),
    ],
)
def test_parses_supported_commands(text: str, kind: CommandKind, buyer_id: str) -> None:
    command = parse_command(text)
    assert command.kind is kind
    assert command.buyer_id == buyer_id
    assert command.is_actionable is True


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("help", CommandKind.HELP),
        ("/帮助", CommandKind.HELP),
        ("你好，在吗", CommandKind.NOT_COMMAND),
        ("今天的单子有点多", CommandKind.NOT_COMMAND),
        ("", CommandKind.NOT_COMMAND),
        ("   ", CommandKind.NOT_COMMAND),
        ("<@!123>", CommandKind.NOT_COMMAND),
        ("pause", CommandKind.INVALID),
        ("pause a b", CommandKind.INVALID),
        ("/resume", CommandKind.INVALID),
        ("pause bad/id", CommandKind.INVALID),
        ("/unknowncmd", CommandKind.INVALID),
        ("/", CommandKind.INVALID),
    ],
)
def test_non_actionable_and_invalid(text: str, kind: CommandKind) -> None:
    command = parse_command(text)
    assert command.kind is kind
    assert command.is_actionable is False
    if kind is CommandKind.INVALID:
        assert command.error


def test_buyer_id_length_is_bounded() -> None:
    assert parse_command("pause " + "x" * 64).kind is CommandKind.PAUSE
    assert parse_command("pause " + "x" * 65).kind is CommandKind.INVALID


def test_usage_text_mentions_all_commands() -> None:
    for verb in ("pause", "resume", "status", "reply", "note"):
        assert verb in USAGE_TEXT


def test_command_dataclass_defaults() -> None:
    command = Command(kind=CommandKind.HELP)
    assert command.buyer_id is None
    assert command.content is None
    assert command.error is None


@pytest.mark.parametrize(
    ("text", "kind", "content"),
    [
        ("reply buyer-1 亲，这款可以定制，稍等", CommandKind.REPLY, "亲，这款可以定制，稍等"),
        ("/note buyer-1 已和买家说好明天发货", CommandKind.NOTE, "已和买家说好明天发货"),
        ("<@!99> /reply buyer-1 在的", CommandKind.REPLY, "在的"),
        ("note buyer-1 多个   空格  会 合并", CommandKind.NOTE, "多个 空格 会 合并"),
    ],
)
def test_reply_and_note_parse_content(
    text: str, kind: CommandKind, content: str
) -> None:
    command = parse_command(text)
    assert command.kind is kind
    assert command.buyer_id == "buyer-1"
    assert command.content == content
    assert command.is_actionable is True


@pytest.mark.parametrize(
    "text",
    [
        "reply buyer-1",
        "note buyer-1",
        "/reply",
        "reply",
        "reply buyer-1 " + "长" * 501,
    ],
)
def test_reply_and_note_require_valid_content(text: str) -> None:
    command = parse_command(text)
    assert command.kind is CommandKind.INVALID
    assert command.error


def test_reply_content_limit_boundary() -> None:
    assert parse_command("note buyer-1 " + "长" * 500).kind is CommandKind.NOTE


def test_copysend_parses_verbatim_text() -> None:
    command = parse_command("copysend buyer-1 这是 效果图 文字")
    assert command.kind is CommandKind.COPY_SEND
    assert command.buyer_id == "buyer-1"
    assert command.content == "这是 效果图 文字"


@pytest.mark.parametrize(
    "text",
    ["copysend buyer-1", "/copysend buyer-1", "copysend buyer-1   "],
)
def test_copysend_allows_empty_content_for_image_only(text: str) -> None:
    command = parse_command(text)
    assert command.kind is CommandKind.COPY_SEND
    assert command.buyer_id == "buyer-1"
    assert command.content == ""


def test_copysend_requires_buyer_id() -> None:
    command = parse_command("copysend")
    assert command.kind is CommandKind.INVALID
    assert command.error


def test_copysend_accepts_mention_prefix() -> None:
    command = parse_command("<@!bot123> copysend buyer-1 你好")
    assert command.kind is CommandKind.COPY_SEND
    assert command.content == "你好"


def test_copysend_content_limit() -> None:
    command = parse_command("copysend buyer-1 " + "长" * 501)
    assert command.kind is CommandKind.INVALID


@pytest.mark.parametrize(
    ("text", "kind", "target", "content", "quoted"),
    [
        ("pause 张三", CommandKind.PAUSE, "张三", None, False),
        ("resume 小王同学", CommandKind.RESUME, "小王同学", None, False),
        ("reply 张三 明天帮您发出", CommandKind.REPLY, "张三", "明天帮您发出", False),
        ('pause "小 明"', CommandKind.PAUSE, "小 明", None, True),
        ('reply “小 明” 好的没问题', CommandKind.REPLY, "小 明", "好的没问题", True),
        ('copysend "张 三" 看下这张图', CommandKind.COPY_SEND, "张 三", "看下这张图", True),
    ],
)
def test_parses_chinese_and_quoted_nicknames(
    text: str,
    kind: CommandKind,
    target: str,
    content: str | None,
    quoted: bool,
) -> None:
    command = parse_command(text)
    assert command.kind is kind
    assert command.buyer_id == target
    assert command.content == content
    assert command.target_is_quoted is quoted


@pytest.mark.parametrize(
    "text",
    [
        'pause "未闭合',
        'pause ""',
        "pause 张/三",
        "pause 张\\三",
    ],
)
def test_rejects_unclosed_quote_or_slash(text: str) -> None:
    assert parse_command(text).kind is CommandKind.INVALID
