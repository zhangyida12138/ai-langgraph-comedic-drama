"""PostgreSQL 仓储实现（SQLAlchemy 2.0 + asyncpg）。

事务边界由 `SqlSessionFactory` 统一管理：一个 HTTP 请求一个 session，
正常返回时 commit，抛异常时 rollback；**唯一的例外是 `DomainError`**——
业务性拒绝（口令错、限流、令牌失效）在 raise 之前已经写了计数 / 审计，
这些写入必须提交，否则爆破防护会随 401 一起被回滚。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from sqlalchemy import case, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from gateway.application.services import Repositories
from gateway.domain.audit import AuditEntry
from gateway.domain.errors import DomainError
from gateway.domain.reset import PasswordResetToken
from gateway.domain.session import AuthSession
from gateway.domain.user import User, UserStatus
from gateway.domain.values import Email
from gateway.infrastructure.persistence.tables import (
    AuditLogRow,
    AuthSessionRow,
    PasswordResetRow,
    ThrottleRow,
    UserRow,
)


def normalize_async_url(url: str) -> str:
    """把 `postgresql://`（psycopg 风格）转成 SQLAlchemy 的 asyncpg 方言。"""
    for prefix in ("postgresql+asyncpg://", "postgresql+psycopg://", "postgres://"):
        if url.startswith(prefix):
            if prefix == "postgres://":
                return "postgresql+asyncpg://" + url[len(prefix) :]
            if prefix == "postgresql+psycopg://":
                return "postgresql+asyncpg://" + url[len(prefix) :]
            return url
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url[len("postgresql://") :]
    raise ValueError("DATABASE_URL 必须是 postgresql:// 或 postgresql+asyncpg://")


def _to_user(row: UserRow) -> User:
    return User(
        id=row.id,
        email=Email(row.email),
        password_hash=row.password_hash,
        created_at=row.created_at,
        status=UserStatus(row.status),
        tenant_id=row.tenant_id,
        email_verified_at=row.email_verified_at,
        password_updated_at=row.password_updated_at,
        last_login_at=row.last_login_at,
    )


class SqlUserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, user: User) -> None:
        self._session.add(
            UserRow(
                id=user.id,
                email=user.email.value,
                password_hash=user.password_hash,
                status=str(user.status),
                tenant_id=user.tenant_id,
                email_verified_at=user.email_verified_at,
                password_updated_at=user.password_updated_at,
                last_login_at=user.last_login_at,
                created_at=user.created_at,
            )
        )
        await self._session.flush()

    async def by_email(self, email: Email) -> User | None:
        row = await self._session.scalar(select(UserRow).where(UserRow.email == email.value))
        return _to_user(row) if row is not None else None

    async def by_id(self, user_id: str) -> User | None:
        row = await self._session.get(UserRow, user_id)
        return _to_user(row) if row is not None else None

    async def update(self, user: User) -> None:
        row = await self._session.get(UserRow, user.id)
        if row is None:
            raise LookupError(f"用户不存在：{user.id}")
        row.password_hash = user.password_hash
        row.status = str(user.status)
        row.email_verified_at = user.email_verified_at
        row.password_updated_at = user.password_updated_at
        row.last_login_at = user.last_login_at
        await self._session.flush()


class SqlSessionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, session: AuthSession) -> None:
        self._session.add(
            AuthSessionRow(
                id=session.id,
                user_id=session.user_id,
                refresh_hash=session.refresh_hash,
                issued_at=session.issued_at,
                expires_at=session.expires_at,
                revoked_at=session.revoked_at,
                ip=session.ip,
                user_agent=session.user_agent,
            )
        )
        await self._session.flush()

    async def by_id(self, session_id: str) -> AuthSession | None:
        row = await self._session.get(AuthSessionRow, session_id)
        return _to_session(row) if row is not None else None

    async def by_refresh_hash(self, refresh_hash: str) -> AuthSession | None:
        row = await self._session.scalar(
            select(AuthSessionRow).where(AuthSessionRow.refresh_hash == refresh_hash)
        )
        return _to_session(row) if row is not None else None

    async def revoke(self, session_id: str, now: datetime) -> bool:
        """返回 False 表示这条会话本来就不存在或已撤销（并发轮换 / 令牌重放）。"""
        result = await self._session.execute(
            update(AuthSessionRow)
            .where(AuthSessionRow.id == session_id, AuthSessionRow.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        return int(result.rowcount or 0) == 1

    async def revoke_all_for_user(self, user_id: str, now: datetime) -> int:
        result = await self._session.execute(
            update(AuthSessionRow)
            .where(AuthSessionRow.user_id == user_id, AuthSessionRow.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        return int(result.rowcount or 0)


def _to_session(row: AuthSessionRow) -> AuthSession:
    return AuthSession(
        id=row.id,
        user_id=row.user_id,
        refresh_hash=row.refresh_hash,
        issued_at=row.issued_at,
        expires_at=row.expires_at,
        ip=row.ip,
        user_agent=row.user_agent,
        revoked_at=row.revoked_at,
    )


class SqlPasswordResetRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, token: PasswordResetToken) -> None:
        self._session.add(
            PasswordResetRow(
                id=token.id,
                user_id=token.user_id,
                token_hash=token.token_hash,
                created_at=token.created_at,
                expires_at=token.expires_at,
                used_at=token.used_at,
                requested_ip=token.requested_ip,
            )
        )
        await self._session.flush()

    async def by_hash(self, token_hash: str) -> PasswordResetToken | None:
        row = await self._session.scalar(
            select(PasswordResetRow).where(PasswordResetRow.token_hash == token_hash)
        )
        if row is None:
            return None
        return PasswordResetToken(
            id=row.id,
            user_id=row.user_id,
            token_hash=row.token_hash,
            created_at=row.created_at,
            expires_at=row.expires_at,
            requested_ip=row.requested_ip,
            used_at=row.used_at,
        )

    async def consume(self, token_id: str, now: datetime) -> bool:
        """单条 UPDATE 完成"检查未用 + 标记已用"，并发下只有一个请求能拿到 True。"""
        result = await self._session.execute(
            update(PasswordResetRow)
            .where(
                PasswordResetRow.id == token_id,
                PasswordResetRow.used_at.is_(None),
                PasswordResetRow.expires_at > now,
            )
            .values(used_at=now)
        )
        return int(result.rowcount or 0) == 1

    async def invalidate_for_user(self, user_id: str, now: datetime) -> int:
        result = await self._session.execute(
            update(PasswordResetRow)
            .where(
                PasswordResetRow.user_id == user_id,
                PasswordResetRow.used_at.is_(None),
                PasswordResetRow.expires_at > now,
            )
            .values(expires_at=now)
        )
        return int(result.rowcount or 0)


class SqlThrottleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def hit(self, key: str, now: datetime, window: timedelta) -> int:
        # 单条 UPSERT：并发失败登录不会丢计数，也不会因为同时插入而撞主键
        window_floor = now - window
        statement = (
            pg_insert(ThrottleRow)
            .values(key=key, count=1, window_start=now, updated_at=now, locked_until=None)
            .on_conflict_do_update(
                index_elements=[ThrottleRow.key],
                set_={
                    "count": case(
                        (ThrottleRow.window_start <= window_floor, 1),
                        else_=ThrottleRow.count + 1,
                    ),
                    "window_start": case(
                        (ThrottleRow.window_start <= window_floor, now),
                        else_=ThrottleRow.window_start,
                    ),
                    "updated_at": now,
                },
            )
            .returning(ThrottleRow.count)
        )
        count = await self._session.scalar(statement)
        return int(count if count is not None else 1)

    async def locked_until(self, key: str) -> datetime | None:
        row = await self._session.get(ThrottleRow, key)
        return row.locked_until if row is not None else None

    async def lock(self, key: str, until: datetime) -> None:
        statement = (
            pg_insert(ThrottleRow)
            .values(key=key, count=0, window_start=until, locked_until=until, updated_at=until)
            .on_conflict_do_update(
                index_elements=[ThrottleRow.key],
                set_={"locked_until": until, "updated_at": until},
            )
        )
        await self._session.execute(statement)

    async def clear(self, key: str) -> None:
        row = await self._session.get(ThrottleRow, key)
        if row is not None:
            await self._session.delete(row)
            await self._session.flush()


class SqlAuditRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, entry: AuditEntry) -> None:
        from uuid import uuid4

        self._session.add(
            AuditLogRow(
                id=str(uuid4()),
                actor_user_id=entry.actor_user_id,
                action=entry.action,
                result=entry.result,
                target_type=entry.target_type,
                target_id=entry.target_id,
                ip=entry.ip,
                user_agent=entry.user_agent,
                created_at=entry.occurred_at,
            )
        )
        await self._session.flush()


def build_repositories(session: AsyncSession) -> Repositories:
    return Repositories(
        users=SqlUserRepository(session),
        sessions=SqlSessionRepository(session),
        resets=SqlPasswordResetRepository(session),
        throttle=SqlThrottleRepository(session),
        audit=SqlAuditRepository(session),
    )


class SqlSessionFactory:
    """按请求提供仓储：`async with factory() as repos:`。"""

    def __init__(self, database_url: str, *, echo: bool = False) -> None:
        self._engine = create_async_engine(
            normalize_async_url(database_url),
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
            echo=echo,
        )
        self._sessionmaker = async_sessionmaker(self._engine, expire_on_commit=False)

    @asynccontextmanager
    async def __call__(self) -> AsyncIterator[Repositories]:
        async with self._sessionmaker() as session:
            try:
                yield build_repositories(session)
            except DomainError:
                # 业务性拒绝不是事务故障：限流计数、审计、令牌状态必须落库
                await session.commit()
                raise
            except BaseException:
                await session.rollback()
                raise
            else:
                await session.commit()

    async def dispose(self) -> None:
        await self._engine.dispose()
