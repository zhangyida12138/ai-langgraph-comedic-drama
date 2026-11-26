"""登录会话（refresh token 的服务端记录）。

refresh token 明文只在 Cookie 里出现一次，库里只存 SHA-256 哈希：
- 数据库泄露不等于会话被接管；
- 每次刷新都轮换（旧的立刻 revoke），被窃取的旧 token 复用会立即失效；
- 登出 / 改密 = 把 user 名下所有会话置 revoked。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(slots=True)
class AuthSession:
    id: str
    user_id: str
    refresh_hash: str
    issued_at: datetime
    expires_at: datetime
    ip: str | None = None
    user_agent: str | None = None
    revoked_at: datetime | None = None

    def is_usable(self, now: datetime) -> bool:
        return self.revoked_at is None and self.expires_at > now

    def revoke(self, now: datetime) -> None:
        if self.revoked_at is None:
            self.revoked_at = now
