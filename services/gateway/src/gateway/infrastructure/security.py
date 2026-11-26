"""密码哈希与访问令牌的实现。

- 口令：argon2id（OWASP 推荐），参数显式固定并可随 `needs_rehash` 平滑升级；
- 令牌：HS256 JWT，`typ=access` 防「拿 refresh 当 access 用」，
  并带 `iss` / `aud`，避免同一密钥在多服务间被混用。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from argon2.low_level import Type

from gateway.application.ports import AccessClaims, Clock
from gateway.domain.errors import Unauthenticated

ALGORITHM = "HS256"


class Argon2PasswordHasher:
    """argon2id 参数：内存 64 MiB、3 轮、4 并行 —— 约 50-80ms/次，能挡住离线爆破，
    又不至于把登录接口变成 DoS 放大器（配合登录限流）。"""

    def __init__(
        self,
        *,
        time_cost: int = 3,
        memory_cost: int = 65536,
        parallelism: int = 4,
        hash_len: int = 32,
        salt_len: int = 16,
    ) -> None:
        self._hasher = PasswordHasher(
            time_cost=time_cost,
            memory_cost=memory_cost,
            parallelism=parallelism,
            hash_len=hash_len,
            salt_len=salt_len,
            type=Type.ID,
        )

    def hash(self, password: str) -> str:
        return self._hasher.hash(password)

    def verify(self, password: str, password_hash: str) -> bool:
        try:
            return self._hasher.verify(password_hash, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            # 不区分"口令错"与"哈希损坏"：对调用方都是校验失败
            return False

    def needs_rehash(self, password_hash: str) -> bool:
        try:
            return self._hasher.check_needs_rehash(password_hash)
        except InvalidHashError:
            return True


class JwtAccessTokenIssuer:
    def __init__(
        self,
        secret: str,
        *,
        issuer: str,
        audience: str,
        ttl: timedelta,
        clock: Clock | None = None,
        leeway_seconds: int = 5,
    ) -> None:
        self._secret = secret
        self._issuer = issuer
        self._audience = audience
        self._ttl = ttl
        # 过期判定走注入时钟：测试里假时钟推进后行为与生产一致，不依赖系统时间
        self._clock: Clock = clock if clock is not None else SystemClock()
        self._leeway = leeway_seconds

    def issue(self, user_id: str, session_id: str, now: datetime) -> tuple[str, datetime]:
        expires_at = now + self._ttl
        payload = {
            "sub": user_id,
            "sid": session_id,
            "typ": "access",
            "iss": self._issuer,
            "aud": self._audience,
            "iat": now.timestamp(),
            "exp": expires_at.timestamp(),
            "jti": uuid.uuid4().hex,
        }
        return jwt.encode(payload, self._secret, algorithm=ALGORITHM), expires_at

    def verify(self, token: str) -> AccessClaims:
        try:
            payload = jwt.decode(
                token,
                self._secret,
                algorithms=[ALGORITHM],
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._leeway,
                options={
                    "require": ["exp", "iat", "sub", "sid", "aud", "iss"],
                    # 时间校验交给注入时钟，理由见 __init__
                    "verify_exp": False,
                    "verify_iat": False,
                },
            )
        except jwt.PyJWTError as exc:  # 过期 / 签名不符 / 结构错 统一按未认证处理
            raise Unauthenticated() from exc

        if payload.get("typ") != "access":
            raise Unauthenticated()

        try:
            issued_at = datetime.fromtimestamp(float(payload["iat"]), tz=UTC)
            expires_at = datetime.fromtimestamp(float(payload["exp"]), tz=UTC)
            user_id = str(payload["sub"])
            session_id = str(payload["sid"])
        except (KeyError, TypeError, ValueError) as exc:
            raise Unauthenticated() from exc

        now = self._clock.now()
        slack = timedelta(seconds=self._leeway)
        if expires_at <= now - slack:
            raise Unauthenticated()
        if issued_at > now + slack:  # 签发时间在未来：时钟漂移或伪造
            raise Unauthenticated()

        return AccessClaims(
            user_id=user_id,
            session_id=session_id,
            issued_at=issued_at,
            expires_at=expires_at,
        )


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class UuidIdGenerator:
    def new_id(self) -> str:
        return str(uuid.uuid4())
