from __future__ import annotations
from typing import Any
from app.core import question_contract as _impl
def __getattr__(name: str) -> Any:
    return getattr(_impl, name)
__all__ = ["validate"]
