"""规则加载测试：缺失必须失败、sha256 稳定、system prompt 必须包含规则原文。"""

from __future__ import annotations

import hashlib
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agent.rules import (
    BOUNDARY_DECLARATION,
    ReplyRules,
    ReplyRulesError,
    build_system_prompt,
    load_reply_rules,
)

# 真实产品规则文件：service/tests/ -> service/ -> 仓库根 -> agent/reply-rules.md
RULES_PATH = Path(__file__).resolve().parents[2] / "agent" / "reply-rules.md"

SAMPLE_RULES = "## 角色\n你是闲鱼店铺的客服助手。\n\n## 不确定性处理\n稍等，我帮您确认一下。\n"


def _write_rules(tmp_path: Path, content: str) -> Path:
    """按 UTF-8/LF 原样落盘（不用 write_text，避免 Windows 换行翻译干扰断言）。"""
    path = tmp_path / "reply-rules.md"
    path.write_bytes(content.encode("utf-8"))
    return path


def test_load_reply_rules_success(tmp_path: Path) -> None:
    rules_file = _write_rules(tmp_path, SAMPLE_RULES)

    rules = load_reply_rules(rules_file)

    assert isinstance(rules, ReplyRules)
    assert rules.text == SAMPLE_RULES
    assert rules.sha256 == hashlib.sha256(SAMPLE_RULES.encode("utf-8")).hexdigest()
    assert rules.path == rules_file
    loaded_at = datetime.fromisoformat(rules.loaded_at)
    assert loaded_at.utcoffset() == timedelta(0), "loaded_at 必须是 UTC ISO 时间"
    assert loaded_at <= datetime.now(UTC) + timedelta(seconds=1)


def test_reply_rules_is_frozen(tmp_path: Path) -> None:
    rules = load_reply_rules(_write_rules(tmp_path, SAMPLE_RULES))

    with pytest.raises(FrozenInstanceError):
        rules.text = "被篡改的规则"  # type: ignore[misc]


def test_missing_file_raises(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist.md"

    with pytest.raises(ReplyRulesError, match="不存在"):
        load_reply_rules(missing)


def test_directory_path_raises(tmp_path: Path) -> None:
    with pytest.raises(ReplyRulesError, match="不是普通文件"):
        load_reply_rules(tmp_path)


@pytest.mark.parametrize("content", ["", "   ", "\n\t\n"])
def test_empty_content_raises(tmp_path: Path, content: str) -> None:
    rules_file = _write_rules(tmp_path, content)

    with pytest.raises(ReplyRulesError, match="为空"):
        load_reply_rules(rules_file)


def test_non_utf8_content_raises(tmp_path: Path) -> None:
    rules_file = tmp_path / "reply-rules.md"
    rules_file.write_bytes(b"\xff\xfe\x00broken")

    with pytest.raises(ReplyRulesError, match="UTF-8"):
        load_reply_rules(rules_file)


def test_load_is_stable_across_calls(tmp_path: Path) -> None:
    rules_file = _write_rules(tmp_path, SAMPLE_RULES)

    first = load_reply_rules(rules_file)
    second = load_reply_rules(rules_file)

    assert first.sha256 == second.sha256
    assert first.text == second.text


def test_crlf_is_normalized_to_lf(tmp_path: Path) -> None:
    """Windows 写入的 CRLF 规则文件必须与 LF 版本得到同一份 text / sha256。"""
    crlf_rules = SAMPLE_RULES.replace("\n", "\r\n")
    rules = load_reply_rules(_write_rules(tmp_path, crlf_rules))

    assert rules.text == SAMPLE_RULES
    assert rules.sha256 == hashlib.sha256(SAMPLE_RULES.encode("utf-8")).hexdigest()


@pytest.mark.skipif(not RULES_PATH.is_file(), reason="产品规则文件不存在")
def test_real_reply_rules_load_stably() -> None:
    first = load_reply_rules(RULES_PATH)
    second = load_reply_rules(RULES_PATH)

    assert first.sha256 == second.sha256, "同内容文件的 sha256 必须稳定"
    assert len(first.sha256) == 64
    assert first.text.strip(), "真实规则文件不得为空"
    assert "不确定性处理" in first.text
    assert "不承诺" in first.text
    assert first.path == RULES_PATH


def test_build_system_prompt_keeps_full_rules_text(tmp_path: Path) -> None:
    rules = load_reply_rules(_write_rules(tmp_path, SAMPLE_RULES))

    prompt = build_system_prompt(rules)

    assert rules.text in prompt, "system prompt 必须完整包含规则原文"
    assert prompt.index(BOUNDARY_DECLARATION.strip()) < prompt.index(rules.text)


@pytest.mark.parametrize(
    "keyword",
    ["只依据商品详情", "不承诺", "隐私", "线下交易", "稍等，我帮您确认一下", "人工接管"],
)
def test_build_system_prompt_declares_boundaries(tmp_path: Path, keyword: str) -> None:
    rules = load_reply_rules(_write_rules(tmp_path, SAMPLE_RULES))

    prompt = build_system_prompt(rules)

    assert keyword in prompt
