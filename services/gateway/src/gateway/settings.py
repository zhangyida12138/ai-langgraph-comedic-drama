"""gateway 服务专属配置。

通用项（`APP_ENV` / `LOG_LEVEL` / `DATABASE_URL` / `CORS_ORIGINS`）继承自
`ServiceSettings`，这里只放认证相关项。字段名即环境变量名（大小写不敏感）。

安全默认值原则：
- 所有密钥默认空 → 生产环境缺少密钥时**启动失败**，而不是静默使用弱默认；
- Cookie 的 `Secure` 属性由 `app_env` 决定，本地可关、其余环境强制开。
"""

from __future__ import annotations

from typing import Literal

from cdrama_common import ServiceSettings


class GatewaySettings(ServiceSettings):
    # --- 令牌签名 -------------------------------------------------------------
    # 至少 32 字符的随机串；生成方式见 docs/auth-design.md
    jwt_secret: str | None = None
    jwt_issuer: str = "cdrama-gateway"
    jwt_audience: str = "cdrama-web"

    access_token_ttl_seconds: int = 900  # 15 分钟
    refresh_token_ttl_seconds: int = 604800  # 7 天
    password_reset_ttl_seconds: int = 1800  # 30 分钟

    # --- 口令策略 -------------------------------------------------------------
    password_min_length: int = 10

    # --- 存储 -----------------------------------------------------------------
    # postgres：正常使用；memory：仅本地开发（无数据库时演示前端）
    auth_repository: Literal["postgres", "memory"] = "postgres"
    # 本地 http 调试可关；app_env 非 local 时无论配什么都强制 true
    auth_cookie_secure: bool = False

    # --- 防爆破 ---------------------------------------------------------------
    login_max_failures: int = 5
    login_window_seconds: int = 900
    login_lock_seconds: int = 900
    ip_max_failures: int = 50
    ip_window_seconds: int = 900
    # IP 锁刻意短于账号锁：它只用于拦截分布式喷洒，
    # 设太长会被「刷满阈值把整条 NAT 出口锁死」利用成 DoS
    ip_lock_seconds: int = 300

    # --- 频次 ----------------------------------------------------------------
    register_per_hour: int = 5
    reset_request_per_hour: int = 3
    reset_request_ip_per_hour: int = 10

    # --- 前端地址 -------------------------------------------------------------
    # 重置链接的域名来源，必须是用户浏览器能打开的地址
    public_web_url: str = "http://localhost:5173"

    # 只有确实部署在反向代理之后才打开；否则可被伪造 X-Forwarded-For 绕过 IP 限流
    trust_proxy_headers: bool = False

    # 本地开发用：把找回密码邮件留在内存里，可通过 /_dev/mailbox 取链接
    auth_dev_mailbox: bool = True

    @property
    def effective_cookie_secure(self) -> bool:
        return self.auth_cookie_secure or self.app_env != "local"
