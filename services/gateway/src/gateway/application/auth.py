"""认证用例：注册 / 登录 / 刷新 / 登出 / 找回密码 / 重置密码 / 取当前用户。

安全设计要点（每条都在对应函数上有注释，汇总见 docs/auth-design.md）：
1. **防账号枚举**：登录不区分「账号不存在 / 密码错误 / 账号被禁用」；注册与找回
   一律返回 202 且文案一致；账号不存在时也做一次等价耗时的哈希校验。
2. **防爆破**：按（IP + 账号）与纯 IP 双维度计数并锁定，锁定期内连正确口令也拒绝。
3. **令牌**：access 15 分钟、只在内存；refresh 只放 httpOnly Cookie、只存哈希、
   每次刷新轮换、登出与改密全量撤销。
4. **找回**：令牌 32 字节随机、只存哈希、30 分钟、一次性、原子消费、申请新令牌即
   作废旧令牌。
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from dataclasses import dataclass
from datetime import datetime

from gateway.application.services import AuthServices, Repositories
from gateway.domain.audit import AuditEntry
from gateway.domain.errors import (
    InvalidCredentials,
    InvalidEmail,
    ResetTokenInvalid,
    TooManyAttempts,
    Unauthenticated,
    WeakPassword,
)
from gateway.domain.reset import PasswordResetToken
from gateway.domain.session import AuthSession
from gateway.domain.user import User
from gateway.domain.values import Email, PasswordPolicy, hash_token

logger = logging.getLogger(__name__)

REFRESH_TOKEN_BYTES = 48
RESET_TOKEN_BYTES = 32
USER_AGENT_MAX_LENGTH = 256


@dataclass(frozen=True, slots=True)
class LoginResult:
    user: User
    access_token: str
    access_expires_at: datetime
    refresh_token: str


# =============================================================================
# 注册
# =============================================================================


async def register(
    repos: Repositories,
    services: AuthServices,
    *,
    email_raw: str,
    password_raw: str,
    ip: str | None,
    user_agent: str | None,
) -> None:
    """注册。无论邮箱是否已存在，对外表现完全一致（调用方固定回 202）。"""
    now = services.clock.now()
    policy = services.policy

    # 邮箱格式与口令强度可以如实报错：这两项与"账号是否存在"无关，不构成枚举面
    email = Email.parse(email_raw)
    PasswordPolicy(min_length=policy.password_min_length).enforce(password_raw, email)

    hits = await repos.throttle.hit(_ip_key("register", ip), now, policy.register_window)
    if hits > policy.register_per_window:
        raise TooManyAttempts(int(policy.register_window.total_seconds()))

    existing = await repos.users.by_email(email)
    if existing is not None:
        await _audit(
            repos,
            now,
            action="auth.register",
            result="duplicate",
            ip=ip,
            user_agent=user_agent,
            target_type="user",
            target_id=existing.id,
        )
        # 不告诉调用方"已注册"：改为给邮箱主人发提示信，正常用户可忽略
        await _send_mail(
            services,
            email,
            "有人尝试用你的邮箱注册",
            "如果不是你本人操作，忽略本邮件即可；你的账号与密码未发生任何变化。",
        )
        # 等价耗时：账号已存在时也要付一次哈希成本，
        # 否则响应快慢会泄露“这个邮箱是否已注册”
        await asyncio.to_thread(services.hasher.hash, password_raw)
        return

    password_hash = await asyncio.to_thread(services.hasher.hash, password_raw)
    user = User(
        id=services.ids.new_id(),
        email=email,
        password_hash=password_hash,
        created_at=now,
    )
    await repos.users.add(user)
    await _audit(
        repos,
        now,
        action="auth.register",
        result="success",
        actor_user_id=user.id,
        ip=ip,
        user_agent=user_agent,
        target_type="user",
        target_id=user.id,
    )
    await _send_mail(
        services,
        email,
        "欢迎使用漫剧生成平台",
        "账号已创建，可以直接登录。若这不是你本人操作，请立即通过「忘记密码」重置。",
    )


# =============================================================================
# 登录
# =============================================================================


async def login(
    repos: Repositories,
    services: AuthServices,
    *,
    email_raw: str,
    password_raw: str,
    ip: str | None,
    user_agent: str | None,
) -> LoginResult:
    now = services.clock.now()

    pair_key = _pair_key(ip, email_raw)
    ip_key = _ip_key("login", ip)

    retry_after = await _locked_seconds(repos, pair_key, now)
    if retry_after == 0:
        retry_after = await _locked_seconds(repos, ip_key, now)
    if retry_after > 0:
        # 锁定期内也做一次等价校验，避免用"响应快"判断账号是否存在
        await _burn_hash_time(services)
        raise TooManyAttempts(retry_after)

    try:
        email: Email | None = Email.parse(email_raw)
    except InvalidEmail:
        email = None

    user = await repos.users.by_email(email) if email is not None else None

    if user is None or not user.is_active():
        await _burn_hash_time(services)
        await _record_failure(repos, services, pair_key, ip_key, now)
        raise InvalidCredentials()

    verified = await asyncio.to_thread(services.hasher.verify, password_raw, user.password_hash)
    if not verified:
        await _record_failure(repos, services, pair_key, ip_key, now)
        raise InvalidCredentials()

    # 成功：清计数 → 必要时升级哈希参数 → 记录登录 → 建会话
    await repos.throttle.clear(pair_key)
    if services.hasher.needs_rehash(user.password_hash):
        user.replace_hash(await asyncio.to_thread(services.hasher.hash, password_raw))
    user.record_login(now)
    await repos.users.update(user)

    refresh_raw, session = _new_session(services, user.id, now, ip, user_agent)
    await repos.sessions.add(session)
    access_token, access_expires_at = services.tokens.issue(user.id, session.id, now)

    await _audit(
        repos,
        now,
        action="auth.login",
        result="success",
        actor_user_id=user.id,
        ip=ip,
        user_agent=user_agent,
        target_type="user",
        target_id=user.id,
    )
    return LoginResult(
        user=user,
        access_token=access_token,
        access_expires_at=access_expires_at,
        refresh_token=refresh_raw,
    )


# =============================================================================
# 刷新 / 登出
# =============================================================================


async def refresh_session(
    repos: Repositories,
    services: AuthServices,
    *,
    refresh_raw: str | None,
    ip: str | None,
    user_agent: str | None,
) -> LoginResult:
    now = services.clock.now()
    if not refresh_raw:
        raise Unauthenticated()

    session = await repos.sessions.by_refresh_hash(hash_token(refresh_raw))
    if session is None:
        raise Unauthenticated()

    if session.revoked_at is not None:
        # 已轮换过的 refresh 又被拿来用：视为 cookie 泄露后的重放，
        # 撤销该用户全部会话（真正持钥的人会一起下线，重放者也拿不到新 token）。
        await repos.sessions.revoke_all_for_user(session.user_id, now)
        await _audit(
            repos,
            now,
            action="auth.refresh_reuse",
            result="failure",
            actor_user_id=session.user_id,
            ip=ip,
            user_agent=user_agent,
            target_type="session",
            target_id=session.id,
        )
        raise Unauthenticated()

    if not session.is_usable(now):
        raise Unauthenticated()

    user = await repos.users.by_id(session.user_id)
    if user is None or not user.is_active():
        await repos.sessions.revoke(session.id, now)
        raise Unauthenticated()

    # 轮换：旧 refresh 立刻失效，被窃取的旧 cookie 无法二次使用。
    # revoke 返回 False = 并发刷新同一令牌时慢了一步，同样按重放处理。
    if not await repos.sessions.revoke(session.id, now):
        await repos.sessions.revoke_all_for_user(session.user_id, now)
        await _audit(
            repos,
            now,
            action="auth.refresh_reuse",
            result="failure",
            actor_user_id=session.user_id,
            ip=ip,
            user_agent=user_agent,
            target_type="session",
            target_id=session.id,
        )
        raise Unauthenticated()

    refresh_new, session_new = _new_session(services, user.id, now, ip, user_agent)
    await repos.sessions.add(session_new)
    access_token, access_expires_at = services.tokens.issue(user.id, session_new.id, now)

    return LoginResult(
        user=user,
        access_token=access_token,
        access_expires_at=access_expires_at,
        refresh_token=refresh_new,
    )


async def logout(repos: Repositories, services: AuthServices, *, refresh_raw: str | None) -> None:
    """幂等：没有 cookie、令牌不存在、已撤销都返回成功。"""
    if not refresh_raw:
        return
    now = services.clock.now()
    session = await repos.sessions.by_refresh_hash(hash_token(refresh_raw))
    if session is None:
        return
    await repos.sessions.revoke(session.id, now)
    await _audit(
        repos,
        now,
        action="auth.logout",
        result="success",
        actor_user_id=session.user_id,
        ip=session.ip,
        user_agent=session.user_agent,
        target_type="session",
        target_id=session.id,
    )


# =============================================================================
# 找回密码
# =============================================================================


async def request_password_reset(
    repos: Repositories,
    services: AuthServices,
    *,
    email_raw: str,
    ip: str | None,
) -> None:
    """申请重置链接。**任何情况都静默返回**：账号存在与否、是否超频，对外无差别。"""
    now = services.clock.now()
    policy = services.policy

    ip_hits = await repos.throttle.hit(
        _ip_key("reset-request", ip), now, policy.reset_request_window
    )
    email_hits = await repos.throttle.hit(
        _email_key("reset-request", email_raw), now, policy.reset_request_window
    )
    if ip_hits > policy.reset_request_ip_per_window:
        logger.warning("找回密码申请超过 IP 限额，已静默忽略")
        return
    if email_hits > policy.reset_request_per_window:
        logger.warning("找回密码申请超过账号限额，已静默忽略")
        return

    try:
        email = Email.parse(email_raw)
    except InvalidEmail:
        return

    user = await repos.users.by_email(email)
    if user is None or not user.is_active():
        return

    # 申请新令牌即作废该用户所有旧令牌，缩小旧链接的可用窗口
    await repos.resets.invalidate_for_user(user.id, now)

    token_raw = secrets.token_urlsafe(RESET_TOKEN_BYTES)
    token = PasswordResetToken(
        id=services.ids.new_id(),
        user_id=user.id,
        token_hash=hash_token(token_raw),
        created_at=now,
        expires_at=now + policy.reset_ttl,
        requested_ip=ip,
    )
    await repos.resets.add(token)

    link = f"{policy.public_web_url.rstrip('/')}{policy.reset_path}?token={token_raw}"
    minutes = int(policy.reset_ttl.total_seconds() // 60)
    await _send_mail(
        services,
        email,
        "重置你的漫剧平台密码",
        f"点击下面的链接设置新密码（{minutes} 分钟内有效，仅可使用一次）：\n{link}\n\n"
        "如果不是你本人操作，忽略本邮件即可，密码不会被修改。",
    )
    await _audit(
        repos,
        now,
        action="auth.password_reset_request",
        result="success",
        actor_user_id=user.id,
        ip=ip,
        target_type="user",
        target_id=user.id,
    )


async def reset_password(
    repos: Repositories,
    services: AuthServices,
    *,
    token_raw: str,
    new_password: str,
    ip: str | None,
) -> None:
    now = services.clock.now()

    if not token_raw:
        raise ResetTokenInvalid()
    token = await repos.resets.by_hash(hash_token(token_raw))
    if token is None or not token.is_usable(now):
        raise ResetTokenInvalid()

    user = await repos.users.by_id(token.user_id)
    if user is None:
        raise ResetTokenInvalid()

    PasswordPolicy(min_length=services.policy.password_min_length).enforce(new_password, user.email)

    if await asyncio.to_thread(services.hasher.verify, new_password, user.password_hash):
        raise WeakPassword("新密码不能与当前密码相同")

    # 原子消费：并发两个请求只有第一个成功，杜绝同链接双改
    if not await repos.resets.consume(token.id, now):
        raise ResetTokenInvalid()

    new_hash = await asyncio.to_thread(services.hasher.hash, new_password)
    user.change_password(new_hash, now)
    await repos.users.update(user)

    # 改密即撤销全部会话与剩余重置令牌
    await repos.sessions.revoke_all_for_user(user.id, now)
    await repos.resets.invalidate_for_user(user.id, now)

    await _audit(
        repos,
        now,
        action="auth.password_reset",
        result="success",
        actor_user_id=user.id,
        ip=ip,
        target_type="user",
        target_id=user.id,
    )


# =============================================================================
# 当前用户
# =============================================================================


async def authenticate(
    repos: Repositories, services: AuthServices, *, access_token: str | None
) -> User:
    if not access_token:
        raise Unauthenticated()

    claims = services.tokens.verify(access_token)

    session = await repos.sessions.by_id(claims.session_id)
    if session is None or session.revoked_at is not None or session.user_id != claims.user_id:
        raise Unauthenticated()

    user = await repos.users.by_id(claims.user_id)
    if user is None or not user.is_active():
        raise Unauthenticated()
    if user.invalidates_token_issued_at(claims.issued_at):
        raise Unauthenticated()
    return user


# =============================================================================
# 内部工具
# =============================================================================


def _new_session(
    services: AuthServices,
    user_id: str,
    now: datetime,
    ip: str | None,
    user_agent: str | None,
) -> tuple[str, AuthSession]:
    token_raw = secrets.token_urlsafe(REFRESH_TOKEN_BYTES)
    session = AuthSession(
        id=services.ids.new_id(),
        user_id=user_id,
        refresh_hash=hash_token(token_raw),
        issued_at=now,
        expires_at=now + services.policy.refresh_ttl,
        ip=ip,
        user_agent=(user_agent or "")[:USER_AGENT_MAX_LENGTH] or None,
    )
    return token_raw, session


async def _locked_seconds(repos: Repositories, key: str, now: datetime) -> int:
    until = await repos.throttle.locked_until(key)
    if until is None or until <= now:
        return 0
    return max(1, int((until - now).total_seconds()))


async def _record_failure(
    repos: Repositories,
    services: AuthServices,
    pair_key: str,
    ip_key: str,
    now: datetime,
) -> None:
    policy = services.policy
    pair_hits = await repos.throttle.hit(pair_key, now, policy.login_window)
    if pair_hits >= policy.login_max_failures:
        await repos.throttle.lock(pair_key, now + policy.login_lock)
    ip_hits = await repos.throttle.hit(ip_key, now, policy.ip_window)
    if ip_hits >= policy.ip_max_failures:
        await repos.throttle.lock(ip_key, now + policy.ip_lock)


async def _burn_hash_time(services: AuthServices) -> None:
    await asyncio.to_thread(
        services.hasher.verify, "timing-equalisation-probe", services.dummy_hash
    )


def _pair_key(ip: str | None, email_raw: str | None) -> str:
    material = f"{(ip or '-').strip()}|{(email_raw or '').strip().casefold()}"
    return "pw:" + hash_token(material)[:40]


def _ip_key(scope: str, ip: str | None) -> str:
    return f"{scope}-ip:" + hash_token((ip or "-").strip())[:40]


def _email_key(scope: str, email_raw: str | None) -> str:
    return f"{scope}-email:" + hash_token((email_raw or "").strip().casefold())[:40]


async def _send_mail(services: AuthServices, to: Email, subject: str, text: str) -> None:
    """发信失败不影响主流程（也不能影响：失败会变成可观测的枚举信号）。"""
    try:
        await services.mailer.send(to, subject, text)
    except Exception:
        logger.exception("发送邮件失败，已忽略：%s", subject)


async def _audit(
    repos: Repositories,
    now: datetime,
    *,
    action: str,
    result: str,
    actor_user_id: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
) -> None:
    """审计写失败只记日志：安全事件留痕重要，但不该让登录因此失败。"""
    try:
        await repos.audit.add(
            AuditEntry(
                action=action,
                result=result,
                occurred_at=now,
                actor_user_id=actor_user_id,
                target_type=target_type,
                target_id=target_id,
                ip=ip,
                user_agent=(user_agent or "")[:USER_AGENT_MAX_LENGTH] or None,
            )
        )
    except Exception:
        logger.exception("写审计日志失败：action=%s", action)
