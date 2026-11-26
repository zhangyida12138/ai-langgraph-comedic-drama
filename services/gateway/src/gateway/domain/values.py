"""领域值对象：邮箱、口令策略、令牌哈希。

设计依据（NIST SP 800-63B）：
- 口令**不强制**大小写/数字/符号组合，改为「最小长度 + 黑名单 + 禁含账号信息」；
- 上限 128 字符用于防止超长输入把 argon2 变成 CPU 放大攻击（DoS）；
- 邮箱一律 casefold 后存储，避免 `A@x.com` 与 `a@x.com` 注册出两个账号。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from gateway.domain.errors import InvalidEmail, WeakPassword

MAX_EMAIL_LENGTH = 254
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 128

# 只做结构校验，真实可达性必须靠发信验证，不能靠正则
_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252})\.[A-Za-z]{2,63}$")

# 最典型的一批弱口令。生产应替换为更大的外部字典（如 HaveIBeenPwned k-anonymity 查询）。
_COMMON_PASSWORDS = frozenset(
    {
        "1234567890",
        "12345678910",
        "password123",
        "password1234",
        "qwertyuiop",
        "qwerty12345",
        "1qaz2wsx3edc",
        "abcd123456",
        "admin12345",
        "iloveyou123",
        "woaini1314",
        "a1234567890",
        "p@ssw0rd1234",
        "changeme123",
    }
)


@dataclass(frozen=True, slots=True)
class Email:
    """规范化后的邮箱。构造请用 `Email.parse`，不要直接 `Email(...)`。"""

    value: str

    @classmethod
    def parse(cls, raw: object) -> Email:
        if not isinstance(raw, str):
            raise InvalidEmail("邮箱格式不正确")
        candidate = raw.strip().casefold()
        if (
            not candidate
            or len(candidate) > MAX_EMAIL_LENGTH
            or ".." in candidate
            or not _EMAIL_RE.match(candidate)
        ):
            raise InvalidEmail("邮箱格式不正确")
        return cls(candidate)

    @property
    def local_part(self) -> str:
        return self.value.split("@", 1)[0]

    def masked(self) -> str:
        """日志脱敏：`ab***@example.com`。审计日志与错误上报只能用它。"""
        local, _, domain = self.value.partition("@")
        keep = local[:2] if len(local) > 2 else local[:1]
        return f"{keep}***@{domain}"

    def __str__(self) -> str:
        return self.value


def hash_token(raw: str) -> str:
    """令牌只存哈希：库被读走也无法直接冒用。使用 SHA-256 而非 argon2，
    因为令牌本身是 256 位随机串，不存在字典攻击面，且需要按哈希建唯一索引。"""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class PasswordPolicy:
    min_length: int = MIN_PASSWORD_LENGTH
    max_length: int = MAX_PASSWORD_LENGTH

    def violations(self, password: str, email: Email | None = None) -> list[str]:
        """返回全部不满足项（供前端一次性提示），空列表表示通过。"""
        problems: list[str] = []
        if len(password) < self.min_length:
            problems.append(f"长度至少 {self.min_length} 位")
        if len(password) > self.max_length:
            problems.append(f"长度不超过 {self.max_length} 位")
        if password and password.strip() != password:
            problems.append("首尾不能是空格")
        if len(password) > 1 and len(set(password)) == 1:
            problems.append("不能是同一个字符重复")
        if password.casefold() in _COMMON_PASSWORDS:
            problems.append("不能使用常见弱口令")
        if email is not None and len(email.local_part) >= 3:
            if email.local_part in password.casefold():
                problems.append("不能包含邮箱前缀")
        return problems

    def enforce(self, password: str, email: Email | None = None) -> None:
        problems = self.violations(password, email)
        if problems:
            raise WeakPassword("口令强度不足", details=problems)
