"""找回密码令牌。

安全约束：
- 明文 token 只出现在邮件链接里，库里只存哈希；
- 30 分钟过期、一次性使用（消费即置 used_at）；
- 申请新令牌时把该用户其它未用令牌全部作废，避免旧链接长期有效。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(slots=True)
class PasswordResetToken:
    id: str
    user_id: str
    token_hash: str
    created_at: datetime
    expires_at: datetime
    requested_ip: str | None = None
    used_at: datetime | None = None

    def is_usable(self, now: datetime) -> bool:
        return self.used_at is None and self.expires_at > now

    def consume(self, now: datetime) -> None:
        if self.used_at is not None:
            raise ValueError("令牌已被使用")
        self.used_at = now
