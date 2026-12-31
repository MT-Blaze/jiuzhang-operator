from __future__ import annotations
from typing import Any
from app.core.content import unit_lexicon as _impl
def __getattr__(name: str) -> Any:
    return getattr(_impl, name)
