"""录题文档清洗门面：插件后端与底座共用同一份致命问题清单与来源归一。"""

from __future__ import annotations

import re
from typing import Any

from app.core.question_intake import (
    BLOCKING_ISSUES,
    MAX_QUESTION_SOURCES,
    SOURCE_FIELDS,
    STORAGE_YEAR_MAX,
    STORAGE_YEAR_MIN,
    clean_source_entry,
    grade_of,
    intake_document,
    normalize_sources,
    prepare_import_documents,
    with_default_meta,
)

__all__ = [
    "BLOCKING_ISSUES",
    "MAX_QUESTION_SOURCES",
    "SOURCE_FIELDS",
    "STORAGE_YEAR_MAX",
    "STORAGE_YEAR_MIN",
    "clean_source_entry",
    "grade_of",
    "intake_document",
    "normalize_sources",
    "prepare_import_documents",
    "with_default_meta",
]

CHOICE_TYPES = ("single_choice", "multiple_choice", "choice")


def answer_from_storage(value: str | None, question_type: str) -> dict[str, Any] | None:
    """库内答案文本 → 契约答案对象；``NULL`` 返回 None，由调用方省略该字段。"""
    if not value:
        return None
    if question_type in CHOICE_TYPES:
        keys = [item for item in re.split(r"[,\s]+", value) if item]
        return {"kind": "choice", "choice_keys": keys, "final": ",".join(keys)}
    return {"kind": "text", "content": value, "final": value[:2000]}


__all__ = [
    "BLOCKING_ISSUES",
    "CHOICE_TYPES",
    "MAX_QUESTION_SOURCES",
    "SOURCE_FIELDS",
    "STORAGE_YEAR_MAX",
    "STORAGE_YEAR_MIN",
    "answer_from_storage",
    "clean_source_entry",
    "grade_of",
    "intake_document",
    "normalize_sources",
    "prepare_import_documents",
    "with_default_meta",
]
