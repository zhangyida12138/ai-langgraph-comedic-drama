"""领域错误。

约定：
- 只带业务语义（code + 面向用户的安全文案 + 可选字段级 details），**不带 HTTP 状态码**；
- code 是稳定契约，前端按 code 分支，文案可改；
- message 直接展示给最终用户，因此不得包含任何可用于枚举账号的信息。
"""

from __future__ import annotations


class DomainError(Exception):
    """所有领域错误的基类。"""

    code: str = "domain_error"

    def __init__(self, message: str, details: list[str] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or []


class InvalidEmail(DomainError):
    code = "invalid_email"


class WeakPassword(DomainError):
    code = "weak_password"


class InvalidCredentials(DomainError):
    """账号不存在 / 口令错误 / 账号被禁用 —— 三者必须共用同一个错误与文案。"""

    code = "invalid_credentials"

    def __init__(self) -> None:
        super().__init__("邮箱或密码不正确")


class TooManyAttempts(DomainError):
    code = "too_many_attempts"

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("尝试次数过多，请稍后再试")
        self.retry_after_seconds = retry_after_seconds


class ResetTokenInvalid(DomainError):
    """不存在、已使用、已过期、已失效 —— 统一成一个错误，避免探测 token 状态。"""

    code = "reset_token_invalid"

    def __init__(self) -> None:
        super().__init__("重置链接无效或已过期，请重新申请")


class Unauthenticated(DomainError):
    code = "unauthenticated"

    def __init__(self) -> None:
        super().__init__("登录状态已失效，请重新登录")


class AuthNotConfigured(DomainError):
    """缺少数据库或签名密钥等必需配置，认证能力未启用。"""

    code = "auth_not_configured"

    def __init__(self) -> None:
        super().__init__("认证服务未配置，请联系管理员")
