"""企业微信 URL 回调模式签名校验与 AES-256-CBC 加解密。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

_PKCS7_BLOCK_SIZE = 32


def compute_signature(token: str, timestamp: str, nonce: str, encrypt: str) -> str:
    """按企业微信规范计算 SHA-1 回调签名。"""
    parts = sorted((token, timestamp, nonce, encrypt))
    return hashlib.sha1("".join(parts).encode("utf-8")).hexdigest()


def verify_signature(
    token: str, timestamp: str, nonce: str, encrypt: str, msg_signature: str
) -> bool:
    """恒定时间比较回调签名。"""
    if not token or not msg_signature:
        return False
    expected = compute_signature(token, timestamp, nonce, encrypt)
    return hmac.compare_digest(expected, msg_signature.strip())


def decode_encoding_aes_key(encoding_aes_key: str) -> bytes:
    """校验并解码 43 位 EncodingAESKey（自动补 `=`）为 32 字节密钥。"""
    cleaned = encoding_aes_key.strip()
    if not cleaned:
        raise ValueError("缺少 WECOM_CALLBACK_ENCODING_AES_KEY")
    padding = "=" * (-len(cleaned) % 4)
    try:
        key = base64.b64decode(cleaned + padding, validate=True)
    except Exception as exc:
        raise ValueError("WECOM_CALLBACK_ENCODING_AES_KEY 不是合法 Base64") from exc
    if len(key) != 32:
        raise ValueError("WECOM_CALLBACK_ENCODING_AES_KEY 解码后必须为 32 字节")
    return key


def _pkcs7_pad(data: bytes, block_size: int = _PKCS7_BLOCK_SIZE) -> bytes:
    pad_len = block_size - (len(data) % block_size)
    return data + bytes([pad_len]) * pad_len


def _pkcs7_unpad(data: bytes, block_size: int = _PKCS7_BLOCK_SIZE) -> bytes:
    if not data or len(data) % block_size != 0:
        raise ValueError("回调解密数据长度不合法")
    pad_len = data[-1]
    if pad_len < 1 or pad_len > block_size:
        raise ValueError("回调 PKCS#7 填充长度不合法")
    if data[-pad_len:] != bytes([pad_len]) * pad_len:
        raise ValueError("回调 PKCS#7 填充校验失败")
    return data[:-pad_len]


class WecomCallbackCrypto:
    """企业微信智能机器人 URL 回调加解密器。"""

    def __init__(self, *, token: str, encoding_aes_key: str, receive_id: str = "") -> None:
        if not token.strip():
            raise ValueError("缺少 WECOM_CALLBACK_TOKEN")
        self._token = token.strip()
        self._key = decode_encoding_aes_key(encoding_aes_key)
        self._iv = self._key[:16]
        self._receive_id = receive_id

    @property
    def token(self) -> str:
        return self._token

    def verify(self, timestamp: str, nonce: str, encrypt: str, msg_signature: str) -> bool:
        return verify_signature(self._token, timestamp, nonce, encrypt, msg_signature)

    def decrypt(self, encrypt_b64: str) -> str:
        try:
            ciphertext = base64.b64decode(encrypt_b64.strip(), validate=True)
        except Exception as exc:
            raise ValueError("回调密文不是合法 Base64") from exc
        if not ciphertext or len(ciphertext) % 16 != 0:
            raise ValueError("回调密文长度不合法")
        cipher = Cipher(algorithms.AES(self._key), modes.CBC(self._iv))
        decryptor = cipher.decryptor()
        raw = _pkcs7_unpad(decryptor.update(ciphertext) + decryptor.finalize())
        if len(raw) < 20:
            raise ValueError("回调明文包过短")
        msg_len = struct.unpack("!I", raw[16:20])[0]
        msg_end = 20 + msg_len
        if msg_end > len(raw):
            raise ValueError("回调明文长度字段越界")
        plaintext = raw[20:msg_end].decode("utf-8")
        received_id = raw[msg_end:].decode("utf-8")
        if self._receive_id and received_id != self._receive_id:
            raise ValueError("回调 receive_id 不匹配")
        return plaintext

    def encrypt(
        self,
        plaintext: str,
        *,
        timestamp: str,
        nonce: str,
        random_bytes: bytes | None = None,
    ) -> dict[str, str]:
        rnd = random_bytes if random_bytes is not None else os.urandom(16)
        if len(rnd) != 16:
            raise ValueError("random_bytes 必须为 16 字节")
        body = plaintext.encode("utf-8")
        receive_id = self._receive_id.encode("utf-8")
        packet = rnd + struct.pack("!I", len(body)) + body + receive_id
        cipher = Cipher(algorithms.AES(self._key), modes.CBC(self._iv))
        encryptor = cipher.encryptor()
        ciphertext = encryptor.update(_pkcs7_pad(packet)) + encryptor.finalize()
        encrypt_b64 = base64.b64encode(ciphertext).decode("ascii")
        signature = compute_signature(self._token, timestamp, nonce, encrypt_b64)
        return {
            "encrypt": encrypt_b64,
            "msgsignature": signature,
            "timestamp": timestamp,
            "nonce": nonce,
        }
