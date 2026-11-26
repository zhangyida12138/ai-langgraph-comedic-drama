"""用例依赖包：把 Port 实现按「一次请求一组仓储 + 一组无状态服务」组装。

仓储随请求创建（Postgres 需要一个 AsyncSession），无状态服务进程级复用。
"""

from __future__ import annotations

from dataclasses import dataclass

from gateway.application.policy import AuthPolicy
from gateway.application.ports import (
    AccessTokenIssuer,
    Clock,
    IdGenerator,
    Mailer,
    PasswordHasher,
)
from gateway.domain.ports import (
    AuditRepository,
    PasswordResetRepository,
    SessionRepository,
    ThrottleRepository,
    UserRepository,
)


@dataclass(frozen=True, slots=True)
class Repositories:
    users: UserRepository
    sessions: SessionRepository
    resets: PasswordResetRepository
    throttle: ThrottleRepository
    audit: AuditRepository


@dataclass(frozen=True, slots=True)
class AuthServices:
    hasher: PasswordHasher
    tokens: AccessTokenIssuer
    clock: Clock
    ids: IdGenerator
    mailer: Mailer
    policy: AuthPolicy
    # 账号不存在时也要做一次等价耗时的哈希校验，避免用响应时间枚举账号
    dummy_hash: str
