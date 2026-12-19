"""企业微信媒体加解密、校验、分片与下载辅助。"""

from __future__ import annotations

import base64
import hashlib
from typing import Any

import httpx
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

MAX_WEBHOOK_IMAGE_BYTES = 2 * 1024 * 1024
MAX_BOT_IMAGE_BYTES = 2 * 1024 * 1024
MAX_UPLOAD_CHUNK_BYTES = 512 * 1024
MAX_UPLOAD_CHUNKS = 100
MAX_SENT_IMAGES = 3
_PKCS7_BLOCK_SIZE = 32


def _decode_aes_key(aes_key: str) -> bytes:
    cleaned = aes_key.strip()
    if not cleaned:
        raise ValueError("缺少 aes_key")
    padding = "=" * (-len(cleaned) % 4)
    try:
        key = base64.b64decode(cleaned + padding, validate=True)
    except Exception as exc:
        raise ValueError("aes_key 不是合法的 Base64 字符串") from exc
    if len(key) != 32:
        raise ValueError("aes_key 解码后必须为 32 字节")
    return key


def _pkcs7_pad(data: bytes, block_size: int = _PKCS7_BLOCK_SIZE) -> bytes:
    pad_len = block_size - (len(data) % block_size)
    return data + bytes([pad_len]) * pad_len


def _pkcs7_unpad(data: bytes, block_size: int = _PKCS7_BLOCK_SIZE) -> bytes:
    if not data or len(data) % block_size != 0:
        raise ValueError("解密数据长度不合法")
    pad_len = data[-1]
    if pad_len < 1 or pad_len > block_size:
        raise ValueError("PKCS#7 填充长度不合法")
    if data[-pad_len:] != bytes([pad_len]) * pad_len:
        raise ValueError("PKCS#7 填充校验失败")
    return data[:-pad_len]


def encrypt_media_bytes(plaintext: bytes, aes_key: str) -> bytes:
    """按企微 AES-256-CBC（IV=key[:16]，PKCS#7 32 字节块）加密媒体字节。"""
    key = _decode_aes_key(aes_key)
    iv = key[:16]
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    encryptor = cipher.encryptor()
    return encryptor.update(_pkcs7_pad(plaintext)) + encryptor.finalize()


def decrypt_media_bytes(encrypted: bytes, aes_key: str) -> bytes:
    """按企微 AES-256-CBC（IV=key[:16]，PKCS#7 32 字节块）解密媒体字节。"""
    key = _decode_aes_key(aes_key)
    if not encrypted or len(encrypted) % 16 != 0:
        raise ValueError("密文长度不合法")
    iv = key[:16]
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    decryptor = cipher.decryptor()
    padded = decryptor.update(encrypted) + decryptor.finalize()
    return _pkcs7_unpad(padded)


def build_webhook_image_payload(data: bytes) -> dict[str, Any]:
    """构造群机器人 webhook 图片消息体（base64 + md5，<=2MB）。"""
    if not data:
        raise ValueError("图片内容为空")
    if len(data) > MAX_WEBHOOK_IMAGE_BYTES:
        raise ValueError(f"图片超过群机器人上限（{MAX_WEBHOOK_IMAGE_BYTES} 字节）")
    return {
        "msgtype": "image",
        "image": {
            "base64": base64.b64encode(data).decode("ascii"),
            "md5": hashlib.md5(data).hexdigest(),
        },
    }


def split_upload_chunks(
    data: bytes, chunk_size: int = MAX_UPLOAD_CHUNK_BYTES
) -> list[bytes]:
    """将待上传素材切分为不超过 512KB 的分片（最多 100 片）。"""
    if not data:
        raise ValueError("媒体内容为空")
    if chunk_size <= 0:
        raise ValueError("分片大小必须大于 0")
    chunks = [data[i : i + chunk_size] for i in range(0, len(data), chunk_size)]
    if len(chunks) > MAX_UPLOAD_CHUNKS:
        raise ValueError(f"分片数量超过上限（{MAX_UPLOAD_CHUNKS} 片）")
    return chunks


async def download_media(
    url: str,
    *,
    http: httpx.AsyncClient,
    max_bytes: int = MAX_BOT_IMAGE_BYTES,
    aes_key: str = "",
) -> tuple[bytes, str]:
    """流式下载媒体字节并校验上限；若提供 aes_key 则解密后返回 (bytes, content_type)。"""
    async with http.stream("GET", url) as response:
        response.raise_for_status()
        raw_length = response.headers.get("content-length", "").strip()
        if raw_length.isdigit() and int(raw_length) > max_bytes:
            raise ValueError(f"媒体大小超过上限（{max_bytes} 字节）")
        chunks: list[bytes] = []
        total = 0
        async for chunk in response.aiter_bytes():
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"媒体大小超过上限（{max_bytes} 字节）")
            chunks.append(chunk)
        content_type = response.headers.get("content-type", "").split(";")[0].strip()
    data = b"".join(chunks)
    if not data:
        raise ValueError("下载到的媒体内容为空")
    if aes_key.strip():
        data = decrypt_media_bytes(data, aes_key)
    return data, content_type
