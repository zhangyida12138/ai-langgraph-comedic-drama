"""请求 / 响应模型。

注意：**不要**给请求模型开 `str_strip_whitespace`——那会静默改掉用户口令里的
首尾空格，导致"注册时能过、登录时对不上"这类极难排查的问题。
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

from gateway.domain.user import User

PASSWORD_MAX_LENGTH = 128


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=1, max_length=PASSWORD_MAX_LENGTH)


class UserOut(BaseModel):
    id: str
    email: str
    created_at: datetime
    email_verified: bool

    @classmethod
    def from_domain(cls, user: User) -> UserOut:
        return cls(
            id=user.id,
            email=user.email.value,
            created_at=user.created_at,
            email_verified=user.email_verified_at is not None,
        )


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserOut


class MessageResponse(BaseModel):
    """防枚举接口的统一响应：注册 / 找回密码都用它，文案固定。"""

    status: Literal["accepted"] = "accepted"
    message: str


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: list[str] = Field(default_factory=list)
