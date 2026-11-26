"""application 层：用例编排。

只依赖 domain（实体 / 值对象 / 仓储 Protocol）与本层声明的 Port，
不知道 HTTP、不知道 SQL、不知道邮件供应商。
"""

from __future__ import annotations

__all__ = ["auth", "policy", "ports", "services"]
