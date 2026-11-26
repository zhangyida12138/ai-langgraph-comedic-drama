"""邮件适配器。

当前没有 SMTP 配置，因此默认只写结构化日志（**收件人脱敏、正文不落日志**）。
本地开发额外保留一份内存信箱，便于在没有邮件服务时走通找回密码链路：
`GET /api/v1/auth/_dev/mailbox`（仅 `APP_ENV=local` 时注册）。

接真实邮件服务时只需新增一个实现 `Mailer` 的类并在 container 里替换。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from gateway.domain.values import Email

logger = logging.getLogger(__name__)

DEV_MAILBOX_LIMIT: Final = 20


@dataclass(frozen=True, slots=True)
class DevMail:
    to: str
    subject: str
    text: str
    created_at: datetime


class DevMailbox:
    """仅本地开发使用：进程内保留最近若干封邮件（含重置链接）。"""

    def __init__(self, limit: int = DEV_MAILBOX_LIMIT) -> None:
        self._limit = limit
        self._mails: list[DevMail] = []

    def add(self, mail: DevMail) -> None:
        self._mails.append(mail)
        if len(self._mails) > self._limit:
            del self._mails[: len(self._mails) - self._limit]

    def latest_for(self, address: str) -> DevMail | None:
        target = address.strip().casefold()
        for mail in reversed(self._mails):
            if mail.to == target:
                return mail
        return None

    def clear(self) -> None:
        self._mails.clear()


class LogMailer:
    """写日志的邮件实现：生产必须替换为真实 SMTP / 邮件 API。"""

    def __init__(self, mailbox: DevMailbox | None = None) -> None:
        self._mailbox = mailbox

    async def send(self, to: Email, subject: str, text: str) -> None:
        logger.info(
            "mail queued subject=%s to=%s length=%d",
            subject,
            to.masked(),
            len(text),
        )
        if self._mailbox is not None:
            self._mailbox.add(
                DevMail(to=to.value, subject=subject, text=text, created_at=datetime.now(UTC))
            )
