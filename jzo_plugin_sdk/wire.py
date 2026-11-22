"""对外 JSON 边界门面：插件复用底座那份唯一 JSON 出口。"""

from __future__ import annotations

from app.core.wire import JSONDecodeError, dumps, loads, read, read_object

__all__ = ["JSONDecodeError", "dumps", "loads", "read", "read_object"]
