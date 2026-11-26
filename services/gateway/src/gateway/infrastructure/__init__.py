"""infrastructure 层：外部设施的具体实现。

只被 main.py / container.py 装配时 import；domain 与 application 不得反向依赖本包。
"""

from __future__ import annotations

__all__ = ["mailer", "persistence", "security"]
