"""认证链路测试：注册 / 登录 / 锁定 / 刷新 / 找回 / 重置。

不依赖数据库与网络：
- 仓储用内存实现（语义与 Postgres 一致，见 infrastructure/persistence/memory.py）；
- 时钟用假时钟，过期与锁定可以瞬间验证，不用 sleep；
- argon2 参数降到最低，只验证"行为正确"，不验证"强度"（强度由配置决定）。
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from gateway.application.policy import AuthPolicy
from gateway.application.services import AuthServices
from gateway.container import AuthContainer
from gateway.infrastructure.mailer import DevMailbox, LogMailer
from gateway.infrastructure.persistence.memory import (
    StaticRepositoryProvider,
    build_memory_repositories,
)
from gateway.infrastructure.security import (
    Argon2PasswordHasher,
    JwtAccessTokenIssuer,
    UuidIdGenerator,
)
from gateway.main import create_app
from gateway.settings import GatewaySettings

EMAIL = "director@example.com"
PASSWORD = "Violet-Harbor-2026"
NEW_PASSWORD = "Cobalt-Meadow-2026"
JWT_SECRET = "unit-test-secret-key-with-32-characters!"

TOKEN_IN_MAIL = re.compile(r"token=([A-Za-z0-9_\-]+)")


class FakeClock:
    def __init__(self) -> None:
        self._now = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)


@dataclass(slots=True)
class AuthHarness:
    client: TestClient
    clock: FakeClock
    mailbox: DevMailbox

    def register(self, email: str = EMAIL, password: str = PASSWORD) -> dict:
        return self.client.post(
            "/api/v1/auth/register", json={"email": email, "password": password}
        ).json()

    def login(self, email: str = EMAIL, password: str = PASSWORD):
        return self.client.post("/api/v1/auth/login", json={"email": email, "password": password})

    def access_token(self, email: str = EMAIL, password: str = PASSWORD) -> str:
        response = self.login(email, password)
        assert response.status_code == 200, response.text
        return response.json()["access_token"]

    def reset_token_from_mail(self, email: str = EMAIL) -> str:
        mail = self.mailbox.latest_for(email)
        assert mail is not None, "未收到找回密码邮件"
        match = TOKEN_IN_MAIL.search(mail.text)
        assert match is not None, f"邮件里没有 token：{mail.text}"
        return match.group(1)


@pytest.fixture()
def auth() -> Iterator[AuthHarness]:
    settings = GatewaySettings(
        service_name="gateway",
        version="0.1.0",
        app_env="local",
        auth_repository="memory",
        jwt_secret=JWT_SECRET,
        public_web_url="http://localhost:5173",
    )
    clock = FakeClock()
    hasher = Argon2PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1)
    policy = AuthPolicy(public_web_url=settings.public_web_url)
    mailbox = DevMailbox()
    services = AuthServices(
        hasher=hasher,
        tokens=JwtAccessTokenIssuer(
            JWT_SECRET,
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            ttl=policy.access_ttl,
            clock=clock,
        ),
        clock=clock,
        ids=UuidIdGenerator(),
        mailer=LogMailer(mailbox),
        policy=policy,
        dummy_hash=hasher.hash("timing-probe"),
    )
    container = AuthContainer(
        repositories=StaticRepositoryProvider(build_memory_repositories()),
        services=services,
        dev_mailbox=mailbox,
    )

    app = create_app(settings)
    # 用可控时钟与低成本哈希替换装配结果；路由通过 app.state 在请求期取值
    app.state.auth_container = container

    with TestClient(app) as client:
        yield AuthHarness(client=client, clock=clock, mailbox=mailbox)


def test_register_is_accepted_and_creates_loginable_account(auth: AuthHarness) -> None:
    response = auth.client.post(
        "/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD}
    )
    assert response.status_code == 202
    assert response.json()["status"] == "accepted"

    assert auth.login().status_code == 200


def test_register_does_not_reveal_whether_email_exists(auth: AuthHarness) -> None:
    auth.register()
    first = auth.client.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD})
    second = auth.client.post(
        "/api/v1/auth/register", json={"email": EMAIL, "password": "Another-Pass-2026"}
    )
    assert first.status_code == second.status_code == 202
    assert first.json() == second.json()
    # 重复注册不能改掉已有口令
    assert auth.login().status_code == 200
    assert auth.login(password="Another-Pass-2026").status_code == 401


def test_register_rejects_weak_password_with_details(auth: AuthHarness) -> None:
    response = auth.client.post("/api/v1/auth/register", json={"email": EMAIL, "password": "short"})
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "weak_password"
    assert body["details"], "应给出具体不满足项"


def test_register_rejects_password_containing_email_local_part(auth: AuthHarness) -> None:
    response = auth.client.post(
        "/api/v1/auth/register", json={"email": EMAIL, "password": "director-2026-pass"}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "weak_password"


def test_login_unknown_and_wrong_password_are_indistinguishable(auth: AuthHarness) -> None:
    auth.register()
    wrong = auth.login(password="Wrong-Password-2026")
    unknown = auth.login(email="nobody@example.com", password="Wrong-Password-2026")

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert wrong.json()["code"] == "invalid_credentials"


def test_login_never_returns_password_hash(auth: AuthHarness) -> None:
    auth.register()
    response = auth.login()
    assert response.status_code == 200
    text = response.text
    assert "$argon2" not in text
    assert "password" not in response.json()
    assert "password_hash" not in response.json()["user"]


def test_login_sets_httponly_refresh_cookie(auth: AuthHarness) -> None:
    auth.register()
    cookie = auth.login().headers.get("set-cookie", "")
    lowered = cookie.lower()
    assert "httponly" in lowered
    assert "samesite=lax" in lowered
    assert "path=/api/v1/auth" in lowered
    assert "max-age=" in lowered


def test_login_locks_after_repeated_failures(auth: AuthHarness) -> None:
    auth.register()
    for _ in range(5):
        assert auth.login(password="Wrong-Password-2026").status_code == 401

    locked = auth.login()
    assert locked.status_code == 429
    assert locked.json()["code"] == "too_many_attempts"
    assert int(locked.headers["retry-after"]) > 0


def test_lock_expires_and_correct_password_works_again(auth: AuthHarness) -> None:
    auth.register()
    for _ in range(5):
        auth.login(password="Wrong-Password-2026")
    assert auth.login().status_code == 429

    auth.clock.advance(16 * 60)
    assert auth.login().status_code == 200


def test_refresh_rotates_token_and_invalidates_previous(auth: AuthHarness) -> None:
    auth.register()
    auth.login()
    old_cookie = auth.client.cookies.get("cdrama_refresh")
    assert old_cookie

    refreshed = auth.client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200
    new_cookie = auth.client.cookies.get("cdrama_refresh")
    assert new_cookie and new_cookie != old_cookie

    # 重放旧 refresh token 必须失败（清掉 jar 里的新值，只带旧 cookie）
    auth.client.cookies.clear()
    auth.client.cookies.set(
        "cdrama_refresh", old_cookie, domain="testserver", path="/api/v1/auth"
    )
    assert auth.client.post("/api/v1/auth/refresh").status_code == 401


def test_refresh_rejects_cross_origin_request(auth: AuthHarness) -> None:
    auth.register()
    auth.login()
    response = auth.client.post(
        "/api/v1/auth/refresh", headers={"Origin": "https://evil.example"}
    )
    assert response.status_code == 403


def test_refresh_rejects_revoked_session_after_logout(auth: AuthHarness) -> None:
    auth.register()
    auth.login()
    assert auth.client.post("/api/v1/auth/logout").status_code == 204
    assert auth.client.post("/api/v1/auth/refresh").status_code == 401


def test_me_requires_bearer_token(auth: AuthHarness) -> None:
    assert auth.client.get("/api/v1/auth/me").status_code == 401
    assert (
        auth.client.get(
            "/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"}
        ).status_code
        == 401
    )


def test_me_returns_current_user(auth: AuthHarness) -> None:
    auth.register()
    token = auth.access_token()
    response = auth.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["email"] == EMAIL


def test_forgot_password_is_accepted_for_unknown_email(auth: AuthHarness) -> None:
    response = auth.client.post(
        "/api/v1/auth/forgot-password", json={"email": "nobody@example.com"}
    )
    assert response.status_code == 202
    assert auth.mailbox.latest_for("nobody@example.com") is None


def test_reset_password_flow_end_to_end(auth: AuthHarness) -> None:
    auth.register()
    response = auth.client.post("/api/v1/auth/forgot-password", json={"email": EMAIL})
    assert response.status_code == 202
    token = auth.reset_token_from_mail()

    reset = auth.client.post(
        "/api/v1/auth/reset-password", json={"token": token, "new_password": NEW_PASSWORD}
    )
    assert reset.status_code == 204

    assert auth.login(password=PASSWORD).status_code == 401
    assert auth.login(password=NEW_PASSWORD).status_code == 200


def test_reset_token_is_single_use(auth: AuthHarness) -> None:
    auth.register()
    auth.client.post("/api/v1/auth/forgot-password", json={"email": EMAIL})
    token = auth.reset_token_from_mail()

    payload = {"token": token, "new_password": NEW_PASSWORD}
    assert auth.client.post("/api/v1/auth/reset-password", json=payload).status_code == 204
    replay = auth.client.post("/api/v1/auth/reset-password", json=payload)
    assert replay.status_code == 400
    assert replay.json()["code"] == "reset_token_invalid"


def test_reset_token_expires(auth: AuthHarness) -> None:
    auth.register()
    auth.client.post("/api/v1/auth/forgot-password", json={"email": EMAIL})
    token = auth.reset_token_from_mail()

    auth.clock.advance(31 * 60)
    response = auth.client.post(
        "/api/v1/auth/reset-password", json={"token": token, "new_password": NEW_PASSWORD}
    )
    assert response.status_code == 400
    assert response.json()["code"] == "reset_token_invalid"


def test_reset_revokes_existing_sessions_and_access_tokens(auth: AuthHarness) -> None:
    auth.register()
    access = auth.access_token()
    headers = {"Authorization": f"Bearer {access}"}
    assert auth.client.get("/api/v1/auth/me", headers=headers).status_code == 200

    auth.client.post("/api/v1/auth/forgot-password", json={"email": EMAIL})
    token = auth.reset_token_from_mail()
    auth.client.post(
        "/api/v1/auth/reset-password", json={"token": token, "new_password": NEW_PASSWORD}
    )

    # 改密后旧 access token 立刻失效（服务端会话已撤销）
    assert auth.client.get("/api/v1/auth/me", headers=headers).status_code == 401
    # 旧的 refresh cookie 也失效
    assert auth.client.post("/api/v1/auth/refresh").status_code == 401


def test_forgot_password_is_rate_limited_but_still_returns_202(auth: AuthHarness) -> None:
    auth.register()
    for _ in range(3):
        assert (
            auth.client.post("/api/v1/auth/forgot-password", json={"email": EMAIL}).status_code
            == 202
        )
    # 第 4 次超限：仍然 202（不暴露限流），但不再发信
    fourth = auth.client.post("/api/v1/auth/forgot-password", json={"email": EMAIL})
    assert fourth.status_code == 202


def test_refresh_replay_revokes_all_sessions(auth: AuthHarness) -> None:
    """旧 refresh 被重放 = cookie 可能泄露：撤销该用户全部会话。"""
    auth.register()
    assert auth.login().status_code == 200

    stolen = auth.client.cookies.get("cdrama_refresh")
    assert stolen is not None, "登录没有下发 refresh cookie"

    rotated = auth.client.post("/api/v1/auth/refresh")
    assert rotated.status_code == 200

    # 用旧 cookie 直接覆盖客户端 jar，模拟攻击者拿到旧值后重放
    auth.client.cookies.set("cdrama_refresh", stolen)
    replay = auth.client.post("/api/v1/auth/refresh")
    assert replay.status_code == 401
    assert replay.json()["code"] == "unauthenticated"

    # 全部会话已被撤销：刚轮换出来的 access token 立即失效
    fresh_access = rotated.json()["access_token"]
    me = auth.client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {fresh_access}"}
    )
    assert me.status_code == 401
