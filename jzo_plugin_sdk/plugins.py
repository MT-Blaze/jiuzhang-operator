"""插件清单门面：插件只能读宿主公开的已装清单，不碰装载器内部。"""

from __future__ import annotations

from typing import Any

from app.core.plugins import registry as _impl


def discover_plugins() -> dict[str, Any]:
    return _impl.discover_plugins()


__all__ = ["discover_plugins"]
