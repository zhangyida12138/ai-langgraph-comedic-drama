"""认证 HTTP 接口。

接口清单（契约详见 docs/auth-design.md §3）：
| 方法 | 路径                            | 成功 | 说明                                   |
| ---- | ------------------------------- | ---- | -------------------------------------- |
| POST | /api/v1/auth/register           | 202  | 防枚举：不区分邮箱是否已注册           |
| POST | /api/v1/auth/login              | 200  | 返回 access token，refresh 走 Cookie   |
| POST | /api/v1/auth/refresh            | 200  | 轮换 refresh，旧的立即失效             |
| POST | /api/v1/auth/logout             | 204  | 撤销当前会话（幂等）                   |
| POST | /api/v1/auth/forgot-password    | 202  | 防枚举：账号不存在也回 202             |
| POST | /api/v1/auth/reset-password     | 204  | 令牌一次性，改密后踢掉全部会话         |
| GET  | /api/v1/auth/me                 | 200  | 需 Bearer access token                 |
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from gateway.application import auth as usecases
from gateway.application.services import AuthServices, Repositories
from gateway.container import AuthContainer
from gateway.domain.errors import Unauthenticated
from gateway.interfaces.http.deps import (
    client_ip,
    get_container,
    get_repositories,
    get_services,
    get_settings,
    require_same_origin,
)
from gateway.interfaces.http.schemas import (
    ErrorResponse,
    ForgotPasswordRequest,
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    ResetPasswordRequest,
    TokenResponse,
    UserOut,
)
from gateway.settings import GatewaySettings

router = APIRouter(prefix="/api/v1/auth", tags=["认证"])
dev_router = APIRouter(prefix="/api/v1/auth", tags=["开发辅助"])

REGISTER_MESSAGE = "若该邮箱可用，账号已创建并发送欢迎邮件；若已注册则不会重复创建，请直接登录。"
FORGOT_MESSAGE = "若该邮箱已注册，重置链接已发送，请查收邮件（30 分钟内有效）。"

_ERROR_401 = {401: {"model": ErrorResponse, "description": "未认证"}}
_ERROR_429 = {429: {"model": ErrorResponse, "description": "尝试过于频繁，已临时锁定"}}


def _set_refresh_cookie(
    response: Response, settings: GatewaySettings, services: AuthServices, token: str
) -> None:
    policy = services.policy
    response.set_cookie(
        key=policy.cookie_name,
        value=token,
        max_age=int(policy.refresh_ttl.total_seconds()),
        httponly=True,  # JS 读不到，XSS 也偷不走
        secure=settings.effective_cookie_secure,
        samesite="lax",  # 跨站 POST 不带 Cookie，配合 require_same_origin 防 CSRF
        path=policy.cookie_path,  # 只发给 /api/v1/auth，业务接口收不到
    )


def _clear_refresh_cookie(
    response: Response, settings: GatewaySettings, services: AuthServices
) -> None:
    policy = services.policy
    response.delete_cookie(
        key=policy.cookie_name,
        path=policy.cookie_path,
        secure=settings.effective_cookie_secure,
        httponly=True,
        samesite="lax",
    )


def _token_response(result: usecases.LoginResult, services: AuthServices) -> TokenResponse:
    return TokenResponse(
        access_token=result.access_token,
        expires_in=int(services.policy.access_ttl.total_seconds()),
        user=UserOut.from_domain(result.user),
    )


@router.post(
    "/register",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=MessageResponse,
    summary="注册",
    responses={**_ERROR_429, 422: {"model": ErrorResponse, "description": "邮箱或口令不合法"}},
)
async def register(
    payload: RegisterRequest,
    request: Request,
    repositories: Repositories = Depends(get_repositories),
    services: AuthServices = Depends(get_services),
) -> MessageResponse:
    await usecases.register(
        repositories,
        services,
        email_raw=str(payload.email),
        password_raw=payload.password,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    return MessageResponse(message=REGISTER_MESSAGE)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="登录",
    responses={**_ERROR_401, **_ERROR_429},
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    repositories: Repositories = Depends(get_repositories),
    services: AuthServices = Depends(get_services),
) -> TokenResponse:
    result = await usecases.login(
        repositories,
        services,
        email_raw=str(payload.email),
        password_raw=payload.password,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    _set_refresh_cookie(response, get_settings(request), services, result.refresh_token)
    return _token_response(result, services)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="刷新访问令牌",
    dependencies=[Depends(require_same_origin)],
    responses={**_ERROR_401},
)
async def refresh(
    request: Request,
    response: Response,
    repositories: Repositories = Depends(get_repositories),
    services: AuthServices = Depends(get_services),
) -> TokenResponse:
    settings = get_settings(request)
    raw = request.cookies.get(services.policy.cookie_name)
    try:
        result = await usecases.refresh_session(
            repositories,
            services,
            refresh_raw=raw,
            ip=client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
    except Unauthenticated:
        # Cookie 已失效：顺手清掉，避免前端反复撞 401
        _clear_refresh_cookie(response, settings, services)
        raise
    _set_refresh_cookie(response, settings, services, result.refresh_token)
    return _token_response(result, services)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="登出",
    dependencies=[Depends(require_same_origin)],
)
async def logout(
    request: Request,
    response: Response,
    repositories: Repositories = Depends(get_repositories),
    services: AuthServices = Depends(get_services),
) -> None:
    await usecases.logout(
        repositories,
        services,
        refresh_raw=request.cookies.get(services.policy.cookie_name),
    )
    _clear_refresh_cookie(response, get_settings(request), services)


@router.post(
    "/forgot-password",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=MessageResponse,
    summary="申请重置密码",
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    repositories: Repositories = Depends(get_repositories),
    services: AuthServices = Depends(get_services),
) -> MessageResponse:
    await usecases.request_password_reset(
        repositories,
        services,
        email_raw=str(payload.email),
        ip=client_ip(request),
    )
    return MessageResponse(message=FORGOT_MESSAGE)


@router.post(
    "/reset-password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="用重置令牌设置新密码",
    responses={400: {"model": ErrorResponse, "description": "令牌无效或已过期"}},
)
async def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    repositories: Repositories = Depends(get_repositories),
    services: AuthServices = Depends(get_services),
) -> None:
    await usecases.reset_password(
        repositories,
        services,
        token_raw=payload.token,
        new_password=payload.new_password,
        ip=client_ip(request),
    )


@router.get("/me", response_model=UserOut, summary="当前用户", responses={**_ERROR_401})
async def me(
    request: Request,
    repositories: Repositories = Depends(get_repositories),
    services: AuthServices = Depends(get_services),
) -> UserOut:
    authorization = request.headers.get("authorization", "")
    token = authorization[7:].strip() if authorization[:7].lower() == "bearer " else None
    user = await usecases.authenticate(repositories, services, access_token=token)
    return UserOut.from_domain(user)


# =============================================================================
# 开发辅助：仅在 APP_ENV=local 且启用了内存信箱时由 main.py 挂载
# =============================================================================


@dev_router.get("/_dev/mailbox", summary="查看本地开发信箱（仅 local）")
async def read_dev_mailbox(
    email: str = Query(min_length=3, max_length=320),
    container: AuthContainer = Depends(get_container),
) -> dict[str, str]:
    mailbox = container.dev_mailbox
    if mailbox is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="未启用本地信箱")
    mail = mailbox.latest_for(email)
    if mail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="没有该邮箱的邮件")
    return {
        "to": mail.to,
        "subject": mail.subject,
        "text": mail.text,
        "created_at": mail.created_at.isoformat(),
    }
