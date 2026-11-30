"""``app.core.content.question_text`` 的插件门面：识别回填清洗与底座同一份。"""

from __future__ import annotations

from typing import Any

from app.core.content import question_text as _impl


def __getattr__(name: str) -> Any:
    return getattr(_impl, name)
