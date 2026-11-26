"""FastAPI 依赖：装配、来源校验、取当前用户。"""

from __future__ import annotations

import ipaddress
from collections.abc import AsyncIterator

from fastapi import Depends, HTTPException, Request, status

from gateway.application.services import AuthServices, Repositories
from gateway.container import AuthContainer
from gateway.domain.errors import AuthNotConfigured
from gateway.settings import GatewaySettings


def get_settings(request: Request) -> GatewaySettings:
    return request.app.state.settings


def get_container(request: Request) -> AuthContainer:
    container: AuthContainer | None = getattr(request.app.state, "auth_container", None)
    if container is None:
        raise AuthNotConfigured()
    return container


async def get_repositories(request: Request) -> AsyncIterator[Repositories]:
    """一次请求一个事务边界：正常返回时提交，抛异常时回滚（见 postgres.py）。"""
    container = get_container(request)
    async with container.repositories() as repositories:
        yield repositories


def get_services(container: AuthContainer = Depends(get_container)) -> AuthServices:
    return container.services


def client_ip(request: Request) -> str | None:
    """取客户端 IP。

    只有显式开启 `TRUST_PROXY_HEADERS` 才读 X-Forwarded-For——否则攻击者可以
    随手伪造该头，把 IP 维度的限流完全绕开。

    开启后取**最右**一跳：那是我们信任的反向代理追加的地址；最左值是客户端
    自己写的，可以任意伪造。本实现假定只有一层可信代理；若代理链更长，
    应改成按配置的跳数从右往左数，而不是现在的取末位。
    """
    settings: GatewaySettings = request.app.state.settings
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            candidate = forwarded.rsplit(",", 1)[-1].strip()
            if _is_ip(candidate):
                return candidate
    return request.client.host if request.client is not None else None


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def _allowed_origins(settings: GatewaySettings) -> set[str]:
    origins = {origin.rstrip("/") for origin in settings.cors_origins}
    origins.add(settings.public_web_url.rstrip("/"))
    return origins


async def require_same_origin(request: Request) -> None:
    """Cookie 参与鉴权的接口（refresh / logout）必须校验来源，防 CSRF。

    SameSite=Lax 已经挡住了绝大部分跨站场景，这一层是纵深防御：
    浏览器发 POST 一定带 Origin，因此正常情况下不会误伤。
    """
    settings: GatewaySettings = request.app.state.settings
    allowed = _allowed_origins(settings)

    origin = request.headers.get("origin")
    if origin is not None:
        if origin.rstrip("/") not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="来源不被允许")
        return

    referer = request.headers.get("referer")
    if referer is not None:
        if not any(referer == base or referer.startswith(base + "/") for base in allowed):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="来源不被允许")
