"""底座内部调用插件能力的极薄客户端；没有 provider 时明确报错，绝不返回假数据。"""

from __future__ import annotations

from typing import Any

from . import services
from .errors import BackendUnavailable


def require(capability: str) -> Any:
    found = services.provider(capability)
    if found is None:
        raise BackendUnavailable(
            f"没有可用的「{capability}」后端：插件未安装、未启用、加载失败或启动失败。"
        )
    return found[1]


def call(capability: str, method: str, *args: Any, **kwargs: Any) -> Any:
    service = require(capability)
    target = getattr(service, method, None)
    if not callable(target):
        raise BackendUnavailable(
            f"「{capability}」后端没有实现 {method}()。"
        )
    return target(*args, **kwargs)


__all__ = ["call", "require"]
