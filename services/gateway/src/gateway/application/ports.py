"""应用层 Port：外部能力的抽象。

infrastructure 提供实现（argon2 / PyJWT / SMTP 或日志邮件），
application 只按这些 Protocol 编程，因此换实现不需要改用例代码。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from gateway.domain.values import Email


class PasswordHasher(Protocol):
    def hash(self, password: str) -> str: ...

    def verify(self, password: str, password_hash: str) -> bool: ...

    def needs_rehash(self, password_hash: str) -> bool:
        """argon2 参数升级后，下次成功登录时静默重算哈希。"""
        ...


@dataclass(frozen=True, slots=True)
class AccessClaims:
    user_id: str
    session_id: str
    issued_at: datetime
    expires_at: datetime


class AccessTokenIssuer(Protocol):
    def issue(self, user_id: str, session_id: str, now: datetime) -> tuple[str, datetime]:
        """返回 (token, 过期时间)。"""
        ...

    def verify(self, token: str) -> AccessClaims:
        """签名/过期/类型校验失败时抛 `domain.errors.Unauthenticated`。"""
        ...


class Clock(Protocol):
    def now(self) -> datetime:
        """UTC 且 tz-aware。测试注入假时钟即可验证过期与锁定。"""
        ...


class IdGenerator(Protocol):
    def new_id(self) -> str: ...


class Mailer(Protocol):
    async def send(self, to: Email, subject: str, text: str) -> None: ...
