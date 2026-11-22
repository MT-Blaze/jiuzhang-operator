"""后端运行时异常：公共异常来自 SDK，加载异常只属于底座。"""

from __future__ import annotations

from jzo_plugin_sdk import BackendUnavailable, EntryRejected


class BackendLoadError(RuntimeError):
    """插件后端在 AST 扫描、装载或工厂调用阶段失败。"""


__all__ = ["BackendLoadError", "BackendUnavailable", "EntryRejected"]
