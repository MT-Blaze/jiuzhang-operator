from __future__ import annotations
from typing import Any
from app.core.content import question_images as _impl
def __getattr__(name: str) -> Any:
    return getattr(_impl, name)
