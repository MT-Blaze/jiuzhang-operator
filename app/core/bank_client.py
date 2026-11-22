"""题库能力的宿主门面：把旧题库服务的调用口径转给插件引擎。

底座不再自带题库存储：所有题目读写、统计、大纲、导入导出都经
``backend_client.call("bank.provider", …)`` 落到当前活跃题库插件。
本模块只保留调用形状、错误类型与几个纯常量，不碰任何数据库文件。
"""

from __future__ import annotations

import re
from datetime import timedelta, timezone
from typing import Any, Iterable

from jzo_plugin_sdk.dedupe_ext import EXT_GRADE_KEY, EXT_IMAGES_KEY, extensions_to_object  # noqa: F401
from jzo_plugin_sdk.documents import SOURCE_FIELDS
from jzo_plugin_sdk.errors import (
    BackendUnavailable,
    BankConflict,
    BankError,
    BankImportError,
    BankNotFound,
)
from jzo_plugin_sdk.questions import QuestionValidationError  # noqa: F401

from app.core import bank_provider
from app.core.plugins.backend import client as backend_client

LOCAL_TZ = timezone(timedelta(hours=8))
MAX_PAGE_SIZE = 100
TEXTBOOK_ID_RE = re.compile(r"^tb_[0-9a-f]{8}$")
CHOICE_TYPES = ("single_choice", "multiple_choice", "choice")


class BankUnavailable(BankError):
    """活跃题库插件不可用（未装、未启用、加载/启动失败）。路由映射 503。"""


def _active(plugin_id: str | None = None) -> str:
    active = str(bank_provider.resolve().get("plugin_id") or "")
    if plugin_id and active and str(plugin_id) != active:
        raise BankNotFound(f"题库 {plugin_id} 不是当前活跃题库")
    return active


def _call(plugin_id: str | None, method: str, *args: Any, **kwargs: Any) -> Any:
    _active(plugin_id)
    try:
        return backend_client.call("bank.provider", method, *args, **kwargs)
    except BackendUnavailable as exc:
        raise BankUnavailable(str(exc)) from exc


def ensure_bank(plugin_id: str) -> dict[str, Any]:
    return _call(plugin_id, "ensure_bank")


def textbooks(plugin_id: str) -> list[dict[str, Any]]:
    return _call(plugin_id, "textbooks")


def textbook_id_for(plugin_id: str, legacy_id: str) -> int | None:
    return _call(plugin_id, "textbook_id_for", legacy_id)


def topics(plugin_id: str, *, parent_id: str = "", search: str = "",
           textbook_id: str = "") -> list[dict[str, Any]]:
    return _call(plugin_id, "topics", parent_id=parent_id, search=search,
                 textbook_id=textbook_id)


def topic_notes(plugin_id: str, topic_id: str) -> dict[str, Any]:
    return _call(plugin_id, "topic_notes", topic_id)


def list_questions(
    plugin_id: str,
    *,
    grade: str = "",
    difficulty: str = "",
    question_type: str = "",
    chapter: str = "",
    textbook: str = "",
    topic: str = "",
    search: str = "",
    flag: str = "",
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict[str, Any]], int]:
    return _call(
        plugin_id, "list_questions",
        grade=grade, difficulty=difficulty, question_type=question_type,
        chapter=chapter, textbook=textbook, topic=topic, search=search,
        flag=flag, page=page, page_size=page_size,
    )


def random_question(plugin_id: str, **filters: Any) -> dict[str, Any] | None:
    return _call(plugin_id, "random_question", **filters)


def stats(plugin_id: str) -> dict[str, Any]:
    return _call(plugin_id, "stats")


def metadata(plugin_id: str) -> dict[str, Any]:
    return _call(plugin_id, "metadata")


def dashboard_stats(plugin_id: str) -> dict[str, Any]:
    return _call(plugin_id, "dashboard_stats")


def daily_counts(plugin_id: str, days: int = 365) -> list[dict[str, Any]]:
    return _call(plugin_id, "daily_counts", days)


def review_summary(plugin_id: str) -> dict[str, Any]:
    return _call(plugin_id, "review_summary")


def create_question(plugin_id: str, document: Any, *, sources: Any = None) -> dict[str, Any]:
    return _call(plugin_id, "create_question", document, sources=sources)


def update_question(plugin_id: str, question_id: str, patch: Any, *,
                    sources: Any = None) -> dict[str, Any]:
    return _call(plugin_id, "update_question", question_id, patch, sources=sources)


def delete_question(plugin_id: str, question_id: str) -> dict[str, Any]:
    return _call(plugin_id, "delete_question", question_id)


def get_question(plugin_id: str, question_id: str) -> dict[str, Any]:
    return _call(plugin_id, "get_question", question_id)


def get_many(plugin_id: str, ids: Iterable[str]) -> list[dict[str, Any]]:
    return _call(plugin_id, "get_many", list(ids))


def question_sources(plugin_id: str, question_id: str) -> dict[str, Any]:
    return _call(plugin_id, "question_sources", question_id)


def export_documents(plugin_id: str) -> list[dict[str, Any]]:
    return _call(plugin_id, "export_documents")


def import_questions(plugin_id: str, documents: Iterable[Any], *,
                     mode: str = "upsert") -> dict[str, Any]:
    return _call(plugin_id, "import_questions", list(documents), mode=mode)


def upsert_school(plugin_id: str, school: dict[str, Any], region: str = "") -> dict[str, Any]:
    return _call(plugin_id, "upsert_school", school, region)


def duplicate_groups(plugin_id: str) -> dict[str, Any]:
    return _call(plugin_id, "duplicate_groups")


def merge_questions(plugin_id: str, primary_id: Any, copy_ids: Any) -> dict[str, Any]:
    return _call(plugin_id, "merge_questions", primary_id, copy_ids)


def bank_rows_snapshot(plugin_id: str) -> list[Any]:
    return _call(plugin_id, "bank_rows_snapshot")


def bank_rows_for_candidates(plugin_id: str) -> list[Any]:
    return _call(plugin_id, "bank_rows_for_candidates")


def answer_from_storage(value: str | None, question_type: str) -> dict[str, Any] | None:
    """库内答案文本 → 契约答案对象；``NULL`` 返回 None，由调用方省略该字段。"""
    if not value:
        return None
    if question_type in CHOICE_TYPES:
        keys = [item for item in re.split(r"[,\s]+", value) if item]
        return {"kind": "choice", "choice_keys": keys, "final": ",".join(keys)}
    return {"kind": "text", "content": value, "final": value[:2000]}


EXT_NAMES = (EXT_GRADE_KEY, EXT_IMAGES_KEY)

__all__ = [
    "BankConflict",
    "BankError",
    "BankImportError",
    "BankNotFound",
    "BankUnavailable",
    "CHOICE_TYPES",
    "EXT_GRADE_KEY",
    "EXT_IMAGES_KEY",
    "LOCAL_TZ",
    "MAX_PAGE_SIZE",
    "QuestionValidationError",
    "SOURCE_FIELDS",
    "TEXTBOOK_ID_RE",
    "answer_from_storage",
    "bank_rows_for_candidates",
    "bank_rows_snapshot",
    "create_question",
    "daily_counts",
    "dashboard_stats",
    "delete_question",
    "duplicate_groups",
    "ensure_bank",
    "export_documents",
    "extensions_to_object",
    "get_many",
    "get_question",
    "import_questions",
    "list_questions",
    "merge_questions",
    "metadata",
    "question_sources",
    "random_question",
    "review_summary",
    "stats",
    "textbook_id_for",
    "textbooks",
    "topic_notes",
    "topics",
    "update_question",
    "upsert_school",
]
