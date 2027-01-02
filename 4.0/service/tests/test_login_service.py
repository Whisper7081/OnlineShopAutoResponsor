"""闲鱼登录服务层测试：全程离线，注入假校验器，不访问真实闲鱼。"""

from __future__ import annotations

import sys
import time
from types import SimpleNamespace
from typing import Any

import pytest

from xianyu.cookie_tools import cookie_string_for_pyxianyu, parse_cookie_string
from xianyu.credentials import (
    XIANYU_COOKIE_META_SECRET,
    XIANYU_COOKIE_SECRET,
    CredentialStoreError,
    InMemorySecretStore,
)
from xianyu.login_service import (
    LoginOutcome,
    LoginServiceError,
    default_validator,
    limit_http_timeout,
    login_with_cookie,
    logout_cookie,
    mask_unb,
    read_auth_status,
)

GOOD_COOKIE = "unb=12345678; _m_h5_tk=abcdef012345_1700000000000; cookie2=xyz"


def failing_store() -> InMemorySecretStore:
    class _BrokenStore(InMemorySecretStore):
        def set(self, name: str, value: str) -> None:
            raise CredentialStoreError("凭据写入被拒绝")

    return _BrokenStore()


@pytest.mark.parametrize("raw", ["", "   ", "\n\t"])
async def test_empty_cookie_rejected(raw: str) -> None:
    outcome = await login_with_cookie(raw, store=InMemorySecretStore())

    assert outcome.ok is False
    assert "不能为空" in outcome.message


async def test_malformed_cookie_rejected_without_echo() -> None:
    outcome = await login_with_cookie("no-equals-sign", store=InMemorySecretStore())

    assert outcome.ok is False
    assert "no-equals-sign" not in outcome.message


@pytest.mark.parametrize(
    ("cookie", "missing_key"),
    [
        ("_m_h5_tk=abc_1; cookie2=x", "unb"),
        ("unb=12345678; cookie2=x", "_m_h5_tk"),
    ],
)
async def test_missing_required_keys(cookie: str, missing_key: str) -> None:
    outcome = await login_with_cookie(cookie, store=InMemorySecretStore())

    assert outcome.ok is False
    assert missing_key in outcome.message


async def test_success_stores_normalized_cookie() -> None:
    store = InMemorySecretStore()
    seen: list[str] = []

    def validator(raw: str) -> str:
        seen.append(raw)
        return "87654321"

    outcome = await login_with_cookie(GOOD_COOKIE, store=store, validator=validator)

    assert outcome.ok is True
    assert outcome.unb_masked == "8765***"
    assert seen == [GOOD_COOKIE]
    expected = cookie_string_for_pyxianyu(parse_cookie_string(GOOD_COOKIE))
    assert store.get(XIANYU_COOKIE_SECRET) == expected
    # 同时写入登录态元数据：保存时间 + 预计过期时间
    assert outcome.saved_at is not None
    assert outcome.expires_at is not None
    assert store.get(XIANYU_COOKIE_META_SECRET) is not None


async def test_status_reports_estimated_expiry() -> None:
    store = InMemorySecretStore()
    await login_with_cookie(
        GOOD_COOKIE, store=store, validator=lambda raw: "87654321", cookie_ttl_hours=2
    )

    status = read_auth_status(store)
    assert status.cookie_configured is True
    assert status.saved_at is not None
    assert status.expires_at is not None
    assert status.detail == "已配置"


async def test_status_flags_expired_estimate() -> None:
    store = InMemorySecretStore()
    await login_with_cookie(
        GOOD_COOKIE, store=store, validator=lambda raw: "87654321", cookie_ttl_hours=1
    )
    # 把预计过期时间改到过去，模拟已过期
    store.set(
        XIANYU_COOKIE_META_SECRET,
        '{"saved_at": "2020-01-01T00:00:00+00:00", "expires_at": "2020-01-01T01:00:00+00:00"}',
    )

    status = read_auth_status(store)
    assert status.cookie_configured is True
    assert "预计已过期" in status.detail


def test_logout_removes_cookie_and_meta() -> None:
    store = InMemorySecretStore(
        {XIANYU_COOKIE_SECRET: GOOD_COOKIE, XIANYU_COOKIE_META_SECRET: "{}"}
    )

    logout_cookie(store)

    assert store.get(XIANYU_COOKIE_SECRET) is None
    assert store.get(XIANYU_COOKIE_META_SECRET) is None
    # 不存在时静默成功
    logout_cookie(store)


def test_read_auth_status_tolerates_broken_meta() -> None:
    store = InMemorySecretStore(
        {XIANYU_COOKIE_SECRET: GOOD_COOKIE, XIANYU_COOKIE_META_SECRET: "not-json"}
    )

    status = read_auth_status(store)

    assert status.cookie_configured is True
    assert status.saved_at is None
    assert status.expires_at is None


async def test_invalid_cookie_does_not_touch_store() -> None:
    store = InMemorySecretStore()

    def validator(raw: str) -> str:
        raise LoginServiceError("Cookie 无效或已过期，请重新登录浏览器后再取一次")

    outcome = await login_with_cookie(GOOD_COOKIE, store=store, validator=validator)

    assert outcome.ok is False
    assert "无效或已过期" in outcome.message
    assert store.get(XIANYU_COOKIE_SECRET) is None


async def test_validator_exception_is_scrubbed() -> None:
    store = InMemorySecretStore()

    def validator(raw: str) -> str:
        raise RuntimeError(f"上游拒绝了这个 cookie: {raw}")

    outcome = await login_with_cookie(GOOD_COOKIE, store=store, validator=validator)

    assert outcome.ok is False
    assert GOOD_COOKIE not in outcome.message
    assert "12345678" not in outcome.message
    assert store.get(XIANYU_COOKIE_SECRET) is None


async def test_timeout_returns_readable_message() -> None:
    def slow_validator(raw: str) -> str:
        time.sleep(1.0)
        return "12345678"

    outcome = await login_with_cookie(
        GOOD_COOKIE,
        store=InMemorySecretStore(),
        validator=slow_validator,
        validate_timeout=0.05,
    )

    assert outcome.ok is False
    assert "超时" in outcome.message


async def test_keychain_write_failure_is_reported() -> None:
    outcome = await login_with_cookie(
        GOOD_COOKIE, store=failing_store(), validator=lambda raw: "12345678"
    )

    assert outcome.ok is False
    assert "钥匙串" in outcome.message
    assert GOOD_COOKIE not in outcome.message


def test_read_auth_status_states() -> None:
    store = InMemorySecretStore()

    empty = read_auth_status(store)
    assert empty.cookie_configured is False
    assert empty.unb_masked is None

    store.set(XIANYU_COOKIE_SECRET, GOOD_COOKIE)
    configured = read_auth_status(store)
    assert configured.cookie_configured is True
    assert configured.unb_masked == "1234***"
    assert configured.detail == "已配置"

    store.set(XIANYU_COOKIE_SECRET, "garbage-without-equals")
    broken = read_auth_status(store)
    assert broken.cookie_configured is True
    assert broken.unb_masked is None
    assert "格式无法解析" in broken.detail


@pytest.mark.parametrize(
    ("unb", "expected"),
    [("12345678", "1234***"), ("1234", "***"), ("", "***"), ("  87654321  ", "8765***")],
)
def test_mask_unb(unb: str, expected: str) -> None:
    assert mask_unb(unb) == expected


def test_default_validator_explains_missing_pyxianyu(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "pyxianyu", None)  # type: ignore[arg-type]

    with pytest.raises(LoginServiceError, match="pyxianyu"):
        default_validator(GOOD_COOKIE)


def test_login_outcome_is_frozen() -> None:
    outcome = LoginOutcome(ok=True, unb_masked="1234***", message="ok")

    with pytest.raises(AttributeError):
        outcome.ok = False  # type: ignore[misc]


async def test_validator_receives_raw_not_normalized() -> None:
    received: list[Any] = []

    def validator(raw: str) -> str:
        received.append(raw)
        return "12345678"

    await login_with_cookie(
        "  unb=12345678;_m_h5_tk=abc_1  ",
        store=InMemorySecretStore(),
        validator=validator,
    )

    assert received == ["unb=12345678;_m_h5_tk=abc_1"]


@pytest.mark.parametrize("refreshed_unb", ["12345678", "different-account"])
async def test_online_validation_saves_refreshed_cookies_for_same_account_only(
    monkeypatch: pytest.MonkeyPatch, refreshed_unb: str
) -> None:
    refreshed = {
        "unb": refreshed_unb,
        "_m_h5_tk": "refreshed-test-value",
        "_m_h5_tk_enc": "refreshed-test-encoding",
    }
    apis = SimpleNamespace(
        session=SimpleNamespace(cookies=SimpleNamespace(get_dict=lambda: refreshed)),
        get_token=lambda: {"data": {"accessToken": "test-access"}},
    )
    monkeypatch.setitem(
        sys.modules, "pyxianyu", SimpleNamespace(XianyuApis=lambda *args: apis)
    )
    store = InMemorySecretStore({XIANYU_COOKIE_SECRET: GOOD_COOKIE})
    outcome = await login_with_cookie(GOOD_COOKIE, store=store)
    if refreshed_unb != "12345678":
        assert not outcome.ok
        assert "账号不一致" in outcome.message
        assert store.get(XIANYU_COOKIE_SECRET) == GOOD_COOKIE
    else:
        assert outcome.ok
        saved = parse_cookie_string(store.get(XIANYU_COOKIE_SECRET) or "")
        assert saved == {**parse_cookie_string(GOOD_COOKIE), **refreshed}
    assert all(value not in outcome.message for value in refreshed.values())


def test_login_http_requests_enforce_tls_timeout_and_no_redirects() -> None:
    options: dict[str, Any] = {}

    def request(*args: Any, **kwargs: Any) -> str:
        options.update(kwargs)
        return "response"

    apis = SimpleNamespace(session=SimpleNamespace(request=request))
    limit_http_timeout(apis)
    assert apis.session.request("POST", "https://example.invalid", verify=False) == "response"
    assert options == {"verify": True, "timeout": (5, 12), "allow_redirects": False}
