"""异常 → HTTP 映射。

领域错误不知道 HTTP 状态码，映射集中在这里：
- 业务码对外稳定（前端按 `code` 分支），文案可改；
- 未预期异常统一 500 且**不回显**内部信息（堆栈只进日志）。
"""

from __future__ import annotations

import logging

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from gateway.domain.errors import DomainError, TooManyAttempts

logger = logging.getLogger(__name__)

_STATUS_BY_CODE: dict[str, int] = {
    "invalid_email": 422,
    "weak_password": 422,
    "invalid_credentials": 401,
    "unauthenticated": 401,
    "too_many_attempts": 429,
    "reset_token_invalid": 400,
    "auth_not_configured": 503,
}


async def domain_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DomainError)
    status = _STATUS_BY_CODE.get(exc.code, 400)
    headers: dict[str, str] = {}
    if isinstance(exc, TooManyAttempts):
        headers["Retry-After"] = str(exc.retry_after_seconds)
    if status == 401:
        # 401 不应被任何中间层缓存
        headers["Cache-Control"] = "no-store"
    return JSONResponse(
        status_code=status,
        content={"code": exc.code, "message": exc.message, "details": exc.details},
        headers=headers,
    )


async def validation_error_handler(_: Request, exc: Exception) -> JSONResponse:
    """把 FastAPI 默认的 422 结构统一成本项目的 {code, message, details}。"""
    assert isinstance(exc, RequestValidationError)
    details: list[str] = []
    for error in exc.errors():
        field = ".".join(str(part) for part in error.get("loc", ()) if part != "body")
        message = str(error.get("msg", "参数不合法"))
        details.append(f"{field}: {message}" if field else message)
    return JSONResponse(
        status_code=422,
        content={"code": "validation_error", "message": "请求参数不合法", "details": details},
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("未处理异常：%s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"code": "internal_error", "message": "服务内部错误，请稍后重试", "details": []},
    )
