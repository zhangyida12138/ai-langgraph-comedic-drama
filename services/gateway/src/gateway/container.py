"""依赖装配：把配置翻译成 Port 实现。

放在 main.py 之外，是为了让 `main.py` 只做「建 app、挂路由、挂中间件」，
装配细节（选哪种仓储、密钥怎么来）集中在这一处，便于审计。
"""

from __future__ import annotations

import logging
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from gateway.application.policy import AuthPolicy
from gateway.application.services import AuthServices, Repositories
from gateway.infrastructure.mailer import DevMailbox, LogMailer
from gateway.infrastructure.persistence.memory import (
    StaticRepositoryProvider,
    build_memory_repositories,
)
from gateway.infrastructure.persistence.postgres import SqlSessionFactory
from gateway.infrastructure.security import (
    Argon2PasswordHasher,
    JwtAccessTokenIssuer,
    SystemClock,
    UuidIdGenerator,
)
from gateway.settings import GatewaySettings

logger = logging.getLogger(__name__)

MIN_JWT_SECRET_LENGTH = 32


class RepositoryProvider(Protocol):
    def __call__(self) -> AbstractAsyncContextManager[Repositories]: ...


@dataclass(slots=True)
class AuthContainer:
    repositories: RepositoryProvider
    services: AuthServices
    dev_mailbox: DevMailbox | None = None
    shutdown: Callable[[], Awaitable[None]] | None = None


def _resolve_secret(settings: GatewaySettings) -> str:
    secret = (settings.jwt_secret or "").strip()
    if secret:
        if len(secret) < MIN_JWT_SECRET_LENGTH:
            raise RuntimeError(
                f"JWT_SECRET 至少 {MIN_JWT_SECRET_LENGTH} 个字符，当前 {len(secret)}"
            )
        return secret
    if settings.app_env != "local":
        raise RuntimeError("非本地环境必须显式配置 JWT_SECRET，拒绝以临时密钥启动")
    # 本地开发：临时密钥，进程重启后 access token 全部失效（可接受）
    logger.warning("未配置 JWT_SECRET，已生成临时密钥（仅本进程有效）")
    return secrets.token_urlsafe(48)


def _build_policy(settings: GatewaySettings) -> AuthPolicy:
    return AuthPolicy(
        access_ttl=timedelta(seconds=settings.access_token_ttl_seconds),
        refresh_ttl=timedelta(seconds=settings.refresh_token_ttl_seconds),
        reset_ttl=timedelta(seconds=settings.password_reset_ttl_seconds),
        password_min_length=settings.password_min_length,
        login_max_failures=settings.login_max_failures,
        login_window=timedelta(seconds=settings.login_window_seconds),
        login_lock=timedelta(seconds=settings.login_lock_seconds),
        ip_max_failures=settings.ip_max_failures,
        ip_window=timedelta(seconds=settings.ip_window_seconds),
        ip_lock=timedelta(seconds=settings.ip_lock_seconds),
        register_per_window=settings.register_per_hour,
        reset_request_per_window=settings.reset_request_per_hour,
        reset_request_ip_per_window=settings.reset_request_ip_per_hour,
        public_web_url=settings.public_web_url,
    )


def build_container(settings: GatewaySettings) -> AuthContainer | None:
    """返回 None 表示认证能力未启用（无数据库且本地环境），路由会回 503。"""
    hasher = Argon2PasswordHasher()
    policy = _build_policy(settings)
    dev_mailbox = (
        DevMailbox() if settings.auth_dev_mailbox and settings.app_env == "local" else None
    )

    clock = SystemClock()

    services_common = {
        "hasher": hasher,
        "tokens": JwtAccessTokenIssuer(
            _resolve_secret(settings),
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            ttl=policy.access_ttl,
            clock=clock,
        ),
        "clock": clock,
        "ids": UuidIdGenerator(),
        "mailer": LogMailer(dev_mailbox),
        "policy": policy,
        # 每次启动算一次，用于账号不存在时的等时校验
        "dummy_hash": hasher.hash(secrets.token_urlsafe(16)),
    }

    if settings.auth_repository == "memory":
        if settings.app_env != "local":
            raise RuntimeError("AUTH_REPOSITORY=memory 仅允许在 APP_ENV=local 下使用")
        logger.warning("认证使用内存仓储：重启即丢数据，仅限本地开发")
        repositories = build_memory_repositories()
        return AuthContainer(
            repositories=StaticRepositoryProvider(repositories),
            services=AuthServices(**services_common),
            dev_mailbox=dev_mailbox,
        )

    database_url = (settings.database_url or "").strip()
    if not database_url:
        if settings.app_env != "local":
            raise RuntimeError("非本地环境必须配置 DATABASE_URL，否则无法提供登录能力")
        logger.warning("未配置 DATABASE_URL，认证接口将返回 503（健康检查不受影响）")
        return None

    factory = SqlSessionFactory(database_url)
    return AuthContainer(
        repositories=factory,
        services=AuthServices(**services_common),
        dev_mailbox=dev_mailbox,
        shutdown=factory.dispose,
    )


async def _noop() -> None:  # pragma: no cover - 占位，避免 shutdown 为 None 时判空
    return None


async def close_container(container: AuthContainer | None) -> None:
    if container is not None and container.shutdown is not None:
        await container.shutdown()


__all__ = [
    "AuthContainer",
    "RepositoryProvider",
    "build_container",
    "close_container",
]

# 未使用但保留：AsyncIterator 用于 provider 的类型别名说明
_ = AsyncIterator
