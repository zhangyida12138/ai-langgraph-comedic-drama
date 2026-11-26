"""仓储接口（domain 层声明，infrastructure 层实现）。

依赖方向：domain 不 import 任何实现；application 只依赖这些 Protocol。
换 PostgreSQL / 内存 / 未来的其它存储，只替换 infrastructure 实现。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Protocol

from gateway.domain.audit import AuditEntry
from gateway.domain.reset import PasswordResetToken
from gateway.domain.session import AuthSession
from gateway.domain.user import User
from gateway.domain.values import Email


class UserRepository(Protocol):
    async def add(self, user: User) -> None: ...

    async def by_email(self, email: Email) -> User | None: ...

    async def by_id(self, user_id: str) -> User | None: ...

    async def update(self, user: User) -> None: ...


class SessionRepository(Protocol):
    async def add(self, session: AuthSession) -> None: ...

    async def by_id(self, session_id: str) -> AuthSession | None: ...

    async def by_refresh_hash(self, refresh_hash: str) -> AuthSession | None: ...

    async def revoke(self, session_id: str, now: datetime) -> bool:
        """撤销会话；返回 False 表示本来就已撤销（并发轮换 / 令牌重放）。"""

    async def revoke_all_for_user(self, user_id: str, now: datetime) -> int: ...


class PasswordResetRepository(Protocol):
    async def add(self, token: PasswordResetToken) -> None: ...

    async def by_hash(self, token_hash: str) -> PasswordResetToken | None: ...

    async def consume(self, token_id: str, now: datetime) -> bool:
        """原子地把令牌标记为已用。返回 False 表示已被其它请求消费。"""
        ...

    async def invalidate_for_user(self, user_id: str, now: datetime) -> int: ...


class ThrottleRepository(Protocol):
    """计数型限流（不依赖 Redis：当前基础设施里没有 Redis，见 docker-compose.yml）。"""

    async def hit(self, key: str, now: datetime, window: timedelta) -> int:
        """在滑出窗口时重置计数并 +1，返回当前窗口内的计数。"""
        ...

    async def locked_until(self, key: str) -> datetime | None: ...

    async def lock(self, key: str, until: datetime) -> None: ...

    async def clear(self, key: str) -> None: ...


class AuditRepository(Protocol):
    async def add(self, entry: AuditEntry) -> None: ...
