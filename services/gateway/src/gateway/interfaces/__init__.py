"""interfaces 层：把用例暴露成 HTTP。

本层只做协议转换：解析请求 → 调用例 → 拼响应；不写业务规则、不碰 SQL。
"""

from __future__ import annotations

__all__ = ["http"]
