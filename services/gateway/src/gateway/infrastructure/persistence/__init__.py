"""持久化实现。

- `tables.py`：SQLAlchemy 表定义（与 Alembic 迁移 DDL 一一对应）；
- `postgres.py`：PostgreSQL 仓储实现与连接工厂；
- `memory.py`：内存实现，供单测与本地无库演示使用。
"""

from __future__ import annotations

__all__ = ["memory", "postgres", "tables"]
