"""Alembic 环境：异步引擎 + 从配置读 DATABASE_URL。

之所以不用 `alembic.ini` 里的 `sqlalchemy.url`：本项目所有服务只认 `DATABASE_URL`
一个来源（见 cdrama_common.config），迁移也走同一条路径，避免两处配置漂移。
"""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from gateway.infrastructure.persistence.postgres import normalize_async_url
from gateway.infrastructure.persistence.tables import Base
from gateway.settings import GatewaySettings
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _database_url() -> str:
    url = GatewaySettings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL 未配置：无法执行迁移")
    return normalize_async_url(url)


def run_migrations_offline() -> None:
    """生成 SQL（`alembic upgrade head --sql`），不连库。"""
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    config.set_main_option("sqlalchemy.url", _database_url())
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
