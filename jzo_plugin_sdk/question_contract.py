"""题目契约门面：``question_contract`` 的校验与 dataclass 原样转出。"""

from __future__ import annotations

from typing import Any

from app.core import question_contract as _impl


def __getattr__(name: str) -> Any:
    return getattr(_impl, name)


__all__ = ["validate"]
