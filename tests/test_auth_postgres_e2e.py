"""PostgreSQL 端到端联调：真实建表 + 真实仓储 + 真实 HTTP 层。

与 test_auth.py 的分工：
- test_auth.py 用内存仓储，验证业务行为与状态机（快、无外部依赖）；
- 这里用真实 PostgreSQL，验证「装配是否正确」——仓储 SQL、事务边界、cookie 下发在
  真实数据库上真的能跑通。

未设置 DATABASE_URL 时自动跳过（CI 里配一个 PG service 即可自动纳入）。
运行：set DATABASE_URL=postgresql+asyncpg://user:pass@127.0.0.1:5432/db
     先跑 `uv run alembic -c services/gateway/alembic.ini upgrade head`
"""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from gateway.main import create_app
from gateway.settings import GatewaySettings

DATABASE_URL = os.environ.get("DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="需要 PostgreSQL：设置 DATABASE_URL 并先执行 alembic upgrade head",
)

EMAIL = f"e2e-{uuid.uuid4().hex[:8]}@example.com"
PASSWORD = "Postgres-E2E-Passw0rd"


def _unique_client_ip() -> tuple[str, int]:
    """每次跑用不同源 IP：限流计数会真的落库（这正是 C1 修复的证据），
    共用 IP 会让下一次运行直接撞上注册频率上限。"""
    return f"198.51.100.{int(uuid.uuid4().int % 250) + 1}", 50000


@pytest.fixture()
def client() -> TestClient:
    settings = GatewaySettings(
        service_name="gateway",
        app_env="local",
        auth_repository="postgres",
        database_url=DATABASE_URL,
        jwt_secret="test-secret-for-postgres-e2e-0123456789abcdef",
        public_web_url="http://localhost:5173",
        cors_origins=["http://localhost:5173"],
        trust_proxy_headers=False,
    )
    with TestClient(create_app(settings), client=_unique_client_ip()) as test_client:
        yield test_client


def test_full_auth_flow_against_postgres(client: TestClient) -> None:
    registered = client.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD})
    assert registered.status_code == 202

    login = client.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert login.status_code == 200
    access = login.json()["access_token"]
    assert client.cookies.get("cdrama_refresh")

    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"})
    assert me.status_code == 200
    assert me.json()["email"] == EMAIL

    # 轮换：refresh 后旧会话被撤销、新 cookie 生效
    rotated = client.post("/api/v1/auth/refresh")
    assert rotated.status_code == 200
    assert rotated.json()["access_token"] != access

    assert client.post("/api/v1/auth/logout").status_code == 204
    after_logout = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"}
    )
    assert after_logout.status_code == 401
