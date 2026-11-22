"""底座主库连接门面：题目契约仓储与插件共用同一份 SQLite 连接口径。"""

from __future__ import annotations

from app.core.db import connect, database_path, run_statements, transaction

__all__ = ["connect", "database_path", "run_statements", "transaction"]
