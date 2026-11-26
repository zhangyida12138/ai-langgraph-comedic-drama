"""用户聚合。

不变量（在聚合内强制，不依赖数据库约束兜底）：
- email 必须是 `Email` 值对象（已规范化）；
- password_hash 非空且看起来是 argon2 格式（`$argon2id$`），拒绝明文入库；
- 时间一律由外部注入（`now` 参数），领域对象内部不调用 `datetime.now()`。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from gateway.domain.values import Email

# argon2id 的 PHC 字符串前缀；用于在聚合内挡住"把明文当哈希传进来"这类错误
_ARGON2_PREFIX = "$argon2"


class UserStatus(StrEnum):
    ACTIVE = "active"
    PENDING = "pending"
    DISABLED = "disabled"


@dataclass(slots=True)
class User:
    id: str
    email: Email
    password_hash: str
    created_at: datetime
    status: UserStatus = UserStatus.ACTIVE
    tenant_id: str | None = None
    email_verified_at: datetime | None = None
    password_updated_at: datetime | None = None
    last_login_at: datetime | None = None
    _extra: dict[str, object] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if not self.id:
            raise ValueError("user.id 不能为空")
        if not self.password_hash.startswith(_ARGON2_PREFIX):
            raise ValueError("password_hash 必须是 argon2 哈希，拒绝明文或弱算法")

    def is_active(self) -> bool:
        return self.status is UserStatus.ACTIVE

    def record_login(self, now: datetime) -> None:
        self.last_login_at = now

    def replace_hash(self, new_hash: str) -> None:
        """仅升级哈希参数用：不动 `password_updated_at`，因此不会踢掉其它会话。"""
        if not new_hash.startswith(_ARGON2_PREFIX):
            raise ValueError("新哈希必须是 argon2 哈希")
        self.password_hash = new_hash

    def change_password(self, new_hash: str, now: datetime) -> None:
        if not new_hash.startswith(_ARGON2_PREFIX):
            raise ValueError("新哈希必须是 argon2 哈希")
        if new_hash == self.password_hash:
            raise ValueError("新旧口令哈希相同，调用方应已拒绝重复口令")
        self.password_hash = new_hash
        self.password_updated_at = now

    def invalidates_token_issued_at(self, issued_at: datetime) -> bool:
        """改密之后签发的旧 access token 必须立即失效（配合 JWT 的 iat 校验）。"""
        return self.password_updated_at is not None and issued_at < self.password_updated_at
