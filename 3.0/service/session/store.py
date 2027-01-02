"""会话状态存储.

运行期用 Redis (`RedisSessionStore`), 测试与本地调试用内存实现.
存储层只负责存取, 不负责状态合法性校验 (由 `SessionMachine` 负责).
"""

from __future__ import annotations

import asyncio
import copy
import json
import sqlite3
import threading
from pathlib import Path
from typing import Protocol

from redis import asyncio as aioredis

from session.models import BuyerSession, SessionState

SESSION_KEY_PREFIX = "session:"
DEFAULT_TTL_SECONDS = 7 * 86400


class SessionStore(Protocol):
    """会话存储协议; 实现方必须保证 save 后 get 能读到等价快照."""

    async def get(self, buyer_id: str) -> BuyerSession | None: ...

    async def save(self, session: BuyerSession) -> None: ...

    async def list_sessions(self) -> list[BuyerSession]:
        """列出全部会话快照（桌面端列表页用；不得创建会话、不得改状态）."""
        ...


class InMemorySessionStore:
    """进程内存储: 读写均做深拷贝, 避免调用方原地改对象导致假持久化."""

    def __init__(self) -> None:
        self._sessions: dict[str, BuyerSession] = {}

    async def get(self, buyer_id: str) -> BuyerSession | None:
        session = self._sessions.get(buyer_id)
        return copy.deepcopy(session) if session is not None else None

    async def save(self, session: BuyerSession) -> None:
        self._sessions[session.buyer_id] = copy.deepcopy(session)

    async def list_sessions(self) -> list[BuyerSession]:
        return [copy.deepcopy(session) for session in self._sessions.values()]


class SQLiteSessionStore:
    """本地持久化会话；每次操作独立连接，事务在工作线程中完成。"""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()

    def _query(self, buyer_id: str | None = None, payload: str | None = None) -> list[str]:
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(self._path) as db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS sessions "
                    "(buyer_id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
                )
                if payload is not None:
                    db.execute(
                        "INSERT INTO sessions VALUES (?, ?) ON CONFLICT(buyer_id) "
                        "DO UPDATE SET payload=excluded.payload",
                        (buyer_id, payload),
                    )
                    return []
                if buyer_id is not None:
                    rows = db.execute("SELECT payload FROM sessions WHERE buyer_id=?", (buyer_id,))
                else:
                    rows = db.execute("SELECT payload FROM sessions")
                return [str(row[0]) for row in rows]

    async def get(self, buyer_id: str) -> BuyerSession | None:
        rows = await asyncio.to_thread(self._query, buyer_id)
        return BuyerSession.from_json_dict(json.loads(rows[0])) if rows else None

    async def save(self, session: BuyerSession) -> None:
        payload = json.dumps(session.to_json_dict(), ensure_ascii=False)
        await asyncio.to_thread(self._query, session.buyer_id, payload)

    async def list_sessions(self) -> list[BuyerSession]:
        rows = await asyncio.to_thread(self._query)
        return [BuyerSession.from_json_dict(json.loads(row)) for row in rows]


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
        # 人工暂停/关闭是控制状态，不得因 TTL 到期而静默恢复 AUTO。
        ttl = self._ttl_seconds if session.state is SessionState.AUTO else None
        await self._client.set(self._key(session.buyer_id), payload, ex=ttl)

    async def list_sessions(self) -> list[BuyerSession]:
        """扫描 `session:*` 前缀取全部会话；单条脏数据跳过，避免整页列表失败."""
        sessions: list[BuyerSession] = []
        async for key in self._client.scan_iter(match=f"{SESSION_KEY_PREFIX}*", count=100):
            raw = await self._client.get(key)
            if raw is None:
                continue
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")
            try:
                sessions.append(BuyerSession.from_json_dict(json.loads(raw)))
            except (KeyError, TypeError, ValueError):
                # TTL 过期与并发写可能产生半截数据；列表只读，跳过该条即可
                continue
        return sessions

    async def aclose(self) -> None:
        """释放连接池; 服务停机时调用."""
        await self._client.aclose()
