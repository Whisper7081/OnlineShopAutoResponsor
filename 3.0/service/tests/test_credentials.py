"""系统钥匙串存储测试。

真机往返用例只在 Windows 跑，且必须在 finally 里清理；沙箱下系统拒绝访问时
用 pytest.skip 跳过并写明原因，不静默伪造通过。
"""

from __future__ import annotations

import sys
from uuid import uuid4

import pytest

from xianyu.credentials import (
    XIANYU_COOKIE_SECRET,
    CredentialStoreError,
    InMemorySecretStore,
    SecretStore,
    WindowsCredentialStore,
    default_secret_store,
)

_MOCK_SECRET = "mock-secret-do-not-leak-4f9a2c"
# ERROR_ACCESS_DENIED / ERROR_NO_SUCH_LOGON_SESSION：沙箱或受限会话下可能出现
_ACCESS_DENIED_CODES = frozenset({5, 1312})

windows_only = pytest.mark.skipif(
    sys.platform != "win32", reason="Windows Credential Manager API 仅 Windows 可用"
)
not_windows = pytest.mark.skipif(sys.platform == "win32", reason="非 Windows 才走平台不可用分支")


def _unique_name() -> str:
    return f"xianyu-custom-agent-test-{uuid4().hex[:8]}"


def _denied(exc: CredentialStoreError) -> bool:
    return exc.winerror in _ACCESS_DENIED_CODES


def _cleanup(store: WindowsCredentialStore, name: str) -> None:
    """finally 清理：失败不掩盖主断言/跳过原因，遗留记录由后续用例再次暴露。"""
    try:
        store.delete(name)
    except CredentialStoreError:
        pass


def test_cookie_secret_name_is_stable() -> None:
    # 适配层与登录脚本共用这个名字，改动即为跨模块破坏性变更
    assert XIANYU_COOKIE_SECRET == "xianyu:cookie"


def test_in_memory_crud() -> None:
    store: SecretStore = InMemorySecretStore()
    assert store.get(XIANYU_COOKIE_SECRET) is None

    store.set(XIANYU_COOKIE_SECRET, "cookie-v1")
    assert store.get(XIANYU_COOKIE_SECRET) == "cookie-v1"

    store.set(XIANYU_COOKIE_SECRET, "cookie-v2")
    assert store.get(XIANYU_COOKIE_SECRET) == "cookie-v2"

    store.delete(XIANYU_COOKIE_SECRET)
    assert store.get(XIANYU_COOKIE_SECRET) is None
    # 删除不存在的记录不报错（幂等）
    store.delete(XIANYU_COOKIE_SECRET)


def test_in_memory_initial_mapping_is_copied() -> None:
    initial = {XIANYU_COOKIE_SECRET: "cookie-initial"}
    store = InMemorySecretStore(initial)
    initial[XIANYU_COOKIE_SECRET] = "changed-outside"
    assert store.get(XIANYU_COOKIE_SECRET) == "cookie-initial"


def test_in_memory_rejects_invalid_entry_without_leaking() -> None:
    store = InMemorySecretStore()
    with pytest.raises(CredentialStoreError) as empty_name:
        store.set("", _MOCK_SECRET)
    with pytest.raises(CredentialStoreError) as empty_value:
        store.set("xianyu-cookie", "")

    for excinfo in (empty_name, empty_value):
        assert _MOCK_SECRET not in str(excinfo.value)
        assert _MOCK_SECRET not in repr(excinfo.value)


def test_in_memory_repr_never_contains_secret() -> None:
    store = InMemorySecretStore({XIANYU_COOKIE_SECRET: _MOCK_SECRET})
    assert _MOCK_SECRET not in repr(store)


@windows_only
def test_windows_store_repr_never_contains_secret() -> None:
    store = WindowsCredentialStore()
    assert _MOCK_SECRET not in repr(store)
    assert "xianyu-custom-agent" in repr(store)


@windows_only
def test_windows_store_error_paths_do_not_leak_secret() -> None:
    store = WindowsCredentialStore()
    # 空串凭据名与单块超长内容都在触达系统 API 前失败，异常里不得出现 secret
    with pytest.raises(CredentialStoreError) as empty_name:
        store.set("", _MOCK_SECRET)
    with pytest.raises(CredentialStoreError) as oversize:
        store._write("xianyu-cookie", _MOCK_SECRET + "x" * 4096)

    for excinfo in (empty_name, oversize):
        assert _MOCK_SECRET not in str(excinfo.value)
        assert _MOCK_SECRET not in repr(excinfo.value)


@windows_only
def test_windows_credential_store_roundtrip() -> None:
    store = WindowsCredentialStore()
    name = _unique_name()
    secret = f"cookie-{uuid4().hex}"
    try:
        try:
            store.set(name, secret)
        except CredentialStoreError as exc:
            if not _denied(exc):
                raise
            pytest.skip(f"系统拒绝写入 Credential Manager（winerror={exc.winerror}）：{exc}")

        assert store.get(name) == secret
        store.set(name, secret * 120)
        assert store.get(name) == secret * 120
        store.set(name, secret)
        assert store.get(name) == secret

        store.delete(name)
        assert store.get(name) is None
    finally:
        _cleanup(store, name)


@windows_only
def test_windows_get_missing_returns_none() -> None:
    store = WindowsCredentialStore()
    name = _unique_name()
    try:
        assert store.get(name) is None
    except CredentialStoreError as exc:
        if not _denied(exc):
            raise
        pytest.skip(f"系统拒绝读取 Credential Manager（winerror={exc.winerror}）：{exc}")


@windows_only
def test_windows_delete_missing_is_quiet() -> None:
    store = WindowsCredentialStore()
    name = _unique_name()
    try:
        store.delete(name)
        store.delete(name)
    except CredentialStoreError as exc:
        if not _denied(exc):
            raise
        pytest.skip(f"系统拒绝删除 Credential Manager（winerror={exc.winerror}）：{exc}")


@windows_only
def test_default_secret_store_on_windows() -> None:
    assert isinstance(default_secret_store(), WindowsCredentialStore)


@not_windows
def test_default_secret_store_off_windows_raises() -> None:
    with pytest.raises(CredentialStoreError, match="当前平台尚未实现系统钥匙串"):
        default_secret_store()


def test_chunked_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    store = object.__new__(WindowsCredentialStore)
    blobs: dict[str, str] = {}
    monkeypatch.setattr(store, "_read", blobs.get)
    monkeypatch.setattr(store, "_write", blobs.__setitem__)
    monkeypatch.setattr(store, "_delete", lambda key: blobs.pop(key, None))
    name = XIANYU_COOKIE_SECRET
    for value in ["old", "x" * 7000, "鱼🐟" * 1100, "short", "y" * 5000]:
        store.set(name, value)
        assert store.get(name) == value
        assert all(len(v.encode("utf-16-le")) < 2400 for v in blobs.values())
        if value == "short":
            assert list(blobs) == [name]
    blobs.pop(next(k for k in blobs if k != name))
    with pytest.raises(CredentialStoreError):
        store.get(name)
    store.delete(name)
    assert not blobs


@pytest.mark.parametrize("fail_at", [2, 4])
def test_chunk_write_failure_keeps_previous_credential(
    monkeypatch: pytest.MonkeyPatch, fail_at: int
) -> None:
    store = object.__new__(WindowsCredentialStore)
    name = XIANYU_COOKIE_SECRET
    blobs = {name: "previous-test-value"}
    writes = 0

    def write(key: str, value: str) -> None:
        nonlocal writes
        writes += 1
        if writes == fail_at:
            raise CredentialStoreError("test write failure")
        blobs[key] = value

    monkeypatch.setattr(store, "_read", blobs.get)
    monkeypatch.setattr(store, "_write", write)
    monkeypatch.setattr(store, "_delete", lambda key: blobs.pop(key, None))
    with pytest.raises(CredentialStoreError, match="test write failure"):
        store.set(name, "x" * 3000)
    assert store.get(name) == "previous-test-value"
    assert blobs == {name: "previous-test-value"}
