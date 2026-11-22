"""TOML 读写门面：插件不碰底座私有实现，只复用公开读写语义。"""

from __future__ import annotations

from app.core.toml_io import TomlEncodeError, dumps, load, loads, write

__all__ = ["TomlEncodeError", "dumps", "load", "loads", "write"]
