"""cookie_tools 纯函数单测：不联网、不碰钥匙串、不依赖 pyxianyu 之外的任何东西。"""

from __future__ import annotations

import re

import pytest

from xianyu.cookie_tools import (
    REQUIRED_COOKIE_KEYS,
    CookieParseError,
    cookie_string_for_pyxianyu,
    device_id_for,
    mask_cookie_string,
    parse_cookie_string,
    validate_xianyu_cookies,
)

UUID_PREFIX = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
)
DEVICE_ID_COOKIES = {"unb": "1234567", "_m_h5_tk": "abcdef"}


class TestParseCookieString:
    def test_parses_normal_cookie_string(self) -> None:
        assert parse_cookie_string("unb=123456; _m_h5_tk=abcdef") == {
            "unb": "123456",
            "_m_h5_tk": "abcdef",
        }

    def test_ignores_whitespace_around_segments_and_keys(self) -> None:
        parsed = parse_cookie_string("  unb = 123456 ;   _m_h5_tk = abcdef   ;  ")
        assert parsed == {"unb": "123456", "_m_h5_tk": "abcdef"}

    def test_tolerates_newlines_and_crlf(self) -> None:
        assert parse_cookie_string("unb=123\n_m_h5_tk=abc") == {
            "unb": "123",
            "_m_h5_tk": "abc",
        }
        assert parse_cookie_string("unb=123\r\n_m_h5_tk=abc") == {
            "unb": "123",
            "_m_h5_tk": "abc",
        }

    def test_tolerates_cookie_header_prefix(self) -> None:
        # DevTools 里连 "Cookie:" 一起复制是高频误操作，应容忍。
        assert parse_cookie_string("Cookie: unb=123; _m_h5_tk=abc") == {
            "unb": "123",
            "_m_h5_tk": "abc",
        }

    def test_later_duplicate_key_wins(self) -> None:
        assert parse_cookie_string("unb=first; _m_h5_tk=tk; unb=second") == {
            "unb": "second",
            "_m_h5_tk": "tk",
        }

    def test_value_may_contain_equals_sign(self) -> None:
        assert parse_cookie_string("a=b=c") == {"a": "b=c"}

    @pytest.mark.parametrize("raw", ["", "   ", "\n\n", "  ;  ;  "])
    def test_empty_input_raises(self, raw: str) -> None:
        with pytest.raises(CookieParseError):
            parse_cookie_string(raw)

    def test_segment_without_equals_raises(self) -> None:
        with pytest.raises(CookieParseError) as excinfo:
            parse_cookie_string("unb=123; broken-segment")
        # 报错只提第几段，不回显片段内容（可能含秘密）。
        assert "第 2 段" in str(excinfo.value)
        assert "broken-segment" not in str(excinfo.value)

    def test_segment_without_key_raises(self) -> None:
        with pytest.raises(CookieParseError):
            parse_cookie_string("unb=123; =value-without-key")


class TestValidateXianyuCookies:
    def test_accepts_complete_cookies(self) -> None:
        validate_xianyu_cookies({"unb": "123456", "_m_h5_tk": "abcdef"})

    def test_missing_unb_raises_with_key_name_only(self) -> None:
        with pytest.raises(CookieParseError) as excinfo:
            validate_xianyu_cookies({"_m_h5_tk": "top-secret-token"})
        message = str(excinfo.value)
        assert "unb" in message
        assert "top-secret-token" not in message

    def test_missing_m_h5_tk_raises_with_key_name_only(self) -> None:
        with pytest.raises(CookieParseError) as excinfo:
            validate_xianyu_cookies({"unb": "987654321"})
        message = str(excinfo.value)
        assert "_m_h5_tk" in message
        assert "987654321" not in message

    @pytest.mark.parametrize("blank", ["", "   ", "\t"])
    def test_blank_required_value_counts_as_missing(self, blank: str) -> None:
        with pytest.raises(CookieParseError):
            validate_xianyu_cookies({"unb": blank, "_m_h5_tk": "abcdef"})

    def test_required_keys_contract(self) -> None:
        assert REQUIRED_COOKIE_KEYS == ("unb", "_m_h5_tk")


class TestMaskCookieString:
    RAW = "unb=2200123456789; _m_h5_tk=abc123def456ghi789"

    def test_does_not_leak_full_values(self) -> None:
        masked = mask_cookie_string(self.RAW)
        assert "2200123456789" not in masked
        assert "abc123def456ghi789" not in masked
        assert "2200***" in masked
        assert "abc1***" in masked

    def test_reports_original_length(self) -> None:
        masked = mask_cookie_string(self.RAW)
        assert str(len(self.RAW)) in masked
        assert "共 2 项" in masked

    def test_short_values_are_never_fully_exposed(self) -> None:
        masked = mask_cookie_string("unb=123; _m_h5_tk=x")
        # 值比 keep 短时一个字符也不露，否则等于输出整值。
        assert "unb=***" in masked
        assert "_m_h5_tk=***" in masked
        assert "123" not in masked
        assert "x" not in masked.replace("_m_h5_tk", "")

    def test_keep_is_configurable(self) -> None:
        masked = mask_cookie_string(self.RAW, keep=2)
        assert "unb=22***" in masked
        assert "2200123456789" not in masked

    def test_keep_zero_hides_everything(self) -> None:
        masked = mask_cookie_string(self.RAW, keep=0)
        assert "unb=***" in masked
        assert "2200" not in masked

    def test_unparseable_input_is_not_echoed(self) -> None:
        masked = mask_cookie_string("totally-not-a-cookie")
        assert "totally-not-a-cookie" not in masked
        assert "无法解析" in masked
        assert str(len("totally-not-a-cookie")) in masked

    def test_empty_input_is_not_echoed(self) -> None:
        masked = mask_cookie_string("   ")
        assert "无法解析" in masked or "空" in masked


class TestCookieStringForPyxianyu:
    def test_round_trip(self) -> None:
        raw = "unb=123456; _m_h5_tk=abcdef; cookie2=xyz"
        cookies = parse_cookie_string(raw)
        assert cookie_string_for_pyxianyu(cookies) == raw
        assert parse_cookie_string(cookie_string_for_pyxianyu(cookies)) == cookies

    def test_empty_mapping_gives_empty_string(self) -> None:
        assert cookie_string_for_pyxianyu({}) == ""

    def test_pyxianyu_can_parse_serialized_string(self) -> None:
        # pyxianyu 的 trans_cookies 按 "; " 切分，序列化必须与它兼容。
        from pyxianyu.utils.xianyu_utils import trans_cookies

        cookies = {"unb": "123456", "_m_h5_tk": "abcdef", "cookie2": "xyz"}
        assert trans_cookies(cookie_string_for_pyxianyu(cookies)) == cookies


class TestDeviceIdFor:
    def test_unb_suffix_is_stable(self) -> None:
        first = device_id_for(DEVICE_ID_COOKIES)
        second = device_id_for(DEVICE_ID_COOKIES)
        # pyxianyu 的 generate_device_id 用 uuid4，随机前缀会变；-<unb> 后缀必须稳定。
        assert first.endswith("-1234567")
        assert second.endswith("-1234567")

    def test_random_prefix_has_uuid_shape(self) -> None:
        device_id = device_id_for(DEVICE_ID_COOKIES)
        prefix = device_id[: -len("-1234567")]
        assert UUID_PREFIX.fullmatch(prefix) is not None

    @pytest.mark.parametrize("cookies", [{}, {"unb": ""}, {"unb": "   "}, {"_m_h5_tk": "tk"}])
    def test_missing_unb_raises(self, cookies: dict[str, str]) -> None:
        with pytest.raises(CookieParseError):
            device_id_for(cookies)
