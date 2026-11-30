"""会话状态存储.

运行期用 Redis (`RedisSessionStore`), 测试与本地调试用内存实现.
存储层只负责存取, 不负责状态合法性校验 (由 `SessionMachine` 负责).
"""

from __future__ import annotations

import copy
import json
from typing import Protocol

from redis import asyncio as aioredis

from session.models import BuyerSession

SESSION_KEY_PREFIX = "session:"
DEFAULT_TTL_SECONDS = 7 * 86400


class SessionStore(Protocol):
    """会话存储协议; 实现方必须保证 save 后 get 能读到等价快照."""

    async def get(self, buyer_id: str) -> BuyerSession | None: ...

    async def save(self, session: BuyerSession) -> None: ...


class InMemorySessionStore:
    """进程内存储: 读写均做深拷贝, 避免调用方原地改对象导致假持久化."""

    def __init__(self) -> None:
        self._sessions: dict[str, BuyerSession] = {}

    async def get(self, buyer_id: str) -> BuyerSession | None:
        session = self._sessions.get(buyer_id)
        return copy.deepcopy(session) if session is not None else None

    async def save(self, session: BuyerSession) -> None:
        self._sessions[session.buyer_id] = copy.deepcopy(session)


def _make_client(url: str) -> aioredis.Redis:
    """独立工厂函数, 便于测试注入 fakeredis 异步实例."""
    return aioredis.from_url(url, decode_responses=True)


class RedisSessionStore:
    """Redis 存储: key 为 `session:{buyer_id}`, 值为 JSON, 带 TTL."""

    def __init__(self, url: str, *, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds 必须大于 0")
        self._client = _make_client(url)
        self._ttl_seconds = ttl_seconds

    @staticmethod
    def _key(buyer_id: str) -> str:
        return f"{SESSION_KEY_PREFIX}{buyer_id}"

    async def get(self, buyer_id: str) -> BuyerSession | None:
        raw = await self._client.get(self._key(buyer_id))
        if raw is None:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return BuyerSession.from_json_dict(json.loads(raw))

    async def save(self, session: BuyerSession) -> None:
        payload = json.dumps(session.to_json_dict(), ensure_ascii=False)
        await self._client.set(self._key(session.buyer_id), payload, ex=self._ttl_seconds)

    async def aclose(self) -> None:
        """释放连接池; 服务停机时调用."""
        await self._client.aclose()
