from __future__ import annotations
from typing import Any
from app.core.plugins.backend import client as _impl
def require(capability: str) -> Any:
    return _impl.require(capability)
def call(capability: str, method: str, *args: Any, **kwargs: Any) -> Any:
    return _impl.call(capability, method, *args, **kwargs)
__all__ = ["call", "require"]
