from __future__ import annotations
from typing import Any
from app.core.content import tikz_render as _impl
def __getattr__(name: str) -> Any:
    return getattr(_impl, name)
