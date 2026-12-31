from __future__ import annotations
from jzo_plugin_sdk import BackendUnavailable, EntryRejected
class BackendLoadError(RuntimeError):
    """插件后端在 AST 扫描、装载或工厂调用阶段失败。"""
__all__ = ["BackendLoadError", "BackendUnavailable", "EntryRejected"]
