"""``app.core.content.math_terms`` 的插件门面：实现与底座同一份。"""

from __future__ import annotations

from typing import Any

from app.core.content import math_terms as _impl


def __getattr__(name: str) -> Any:
    return getattr(_impl, name)
