"""审计条目（领域值对象）。

认证类事件（注册、登录、登出、找回、改密）必须留痕，且**只记录脱敏信息**：
不写口令、不写令牌、不写完整邮箱。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class AuditEntry:
    action: str
    result: str
    occurred_at: datetime
    actor_user_id: str | None = None
    target_type: str | None = None
    target_id: str | None = None
    ip: str | None = None
    user_agent: str | None = None
