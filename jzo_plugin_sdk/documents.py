"""录题文档清洗门面：插件后端与底座共用同一份致命问题清单与来源归一。"""

from __future__ import annotations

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
