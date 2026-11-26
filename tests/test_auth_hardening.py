"""认证加固回归测试。

针对安全审计 / 质量评估发现的三类失效模式：

1. 业务性拒绝（InvalidCredentials / TooManyAttempts）走的是异常分支，
   若把「限流计数 + 审计」和业务失败放在同一个事务里回滚，生产环境（Postgres）
   的爆破防护会随 401 一起消失——内存仓储没有事务，单测覆盖不到这一层。
2. refresh 令牌重放要能识别，并撤销该用户全部会话。
3. X-Forwarded-For 必须取最右一跳且校验为合法 IP，否则 IP 维度限流可被伪造绕过。
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from gateway.interfaces.http.deps import client_ip
from sqlalchemy.exc import ProgrammingError
from starlette.requests import Request
from test_auth import AuthHarness  # noqa: F401  (类型引用)

DATABASE_URL = os.environ.get("DATABASE_URL")


# =============================================================================
# 1. 事务边界：业务拒绝不能回滚限流计数
# =============================================================================


@pytest.mark.skipif(not DATABASE_URL, reason="需要 PostgreSQL：设置 DATABASE_URL 后运行")
def test_throttle_counter_survives_business_rejection() -> None:
    from gateway.domain.errors import InvalidCredentials
    from gateway.infrastructure.persistence.postgres import SqlSessionFactory

    factory = SqlSessionFactory(str(DATABASE_URL))
    key = f"test:{uuid.uuid4()}"
    now = datetime.now(UTC)
    window = timedelta(minutes=15)

    async def scenario() -> int:
        # 第一次：计数 +1 后抛业务异常，模拟「口令错误」
        try:
            async with factory() as repos:
                await repos.throttle.hit(key, now, window)
                raise InvalidCredentials()
        except InvalidCredentials:
            pass
        # 第二次：同一 key 再 +1。若上一次被回滚，这里只会拿到 1
        async with factory() as repos:
            return await repos.throttle.hit(key, now, window)

    try:
        count = asyncio.run(scenario())
    except ProgrammingError as error:  # 表还没建（未执行 make db-migrate）
        pytest.skip(f"数据库未迁移：{error}")
    finally:
        asyncio.run(factory.dispose())

    assert count == 2, "业务异常把限流计数一起回滚了（C1 回归）：爆破防护会失效"


# =============================================================================
# 2. 客户端 IP 解析
# =============================================================================


def _request(*, forwarded: str | None, trust: bool) -> Request:
    headers = [] if forwarded is None else [(b"x-forwarded-for", forwarded.encode())]
    app = SimpleNamespace(
        state=SimpleNamespace(settings=SimpleNamespace(trust_proxy_headers=trust))
    )
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "query_string": b"",
            "headers": headers,
            "app": app,
            "client": ("203.0.113.7", 443),
        }
    )


def test_client_ip_prefers_rightmost_hop() -> None:
    # 最左是客户端自己写的，可以伪造；最右才是可信代理追加的地址
    request = _request(forwarded="1.2.3.4, 198.51.100.9", trust=True)
    assert client_ip(request) == "198.51.100.9"


def test_client_ip_ignores_forwarded_header_when_proxy_untrusted() -> None:
    request = _request(forwarded="1.2.3.4", trust=False)
    assert client_ip(request) == "203.0.113.7"


def test_client_ip_rejects_non_ip_forwarded_value() -> None:
    request = _request(forwarded="not-an-ip'; DROP TABLE users;--", trust=True)
    assert client_ip(request) == "203.0.113.7"
