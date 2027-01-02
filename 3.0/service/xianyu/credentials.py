"""系统钥匙串存储：Cookie / 登录态的唯一落点。

硬性约束（AGENTS.md §5.3）：
- Cookie 与登录态只允许存系统钥匙串，禁止写入 `.env`、日志或数据库明文；
- 本模块是这条规则的落点：任何路径都不得把 secret 值写进日志、异常消息或
  `__repr__`，异常只携带凭据名、Win32 错误码与系统错误文本；
- 非 Windows 平台没有钥匙串实现，`default_secret_store()` 必须显式失败，
  不允许静默降级为明文存储。

Windows 侧经 ctypes 直连 advapi32 的 CredReadW / CredWriteW / CredDeleteW /
CredFree，不引入任何第三方依赖；Blob 以 UTF-16LE 字节写入。
"""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Mapping
from functools import cache
from threading import RLock
from typing import Final, Protocol
from uuid import uuid4

__all__ = [
    "XIANYU_COOKIE_META_SECRET",
    "XIANYU_COOKIE_SECRET",
    "CredentialStoreError",
    "InMemorySecretStore",
    "SecretStore",
    "WindowsCredentialStore",
    "default_secret_store",
]

XIANYU_COOKIE_SECRET: Final = "xianyu:cookie"
"""闲鱼登录 Cookie 在系统钥匙串中的凭据名（适配层与登录脚本共用）。"""

XIANYU_COOKIE_META_SECRET: Final = "xianyu:cookie_meta"
"""闲鱼登录态元数据（保存时间、预计过期时间）的凭据名；不含 Cookie 值。"""

_CRED_TYPE_GENERIC: Final = 1
_CRED_PERSIST_LOCAL_MACHINE: Final = 2
_ERROR_NOT_FOUND: Final = 1168
# Credential Manager 单条 Blob 上限（CRED_MAX_CREDENTIAL_BLOB_SIZE = 5 * 512 字节）
_CRED_MAX_CREDENTIAL_BLOB_SIZE: Final = 5 * 512


class CredentialStoreError(RuntimeError):
    """钥匙串操作失败。

    `winerror` 是可选 Win32 错误码，便于调用方区分“记录不存在/访问被拒”等情形；
    异常消息里只会出现凭据名与系统错误文本，绝不包含 secret 值。
    """

    def __init__(self, message: str, *, winerror: int | None = None) -> None:
        super().__init__(message)
        self.winerror = winerror


class SecretStore(Protocol):
    """secret 存取协议：生产用系统钥匙串，测试用内存实现。"""

    def get(self, name: str) -> str | None: ...

    def set(self, name: str, value: str) -> None: ...

    def delete(self, name: str) -> None: ...


def _validate_name(name: str) -> None:
    """凭据名必须非空且不含 NUL（NUL 会让 ctypes 截断 TargetName）。"""
    if not name.strip() or "\x00" in name:
        raise CredentialStoreError(f"凭据名非法：{name!r}（不能为空或含 NUL 字符）")


def _validate_value(name: str, value: str) -> None:
    """空值写入没有意义，也容易让调用方误以为已经登录；清除请用 delete()。"""
    if value == "":
        raise CredentialStoreError(f"拒绝写入空凭据：{name!r}，清除请调用 delete()")


class InMemorySecretStore:
    """测试与本地开发用内存实现；不落盘、不触达系统钥匙串。

    `__repr__` 只报条目数，避免日志里意外带出 secret。
    `initial` 原样拷贝（测试夹具可注入初始凭据）。
    """

    def __init__(self, initial: Mapping[str, str] | None = None) -> None:
        self._values: dict[str, str] = dict(initial or {})

    def __repr__(self) -> str:
        return f"InMemorySecretStore(entries={len(self._values)})"

    def get(self, name: str) -> str | None:
        return self._values.get(name)

    def set(self, name: str, value: str) -> None:
        _validate_name(name)
        _validate_value(name, value)
        self._values[name] = value

    def delete(self, name: str) -> None:
        # 删除不存在的 key 不报错，与系统钥匙串语义保持一致
        self._values.pop(name, None)


# ---------------------------------------------------------------------------
# Win32 结构体与函数原型
#
# 字段一律用定宽 c_uint32 / c_void_p：DWORD 固定 4 字节，指针走 c_void_p 与
# POINTER(...)，保证 64 位下不会被截断。
# ---------------------------------------------------------------------------


class _FileTime(ctypes.Structure):
    _fields_ = (
        ("dwLowDateTime", ctypes.c_uint32),
        ("dwHighDateTime", ctypes.c_uint32),
    )


class _CredentialW(ctypes.Structure):
    """CREDENTIALW 的最小镜像（只填本模块用到的字段，布局必须完整）。"""

    _fields_ = (
        ("Flags", ctypes.c_uint32),
        ("Type", ctypes.c_uint32),
        ("TargetName", ctypes.c_wchar_p),
        ("Comment", ctypes.c_wchar_p),
        ("LastWritten", _FileTime),
        ("CredentialBlobSize", ctypes.c_uint32),
        ("CredentialBlob", ctypes.c_void_p),
        ("Persist", ctypes.c_uint32),
        ("AttributeCount", ctypes.c_uint32),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", ctypes.c_wchar_p),
        ("UserName", ctypes.c_wchar_p),
    )


@cache
def _advapi32() -> ctypes.WinDLL:
    """懒加载 advapi32 并固定函数原型；import 阶段不触达系统 API。"""
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    cred_read = advapi32.CredReadW
    cred_read.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.POINTER(_CredentialW)),
    ]
    cred_read.restype = ctypes.c_int

    cred_write = advapi32.CredWriteW
    cred_write.argtypes = [ctypes.POINTER(_CredentialW), ctypes.c_uint32]
    cred_write.restype = ctypes.c_int

    cred_delete = advapi32.CredDeleteW
    cred_delete.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
    cred_delete.restype = ctypes.c_int

    cred_free = advapi32.CredFree
    cred_free.argtypes = [ctypes.c_void_p]
    cred_free.restype = None
    return advapi32


def _format_win32_error(code: int) -> str:
    """GetLastError 文本；非 Windows 或格式化失败时返回空串（不影响错误码）。"""
    if sys.platform != "win32":
        return ""
    detail = ctypes.FormatError(code).strip()
    return detail or "未知错误"


def _win32_failure(action: str, name: str, code: int) -> CredentialStoreError:
    """构造 Win32 失败异常；只带凭据名与错误码/系统文本，绝不带 secret 值。"""
    detail = _format_win32_error(code)
    suffix = f"：{detail}" if detail else ""
    return CredentialStoreError(
        f"{action}系统凭据失败（凭据名 {name!r}，Win32 错误码 {code}{suffix}）",
        winerror=code,
    )


_LOCK = RLock()
_MANIFEST = "\x00chunks-v1:"


def _parts(name: str, value: str | None) -> list[str]:
    if not value or not value.startswith(_MANIFEST):
        return []
    generation, _, count = value[len(_MANIFEST) :].partition(":")
    if len(generation) != 32 or not count.isdecimal() or not 1 <= int(count) <= 1024:
        raise CredentialStoreError("凭据分片索引损坏")
    return [f"{name}#{generation}#{i}" for i in range(int(count))]


class WindowsCredentialStore:
    """Windows Credential Manager 实现（ctypes 直连 advapi32，无第三方依赖）。

    实例不持有任何 secret（每次操作现取现用），`__repr__` 只报 service 名。
    """

    def __init__(self, *, service: str = "xianyu-custom-agent") -> None:
        if sys.platform != "win32":
            raise CredentialStoreError("WindowsCredentialStore 仅支持 Windows")
        if not service.strip() or "\x00" in service:
            raise CredentialStoreError("service 名不能为空，也不能包含 NUL 字符")
        self._service = service

    def __repr__(self) -> str:
        return f"WindowsCredentialStore(service={self._service!r})"

    @property
    def service(self) -> str:
        """凭据归属的应用名，用于拼 TargetName 与 UserName。"""
        return self._service

    def _target(self, name: str) -> str:
        _validate_name(name)
        return f"{self._service}:{name}"

    def get(self, name: str) -> str | None:
        with _LOCK:
            value = self._read(name)
            names = _parts(name, value)
            if not names:
                return value
            chunks = []
            for part in names:
                chunk = self._read(part)
                if chunk is None:
                    raise CredentialStoreError("系统凭据分片缺失，请重新登录")
                chunks.append(chunk)
            return "".join(chunks)

    def set(self, name: str, value: str) -> None:
        _validate_name(name)
        _validate_value(name, value)
        with _LOCK:
            old = _parts(name, self._read(name))
            if len(value.encode("utf-16-le")) < 2400 and not value.startswith(_MANIFEST):
                self._write(name, value)
            else:
                # 按字符切片，避免拆开 UTF-16 代理对。最后才切换索引。
                size = 599 if any(ord(c) > 0xFFFF for c in value) else 1199
                chunks = [value[i : i + size] for i in range(0, len(value), size)]
                manifest = f"{_MANIFEST}{uuid4().hex}:{len(chunks)}"
                parts = _parts(name, manifest)
                try:
                    for part, chunk in zip(parts, chunks, strict=True):
                        self._write(part, chunk)
                    self._write(name, manifest)
                except CredentialStoreError:
                    for part in parts:
                        self._delete(part)
                    raise
            for part in old:
                self._delete(part)

    def delete(self, name: str) -> None:
        with _LOCK:
            for part in _parts(name, self._read(name)):
                self._delete(part)
            self._delete(name)

    def _read(self, name: str) -> str | None:
        """读取 secret；凭据不存在返回 None，其它 Win32 失败抛 CredentialStoreError。"""
        target = self._target(name)
        credential_ptr = ctypes.POINTER(_CredentialW)()
        if not _advapi32().CredReadW(target, _CRED_TYPE_GENERIC, 0, ctypes.byref(credential_ptr)):
            code = ctypes.get_last_error()
            if code == _ERROR_NOT_FOUND:
                return None
            raise _win32_failure("读取", name, code)
        try:
            credential = credential_ptr.contents
            size = int(credential.CredentialBlobSize)
            if size <= 0:
                raise CredentialStoreError(f"凭据 {name!r} 内容为空")
            raw = ctypes.string_at(credential.CredentialBlob, size)
        finally:
            _advapi32().CredFree(ctypes.cast(credential_ptr, ctypes.c_void_p))
        try:
            return raw.decode("utf-16-le")
        except UnicodeDecodeError:
            # 用 from None 断开异常链：UnicodeDecodeError 的 args/repr 可能带原始字节
            raise CredentialStoreError(f"凭据 {name!r} 不是 UTF-16LE 文本，无法解码") from None

    def _write(self, name: str, value: str) -> None:
        """写入/覆盖 secret；被系统拒绝或超出单条上限时抛 CredentialStoreError。"""
        target = self._target(name)
        _validate_value(name, value)
        payload = value.encode("utf-16-le")
        if len(payload) > _CRED_MAX_CREDENTIAL_BLOB_SIZE:
            raise CredentialStoreError(
                f"凭据 {name!r} 编码后 {len(payload)} 字节，超过 Windows Credential Manager "
                f"单条上限 {_CRED_MAX_CREDENTIAL_BLOB_SIZE} 字节"
            )
        blob = (ctypes.c_ubyte * len(payload)).from_buffer_copy(payload)
        credential = _CredentialW()
        credential.Flags = 0
        credential.Type = _CRED_TYPE_GENERIC
        credential.TargetName = target
        credential.Comment = None
        credential.CredentialBlobSize = len(payload)
        credential.CredentialBlob = ctypes.addressof(blob)
        credential.Persist = _CRED_PERSIST_LOCAL_MACHINE
        credential.AttributeCount = 0
        credential.Attributes = None
        credential.TargetAlias = None
        credential.UserName = self._service

        if not _advapi32().CredWriteW(ctypes.byref(credential), 0):
            code = ctypes.get_last_error()
            raise _win32_failure("写入", name, code)

    def _delete(self, name: str) -> None:
        """删除 secret；凭据不存在时静默返回，其它 Win32 失败抛 CredentialStoreError。"""
        target = self._target(name)
        if _advapi32().CredDeleteW(target, _CRED_TYPE_GENERIC, 0):
            return
        code = ctypes.get_last_error()
        if code == _ERROR_NOT_FOUND:
            return
        raise _win32_failure("删除", name, code)


def default_secret_store() -> SecretStore:
    """生产默认存储：Windows 走系统钥匙串，其它平台显式失败。"""
    if sys.platform != "win32":
        raise CredentialStoreError(
            "当前平台尚未实现系统钥匙串，请改用 InMemorySecretStore 做开发调试"
        )
    return WindowsCredentialStore()
