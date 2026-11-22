"""写令牌门面：插件路由直接复用它做 FastAPI 依赖。"""

from __future__ import annotations

from app.core.security import HEADER_NAME, require_write_token

__all__ = ["HEADER_NAME", "require_write_token"]
