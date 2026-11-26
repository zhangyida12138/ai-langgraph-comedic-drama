"""gateway 领域层。

只依赖标准库：不 import fastapi / pydantic / sqlalchemy / langgraph。
业务规则（口令强度、邮箱规范化、令牌生命周期、登录锁定策略）全部在这里，
换框架、换数据库、换邮件服务都不需要改本目录。
"""

from __future__ import annotations

__all__ = ["errors", "ports", "reset", "session", "user", "values"]
