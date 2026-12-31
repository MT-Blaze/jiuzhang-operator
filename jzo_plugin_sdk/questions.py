from __future__ import annotations
import copy
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable
from app.core import question_contract
from jzo_plugin_sdk.contract import normalize_contract_version, normalize_difficulty
LOCAL_TZ = timezone(timedelta(hours=8))
MAX_PAGE_SIZE = 100
class QuestionError(Exception):
    """题目读写的基类错误。"""
class QuestionNotFound(QuestionError):
    pass
class QuestionConflict(QuestionError):
    pass
class QuestionValidationError(QuestionError):
    def __init__(self, errors: Iterable[str]) -> None:
        self.errors = list(errors)
        super().__init__("题目不符合 Schema")
def now_iso() -> str:
    return datetime.now(LOCAL_TZ).isoformat(timespec="seconds")
def validate_question(document: dict[str, Any]) -> None:
    try:
        question_contract.validate(document)
    except question_contract.ContractError as exc:
        raise QuestionValidationError(exc.errors) from exc
def _new_id() -> str:
    return "q_" + secrets.token_hex(12)
def prepare_new_question(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise QuestionValidationError(["(root): 请求体必须是 JSON 对象"])
    document = copy.deepcopy(payload)
    document["schema_version"] = normalize_contract_version(document.get("schema_version"))
    if "difficulty" in document:
        document["difficulty"] = normalize_difficulty(document["difficulty"])
    if not document.get("id"):
        document["id"] = _new_id()
    meta = document.get("meta")
    if meta is None:
        meta = {}
    if not isinstance(meta, dict):
        raise QuestionValidationError(["meta: 必须是对象"])
    timestamp = now_iso()
    meta["created_at"] = timestamp
    meta["updated_at"] = timestamp
    meta["revision"] = 1
    meta.setdefault("status", "draft")
    document["meta"] = meta
    return document
__all__ = [
    "MAX_PAGE_SIZE",
    "QuestionConflict",
    "QuestionError",
    "QuestionNotFound",
    "QuestionValidationError",
    "now_iso",
    "prepare_new_question",
    "validate_question", ]
