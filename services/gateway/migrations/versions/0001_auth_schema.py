"""认证表结构：users / auth_sessions / password_reset_tokens / throttle_counters / audit_logs

Revision ID: 0001_auth_schema
Revises:
Create Date: 2026-11-26

设计要点：
- 主键统一 36 字符字符串（应用侧生成 UUID），便于未来分库/迁移到其他数据库；
- 时间列统一 `timestamptz`，应用只写 UTC tz-aware 值；
- 只存令牌哈希（SHA-256），库泄露不等于会话或重置链接可用；
- `throttle_counters` 以「已哈希的限流维度」为主键，原子 upsert 实现计数与锁定。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_auth_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TSTZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        # 应用层已 casefold，无需 citext 扩展（免去 CREATE EXTENSION 权限）
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default=sa.text("'active'")),
        sa.Column("tenant_id", sa.String(36), nullable=True),
        sa.Column("external_idp_sub", sa.String(255), nullable=True),
        sa.Column("email_verified_at", _TSTZ, nullable=True),
        sa.Column("password_updated_at", _TSTZ, nullable=True),
        sa.Column("last_login_at", _TSTZ, nullable=True),
        sa.Column("created_at", _TSTZ, nullable=False),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )

    op.create_table(
        "auth_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("refresh_hash", sa.String(64), nullable=False),
        sa.Column("issued_at", _TSTZ, nullable=False),
        sa.Column("expires_at", _TSTZ, nullable=False),
        sa.Column("revoked_at", _TSTZ, nullable=True),
        sa.Column("ip", sa.String(45), nullable=True),
        sa.Column("user_agent", sa.String(256), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_auth_sessions_user_id_users",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("refresh_hash", name="uq_auth_sessions_refresh_hash"),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])

    op.create_table(
        "password_reset_tokens",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("created_at", _TSTZ, nullable=False),
        sa.Column("expires_at", _TSTZ, nullable=False),
        sa.Column("used_at", _TSTZ, nullable=True),
        sa.Column("requested_ip", sa.String(45), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_password_reset_tokens_user_id_users",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("token_hash", name="uq_password_reset_tokens_token_hash"),
    )
    op.create_index(
        "ix_password_reset_tokens_user_id", "password_reset_tokens", ["user_id", "used_at"]
    )

    op.create_table(
        "throttle_counters",
        sa.Column("key", sa.String(80), primary_key=True),
        sa.Column("count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("window_start", _TSTZ, nullable=False),
        sa.Column("locked_until", _TSTZ, nullable=True),
        sa.Column("updated_at", _TSTZ, nullable=False),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_user_id", sa.String(36), nullable=True),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("result", sa.String(16), nullable=False),
        sa.Column("target_type", sa.String(32), nullable=True),
        sa.Column("target_id", sa.String(64), nullable=True),
        sa.Column("ip", sa.String(45), nullable=True),
        sa.Column("user_agent", sa.String(256), nullable=True),
        sa.Column("created_at", _TSTZ, nullable=False),
        # 用户注销后审计日志要留存，故 SET NULL
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name="fk_audit_logs_actor_user_id_users",
            ondelete="SET NULL",
        ),
    )
    op.create_index("ix_audit_logs_created_at", "audit_logs", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_audit_logs_created_at", table_name="audit_logs")
    op.drop_table("audit_logs")
    op.drop_table("throttle_counters")
    op.drop_index("ix_password_reset_tokens_user_id", table_name="password_reset_tokens")
    op.drop_table("password_reset_tokens")
    op.drop_index("ix_auth_sessions_user_id", table_name="auth_sessions")
    op.drop_table("auth_sessions")
    op.drop_table("users")
