"""认证策略参数：全部来自配置，用例只读不写。

把这些值集中在一处，是为了让「多少分钟过期、几次锁定」这类安全参数可审计、
可在一个地方调参，而不是散落在各用例里的魔法数字。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta


@dataclass(frozen=True, slots=True)
class AuthPolicy:
    access_ttl: timedelta = timedelta(minutes=15)
    refresh_ttl: timedelta = timedelta(days=7)
    reset_ttl: timedelta = timedelta(minutes=30)

    password_min_length: int = 10

    # 登录防爆破：成对（IP+账号）与纯 IP 双维度
    login_max_failures: int = 5
    login_window: timedelta = timedelta(minutes=15)
    login_lock: timedelta = timedelta(minutes=15)
    ip_max_failures: int = 50
    ip_window: timedelta = timedelta(minutes=15)
    # IP 维度的锁定故意短于账号维度：账号锁是防定向爆破，IP 锁只是防分布式喷洒；
    # 设太长会被“匿名刷 50 次把整条 NAT 出口锁死”利用成 DoS。
    ip_lock: timedelta = timedelta(minutes=5)

    # 注册与找回的频次上限（按窗口内次数计）
    register_per_window: int = 5
    register_window: timedelta = timedelta(hours=1)
    reset_request_per_window: int = 3
    reset_request_window: timedelta = timedelta(hours=1)
    reset_request_ip_per_window: int = 10

    public_web_url: str = "http://localhost:5173"
    reset_path: str = "/reset-password"

    cookie_name: str = field(default="cdrama_refresh")
    cookie_path: str = field(default="/api/v1/auth")
