from __future__ import annotations
from typing import Any
from app.core.content import latex_style_dict as _impl
def __getattr__(name: str) -> Any:
    return getattr(_impl, name)
