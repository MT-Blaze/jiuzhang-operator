from __future__ import annotations
import re
from typing import Any, Iterable
from app.core.question_contract import ContractError, normalize_document
from jzo_plugin_sdk.content import question_parser
from jzo_plugin_sdk.contract import (
    CONTRACT_VERSION,
    DIFFICULTY_LEVELS,
    LEGACY_SCHEMA_VERSIONS,
    normalize_contract_version,
    normalize_difficulty, )
from jzo_plugin_sdk.dedupe_ext import extension_entry
from jzo_plugin_sdk.questions import QuestionValidationError, now_iso, validate_question
BLOCKING_ISSUES = frozenset({
    "empty_stem",
    "unbalanced_math",
    "unbalanced_braces",
    "unbalanced_left_right",
    "unmatched_environment",
    "remote_asset",
    "stray_html",
    "stray_html_answer",
    "solution_unbalanced_math",
    "solution_unbalanced_braces",
    "solution_unbalanced_left_right",
    "solution_unmatched_environment",
    "solution_remote_asset",
    "solution_stray_html", })
MAX_QUESTION_SOURCES = 8
STORAGE_YEAR_MIN, STORAGE_YEAR_MAX = 1990, 2100
SOURCE_FIELDS = ("paper_title", "school", "year", "exam_type", "question_no")
CHOICE_TYPES = ("single_choice", "multiple_choice", "choice")
def intake_document(
    document: Any, *, strict: bool = True, baseline: Any = None
) -> dict[str, Any]:
    cleaned, issues = question_parser.clean_question(document)
    if not isinstance(cleaned, dict):
        raise QuestionValidationError(["(root): 请求体必须是 JSON 对象"])
    prompt = cleaned.get("prompt")
    if isinstance(prompt, str) and prompt:
        cleaned["prompt"] = question_parser.normalize_latex(prompt)
    if strict:
        known: set[str] = set()
        if baseline is not None:
            known = {item["code"] for item in question_parser.clean_question(baseline)[1]}
        blocking = [
            item for item in issues
            if item["code"] in BLOCKING_ISSUES and item["code"] not in known ]
        if blocking:
            raise QuestionValidationError(
                [f"{item['code']}: {item['message']}" for item in blocking] )
    return cleaned
def with_default_meta(document: Any) -> Any:
    if not isinstance(document, dict):
        return document
    stamp = now_iso()
    meta = document.get("meta")
    filled = dict(meta) if isinstance(meta, dict) else {}
    filled.setdefault("created_at", stamp)
    filled.setdefault("updated_at", stamp)
    filled.setdefault("revision", 1)
    filled.setdefault("status", "published")
    return {**document, "meta": filled}
def clean_source_entry(entry: Any, index: int) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise QuestionValidationError([f"sources[{index}]: 每条来源必须是 JSON 对象"])
    unknown = sorted(set(entry) - set(SOURCE_FIELDS))
    if unknown:
        raise QuestionValidationError([
            f"sources[{index}]: 不认识的字段 {', '.join(unknown)}"
            f"（只收 {', '.join(SOURCE_FIELDS)}）" ])
    paper = str(entry.get("paper_title") or "").strip()
    if not paper:
        raise QuestionValidationError([f"sources[{index}].paper_title: 原卷标题不能为空"])
    if len(paper) > 120:
        raise QuestionValidationError([f"sources[{index}].paper_title: 原卷标题最长 120 字符"])
    cleaned: dict[str, Any] = {"paper_title": paper}
    year = entry.get("year")
    if year not in (None, ""):
        try:
            year = int(year)
        except (TypeError, ValueError) as exc:
            raise QuestionValidationError([f"sources[{index}].year: 年份必须是整数"]) from exc
        if not STORAGE_YEAR_MIN <= year <= STORAGE_YEAR_MAX:
            raise QuestionValidationError([
                f"sources[{index}].year: 存储层只收 {STORAGE_YEAR_MIN}–{STORAGE_YEAR_MAX}，收到 {year}。" ])
        cleaned["year"] = year
    for field, limit in (("school", 64), ("exam_type", 64), ("question_no", 20)):
        value = str(entry.get(field) or "").strip()
        if len(value) > limit:
            raise QuestionValidationError(
                [f"sources[{index}].{field}: 最长 {limit} 字符"] )
        if value:
            cleaned[field] = value
    return cleaned
def normalize_sources(sources: Any) -> list[dict[str, Any]] | None:
    if sources is None:
        return None
    if not isinstance(sources, list):
        raise QuestionValidationError(["sources: 必须是来源对象数组"])
    if len(sources) > MAX_QUESTION_SOURCES:
        raise QuestionValidationError([f"sources: 一道题最多再挂 {MAX_QUESTION_SOURCES} 份原卷"])
    return [clean_source_entry(item, index) for index, item in enumerate(sources)]
def grade_of(document: dict[str, Any]) -> str:
    root = str(document.get("grade") or "").strip()[:20]
    if root:
        return root
    entry = extension_entry(document.get("extensions"), "grade")
    return str(entry["grade"])[:20] if entry else ""
def normalize_question(document: Any) -> dict[str, Any]:
    try:
        return normalize_document(document)
    except ContractError as exc:
        raise QuestionValidationError(exc.errors) from exc
def prepare_import_documents(
    documents: Iterable[Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    prepared: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for index, document in enumerate(documents, start=1):
        try:
            cleaned = intake_document(with_default_meta(document), strict=False)
            cleaned = dict(cleaned)
            if "difficulty" in cleaned:
                cleaned["difficulty"] = normalize_difficulty(cleaned["difficulty"])
            prepared.append(normalize_question(cleaned))
        except QuestionValidationError as exc:
            errors.append({
                "index": index,
                "id": str(document.get("id") or "") if isinstance(document, dict) else "",
                "errors": exc.errors[:5], })
            continue
    return prepared, errors
def answer_from_storage(value: str | None, question_type: str) -> dict[str, Any] | None:
    if not value:
        return None
    if question_type in CHOICE_TYPES:
        keys = [item for item in re.split(r"[,\s]+", value) if item]
        return {"kind": "choice", "choice_keys": keys, "final": ",".join(keys)}
    return {"kind": "text", "content": value, "final": value[:2000]}
__all__ = [
    "BLOCKING_ISSUES",
    "CHOICE_TYPES",
    "CONTRACT_VERSION",
    "DIFFICULTY_LEVELS",
    "LEGACY_SCHEMA_VERSIONS",
    "MAX_QUESTION_SOURCES",
    "SOURCE_FIELDS",
    "STORAGE_YEAR_MAX",
    "STORAGE_YEAR_MIN",
    "answer_from_storage",
    "clean_source_entry",
    "grade_of",
    "intake_document",
    "normalize_contract_version",
    "normalize_question",
    "normalize_sources",
    "prepare_import_documents",
    "with_default_meta", ]
