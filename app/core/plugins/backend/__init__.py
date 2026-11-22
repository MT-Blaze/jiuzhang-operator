"""通用后端插件运行时：本地受信代码，不是沙箱。"""

from __future__ import annotations

from .context import PluginContext
from .errors import BackendUnavailable, BackendLoadError, EntryRejected
from .loader import BackendRuntime, load_backends

__all__ = [
    "BackendLoadError",
    "BackendRuntime",
    "BackendUnavailable",
    "EntryRejected",
    "PluginContext",
    "load_backends",
]
