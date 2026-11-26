"""gateway 入口。

装配顺序：读配置 → 建认证容器 → 挂健康检查与认证路由 → 安全响应头 → CORS。
业务规则在 `domain/`，用例编排在 `application/`，HTTP 适配在 `interfaces/http/`，
本文件只做进程级装配（见 AGENTS.md「DDD 分层与依赖方向」）。

启动（仓库根目录）：
    uv run uvicorn gateway.main:app --reload --port 8000
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from cdrama_common import configure_logging, create_health_router
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from gateway import __version__
from gateway.container import build_container, close_container
from gateway.domain.errors import DomainError
from gateway.interfaces.http.auth_router import dev_router
from gateway.interfaces.http.auth_router import router as auth_router
from gateway.interfaces.http.errors import (
    domain_error_handler,
    unhandled_error_handler,
    validation_error_handler,
)
from gateway.settings import GatewaySettings

SERVICE_NAME = "gateway"
AUTH_PREFIX = "/api/v1/auth"

logger = logging.getLogger(__name__)


def create_app(settings: GatewaySettings | None = None) -> FastAPI:
    """工厂函数：测试可注入自定义 settings，不依赖全局状态。"""
    settings = settings or GatewaySettings(service_name=SERVICE_NAME, version=__version__)
    configure_logging(settings.log_level)

    container = build_container(settings)
    if container is None:
        logger.warning("认证能力未启用：/api/v1/auth/* 将返回 503")
    elif settings.app_env != "local" and not settings.trust_proxy_headers:
        # 非本地环境几乎一定在反向代理之后：不开这项，所有请求会共用代理 IP，
        # IP 维度的限流会把全部用户当成同一来源，反而变成可用性风险。
        logger.warning(
            "TRUST_PROXY_HEADERS 未开启：所有请求将视为同一 IP，"
            "请确认部署在可信反向代理之后并设置 TRUST_PROXY_HEADERS=true"
        )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await close_container(container)

    app = FastAPI(
        title="漫剧平台 · gateway",
        version=__version__,
        description="唯一对外入口；业务路由挂 /api/v1，内部服务由网关聚合。",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.auth_container = container

    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)

    app.include_router(create_health_router(service_name=SERVICE_NAME, version=__version__))
    app.include_router(auth_router)

    # 开发信箱只在本地存在：生产环境这条路由根本不会注册
    if container is not None and container.dev_mailbox is not None:
        app.include_router(dev_router)
        logger.warning("已启用开发信箱 /api/v1/auth/_dev/mailbox（仅本地）")

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        # 重置链接带 token，禁止通过 Referer 泄露给第三方
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
        )
        if request.url.path.startswith(AUTH_PREFIX):
            # 含令牌的响应一律不入缓存（浏览器、代理、CDN）
            response.headers["Cache-Control"] = "no-store"
        return response

    # 生产环境前端与网关同源；本地直连 8000 调试时才需要 CORS，故按配置放开。
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    return app


app = create_app()
