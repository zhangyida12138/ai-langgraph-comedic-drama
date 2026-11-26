"""内存仓储：单测与「本地无数据库」演示用。

语义上与 Postgres 实现保持一致的两个关键点：
1. 读出的对象是**深拷贝**，改完必须 `update()` 才生效（否则会掩盖漏更新的 bug）；
2. `consume()` / `hit()` 在锁内完成"读-判断-写"，模拟数据库的原子性。
"""

from __future__ import annotations

import asyncio
import copy
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from gateway.application.services import Repositories
from gateway.domain.audit import AuditEntry
from gateway.domain.reset import PasswordResetToken
from gateway.domain.session import AuthSession
from gateway.domain.user import User
from gateway.domain.values import Email


@dataclass(slots=True)
class _Counter:
    count: int
    window_start: datetime
    locked_until: datetime | None = None


@dataclass(slots=True)
class _Store:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    users: dict[str, User] = field(default_factory=dict)
    email_index: dict[str, str] = field(default_factory=dict)
    sessions: dict[str, AuthSession] = field(default_factory=dict)
    session_hash_index: dict[str, str] = field(default_factory=dict)
    resets: dict[str, PasswordResetToken] = field(default_factory=dict)
    reset_hash_index: dict[str, str] = field(default_factory=dict)
    throttle: dict[str, _Counter] = field(default_factory=dict)
    audit: list[AuditEntry] = field(default_factory=list)


class MemoryUserRepository:
    def __init__(self, store: _Store) -> None:
        self._store = store

    async def add(self, user: User) -> None:
        async with self._store.lock:
            if user.email.value in self._store.email_index:
                raise ValueError("邮箱已存在")
            self._store.users[user.id] = copy.deepcopy(user)
            self._store.email_index[user.email.value] = user.id

    async def by_email(self, email: Email) -> User | None:
        user_id = self._store.email_index.get(email.value)
        return None if user_id is None else copy.deepcopy(self._store.users[user_id])

    async def by_id(self, user_id: str) -> User | None:
        user = self._store.users.get(user_id)
        return None if user is None else copy.deepcopy(user)

    async def update(self, user: User) -> None:
        async with self._store.lock:
            if user.id not in self._store.users:
                raise ValueError("用户不存在")
            self._store.users[user.id] = copy.deepcopy(user)
            self._store.email_index[user.email.value] = user.id


class MemorySessionRepository:
    def __init__(self, store: _Store) -> None:
        self._store = store

    async def add(self, session: AuthSession) -> None:
        async with self._store.lock:
            self._store.sessions[session.id] = copy.deepcopy(session)
            self._store.session_hash_index[session.refresh_hash] = session.id

    async def by_id(self, session_id: str) -> AuthSession | None:
        session = self._store.sessions.get(session_id)
        return None if session is None else copy.deepcopy(session)

    async def by_refresh_hash(self, refresh_hash: str) -> AuthSession | None:
        session_id = self._store.session_hash_index.get(refresh_hash)
        return None if session_id is None else await self.by_id(session_id)

    async def revoke(self, session_id: str, now: datetime) -> bool:
        async with self._store.lock:
            session = self._store.sessions.get(session_id)
            if session is None or session.revoked_at is not None:
                return False
            session.revoked_at = now
            return True

    async def revoke_all_for_user(self, user_id: str, now: datetime) -> int:
        async with self._store.lock:
            count = 0
            for session in self._store.sessions.values():
                if session.user_id == user_id and session.revoked_at is None:
                    session.revoked_at = now
                    count += 1
            return count


class MemoryPasswordResetRepository:
    def __init__(self, store: _Store) -> None:
        self._store = store

    async def add(self, token: PasswordResetToken) -> None:
        async with self._store.lock:
            self._store.resets[token.id] = copy.deepcopy(token)
            self._store.reset_hash_index[token.token_hash] = token.id

    async def by_hash(self, token_hash: str) -> PasswordResetToken | None:
        token_id = self._store.reset_hash_index.get(token_hash)
        if token_id is None:
            return None
        token = self._store.resets.get(token_id)
        return None if token is None else copy.deepcopy(token)

    async def consume(self, token_id: str, now: datetime) -> bool:
        async with self._store.lock:
            token = self._store.resets.get(token_id)
            if token is None or token.used_at is not None or token.expires_at <= now:
                return False
            token.used_at = now
            return True

    async def invalidate_for_user(self, user_id: str, now: datetime) -> int:
        async with self._store.lock:
            count = 0
            for token in self._store.resets.values():
                if token.user_id == user_id and token.used_at is None and token.expires_at > now:
                    token.expires_at = now
                    count += 1
            return count


class MemoryThrottleRepository:
    def __init__(self, store: _Store) -> None:
        self._store = store

    async def hit(self, key: str, now: datetime, window: timedelta) -> int:
        async with self._store.lock:
            counter = self._store.throttle.get(key)
            if counter is None or now - counter.window_start >= window:
                counter = _Counter(count=1, window_start=now)
                self._store.throttle[key] = counter
            else:
                counter.count += 1
            return counter.count

    async def locked_until(self, key: str) -> datetime | None:
        counter = self._store.throttle.get(key)
        return None if counter is None else counter.locked_until

    async def lock(self, key: str, until: datetime) -> None:
        async with self._store.lock:
            counter = self._store.throttle.get(key)
            if counter is None:
                counter = _Counter(count=0, window_start=until)
                self._store.throttle[key] = counter
            counter.locked_until = until

    async def clear(self, key: str) -> None:
        async with self._store.lock:
            counter = self._store.throttle.get(key)
            if counter is not None:
                counter.count = 0
                counter.locked_until = None


class MemoryAuditRepository:
    def __init__(self, store: _Store) -> None:
        self._store = store

    async def add(self, entry: AuditEntry) -> None:
        async with self._store.lock:
            self._store.audit.append(entry)


def build_memory_repositories(store: _Store | None = None) -> Repositories:
    store = store or _Store()
    return Repositories(
        users=MemoryUserRepository(store),
        sessions=MemorySessionRepository(store),
        resets=MemoryPasswordResetRepository(store),
        throttle=MemoryThrottleRepository(store),
        audit=MemoryAuditRepository(store),
    )


class StaticRepositoryProvider:
    """固定返回同一组仓储：内存实现没有事务，用不着每请求新建。"""

    def __init__(self, repositories: Repositories) -> None:
        self._repositories = repositories

    @asynccontextmanager
    async def __call__(self) -> AsyncIterator[Repositories]:
        yield self._repositories


def new_memory_id() -> str:
    return str(uuid.uuid4())
