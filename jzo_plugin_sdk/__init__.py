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
    EntryRejected, )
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
    "state", ]
_LAZY_MODULES = {
    "backends", "capabilities", "config", "content", "contract", "db", "documents",
    "media", "naming", "plugins", "question_contract", "questions", "security", "state",
    "toml_io",
    "wire", }
def __getattr__(name: str) -> Any:
    if name in _LAZY_MODULES:
        return importlib.import_module("." + name, __name__)
    if name == "require_write_token":
        return importlib.import_module(".security", __name__).require_write_token
    raise AttributeError(name)
