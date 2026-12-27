"""QQ 开放平台 webhook 的 Ed25519 签名与验签。

官方约定（https://bot.q.qq.com/wiki/develop/api-v2/dev-prepare/interface-framework/sign.html）：
- 种子：Bot Secret 的 UTF-8 字节循环重复，截取到 32 字节作为 Ed25519 seed；
- 回调地址校验（op=13）：用私钥对 `event_ts + plain_token` 签名，返回十六进制签名；
- 事件推送验签：用公钥校验 `X-Signature-Timestamp + 原始 body` 与
  `X-Signature-Ed25519`（十六进制）。

只依赖 `cryptography`（项目依赖），不触网、不打印 Secret。
"""

from __future__ import annotations

import binascii
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

ED25519_SEED_SIZE = 32
SIGNATURE_HEX_LENGTH = 128


def derive_seed(secret: str) -> bytes:
    """按官方算法把 Bot Secret 重复填充为 32 字节 seed。"""
    raw = secret.encode("utf-8")
    if not raw:
        raise ValueError("Bot Secret 不能为空")
    repeated = (raw * (ED25519_SEED_SIZE // len(raw) + 1))[:ED25519_SEED_SIZE]
    return repeated


def _private_key(secret: str) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(derive_seed(secret))


def _public_key(secret: str) -> Ed25519PublicKey:
    return _private_key(secret).public_key()


def sign_validation(secret: str, *, plain_token: str, event_ts: str) -> str:
    """op=13 回调地址校验：返回对 `event_ts + plain_token` 的十六进制 Ed25519 签名。"""
    message = f"{event_ts}{plain_token}".encode()
    signature = _private_key(secret).sign(message)
    return signature.hex()


def sign_event_body(secret: str, *, body: bytes, timestamp: str) -> str:
    """事件推送签名：返回对 `timestamp + 原始 body` 的十六进制 Ed25519 签名（测试/工具用）。"""
    message = timestamp.encode() + body
    signature = _private_key(secret).sign(message)
    return signature.hex()


def verify_event_signature(
    secret: str,
    *,
    body: bytes,
    signature_hex: str,
    timestamp: str,
    max_skew_seconds: float = 300.0,
    now: float | None = None,
) -> bool:
    """校验事件推送的 Ed25519 签名与时间戳新鲜度。

    缺字段、格式错误、时间戳超出允许偏差或验签失败一律返回 False。
    `max_skew_seconds <= 0` 时关闭时间戳检查（仅用于离线测试/诊断）。
    """
    if not secret or not signature_hex or not timestamp:
        return False
    if max_skew_seconds > 0:
        try:
            ts_value = int(timestamp)
        except ValueError:
            return False
        current = time.time() if now is None else now
        if abs(current - ts_value) > max_skew_seconds:
            return False
    if len(signature_hex) != SIGNATURE_HEX_LENGTH:
        return False
    try:
        signature = binascii.unhexlify(signature_hex)
    except (binascii.Error, ValueError):
        return False
    message = timestamp.encode() + body
    try:
        _public_key(secret).verify(signature, message)
    except InvalidSignature:
        return False
    return True
