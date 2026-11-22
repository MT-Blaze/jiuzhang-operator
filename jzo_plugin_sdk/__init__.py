"""九章算子插件公开 SDK。

插件后端（``backend/``）只能从这里、标准库与第三方库取能力；不得 import ``app.*``。
SDK 本身是底座公共门面，可以转出底座实现（写令牌、题目契约、图片解析等）。
"""

from __future__ import annotations

import importlib
from typing import Any

from .context import PluginContext
from .errors import (
    BackendUnavailable,
    BankConflict,
    BankError,
    BankImportError,
    BankNotFound,
    EntryRejected,
)

__all__ = [
    "BackendUnavailable",
    "BankConflict",
    "BankError",
    "BankImportError",
    "BankNotFound",
    "EntryRejected",
    "PluginContext",
    "capabilities",
    "contract",
    "documents",
    "media",
    "naming",
    "questions",
    "require_write_token",
    "state",
]

_LAZY_MODULES = {
    "backends", "capabilities", "config", "content", "contract", "db", "documents",
    "media", "naming", "plugins", "question_contract", "questions", "security", "state",
    "toml_io",
    "wire",
}


def __getattr__(name: str) -> Any:
    """按需转出子模块与底座函数，避免 SDK 顶层把整套 app 拖进插件导入链。"""
    if name in _LAZY_MODULES:
        return importlib.import_module("." + name, __name__)
    if name == "require_write_token":
        return importlib.import_module(".security", __name__).require_write_token
    raise AttributeError(name)
