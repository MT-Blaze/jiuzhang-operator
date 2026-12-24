"""讲题台会话与批注存储（org.jiuzhang.lecture）。

讲题清单、最近会话与手写批注都是当前工作区的配置数据，落在
``data/workspaces/<id>/lecture_sessions.toml``（底座可写范围只到
``data/workspaces/<id>/*.toml``）。读接口不带写令牌；写接口是老师在讲题台
当场落盘，走本机一次性写令牌，形状不合格直接 400。

TOML 写侧不支持「表数组里再嵌表数组」，所以落盘用四张平铺的数组表：
``[[sessions]]`` / ``[[items]]`` / ``[[annotations]]`` / ``[[strokes]]``，
每行靠 ``session_key`` / ``annotation_key`` 关联；读接口再装配回前端友好的
嵌套文档 ``{version, active_key, sessions:[{..., items:[...]}], annotations:[{..., strokes:[...]}]}``。
"""

from __future__ import annotations

import math
import re
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException

from app.core import toml_io
from app.core.config import current_workspace_id, workspace_storage_dir
from app.core.security import require_write_token

router = APIRouter(tags=["lecture"])

FILENAME = "lecture_sessions.toml"
MAX_SESSIONS = 20
MAX_ITEMS = 200
MAX_ANNOTATIONS = 300
MAX_STROKES = 300
MAX_POINTS = 2000
MAX_EXAMPLES = 20
MAX_SESSION_KEY = 120
MAX_ANNOTATION_KEY = 200
MAX_ITEM_KEY = 160
MAX_TITLE = 80
MAX_KNOWLEDGE_TITLE = 120
MAX_SOURCE_ID = 80
MAX_SECTION = 40
MAX_NOTE = 500
MAX_POINT_ID = 80
MAX_UPDATED_AT = 40
MAX_COLOR = 16

SOURCES = ("paper", "handout", "bank", "pending", "demo")
KINDS = ("question", "knowledge")
QID_RE = re.compile(r"^q_[A-Za-z0-9_-]{1,78}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")

SESSION_KEYS = {"key", "title", "source", "source_id", "updated_at", "items"}
ITEM_KEYS = {"kind", "question_id", "number", "section", "score", "note",
             "point_id", "title", "example_ids"}
ANNOTATION_KEYS = {"key", "source", "source_id", "item_key", "strokes"}
STROKE_KEYS = {"color", "width", "erase", "points"}


def _path():
    return workspace_storage_dir(current_workspace_id()) / FILENAME


def _text(value: Any, limit: int, label: str, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValueError(f"{label} 必须是字符串")
    text = value.strip()
    if required and not text:
        raise ValueError(f"{label} 不能为空")
    if len(text) > limit:
        raise ValueError(f"{label} 超过 {limit} 字上限")
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in text):
        raise ValueError(f"{label} 不能包含控制字符")
    return text


def _number(value: Any, minimum: float, maximum: float, label: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} 必须是数字")
    if not math.isfinite(value):
        raise ValueError(f"{label} 必须是有限数")
    if value < minimum or value > maximum:
        raise ValueError(f"{label} 超出范围 {minimum}–{maximum}")
    if isinstance(value, int) or float(value).is_integer():
        return int(value)
    return float(value)


def _integer(value: Any, minimum: int, maximum: int, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} 必须是整数")
    if value < minimum or value > maximum:
        raise ValueError(f"{label} 超出范围 {minimum}–{maximum}")
    return value


def _unknown(raw: dict[str, Any], allowed: set[str], label: str) -> None:
    extra = sorted(key for key in raw if key not in allowed)
    if extra:
        raise ValueError(f"{label} 含未知字段：" + "、".join(extra[:6]))


def _clean_item(raw: Any, index: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"第 {index + 1} 个清单项必须是对象")
    _unknown(raw, ITEM_KEYS, f"第 {index + 1} 个清单项")
    kind = raw.get("kind")
    if kind is None:
        kind = "question" if raw.get("question_id") else "knowledge"
    if kind not in KINDS:
        raise ValueError(f"第 {index + 1} 个清单项的 kind 只接受 question/knowledge")
    note = _text(raw.get("note"), MAX_NOTE, f"第 {index + 1} 项 note")
    if kind == "question":
        question_id = _text(raw.get("question_id"), 80, f"第 {index + 1} 项 question_id",
                            required=True)
        if QID_RE.fullmatch(question_id) is None:
            raise ValueError(f"第 {index + 1} 项 question_id 必须是 q_ 开头的公开 id")
        number = raw.get("number", index + 1)
        section = _text(raw.get("section"), MAX_SECTION, f"第 {index + 1} 项 section")
        score = raw.get("score", 0)
        return {
            "kind": "question",
            "question_id": question_id,
            "number": _integer(number, 1, 999, f"第 {index + 1} 项 number"),
            "section": section,
            "score": _number(score, 0, 999, f"第 {index + 1} 项 score"),
            "note": note,
        }
    title = _text(raw.get("title"), MAX_KNOWLEDGE_TITLE, f"第 {index + 1} 项 title",
                  required=True)
    point_id = _text(raw.get("point_id"), MAX_POINT_ID, f"第 {index + 1} 项 point_id")
    raw_examples = raw.get("example_ids", [])
    if raw_examples is None:
        raw_examples = []
    if not isinstance(raw_examples, list) or len(raw_examples) > MAX_EXAMPLES:
        raise ValueError(f"第 {index + 1} 项 example_ids 必须是不超过 {MAX_EXAMPLES} 项的数组")
    example_ids: list[str] = []
    for position, value in enumerate(raw_examples):
        example_id = _text(value, 80, f"第 {index + 1} 项 example_ids[{position}]",
                           required=True)
        if QID_RE.fullmatch(example_id) is None:
            raise ValueError(f"第 {index + 1} 项 example_ids[{position}] 必须是 q_ 开头的公开 id")
        if example_id in example_ids:
            continue
        example_ids.append(example_id)
    return {
        "kind": "knowledge",
        "point_id": point_id,
        "title": title,
        "example_ids": example_ids,
        "note": note,
    }


def _clean_session(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("会话必须是对象")
    _unknown(raw, SESSION_KEYS, "会话")
    key = _text(raw.get("key"), MAX_SESSION_KEY, "会话 key", required=True)
    title = _text(raw.get("title"), MAX_TITLE, "会话 title", required=True)
    source = raw.get("source")
    if source not in SOURCES:
        raise ValueError("会话 source 只接受 " + "/".join(SOURCES))
    source_id = _text(raw.get("source_id"), MAX_SOURCE_ID, "会话 source_id")
    updated_at = _text(raw.get("updated_at"), MAX_UPDATED_AT, "会话 updated_at")
    raw_items = raw.get("items")
    if not isinstance(raw_items, list) or not 1 <= len(raw_items) <= MAX_ITEMS:
        raise ValueError(f"会话 items 必须是 1–{MAX_ITEMS} 项的数组")
    items = [_clean_item(item, index) for index, item in enumerate(raw_items)]
    return {
        "key": key,
        "title": title,
        "source": source,
        "source_id": source_id,
        "updated_at": updated_at,
        "items": items,
    }


def _clean_stroke(raw: Any, path: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"{path} 必须是对象")
    _unknown(raw, STROKE_KEYS, path)
    color = _text(raw.get("color") or "#a63b2b", MAX_COLOR, f"{path}.color")
    if COLOR_RE.fullmatch(color) is None:
        raise ValueError(f"{path}.color 必须是 #RRGGBB 颜色")
    width = _number(raw.get("width", 3), 0.5, 24, f"{path}.width")
    erase = raw.get("erase", False)
    if not isinstance(erase, bool):
        raise ValueError(f"{path}.erase 必须是布尔值")
    raw_points = raw.get("points")
    if not isinstance(raw_points, list) or not 1 <= len(raw_points) <= MAX_POINTS:
        raise ValueError(f"{path}.points 必须是 1–{MAX_POINTS} 个坐标点")
    points: list[list[float]] = []
    for index, point in enumerate(raw_points):
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError(f"{path}.points[{index}] 必须是 [x, y]")
        x_ok = isinstance(point[0], (int, float)) and not isinstance(point[0], bool)
        y_ok = isinstance(point[1], (int, float)) and not isinstance(point[1], bool)
        if not (x_ok and y_ok) or not math.isfinite(point[0]) or not math.isfinite(point[1]):
            raise ValueError(f"{path}.points[{index}] 必须是有限数")
        x = min(1.0, max(0.0, float(point[0])))
        y = min(1.0, max(0.0, float(point[1])))
        points.append([round(x, 4), round(y, 4)])
    return {"color": color, "width": width, "erase": erase, "points": points}


def _clean_annotation(raw: Any, index: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"第 {index + 1} 条批注必须是对象")
    _unknown(raw, ANNOTATION_KEYS, f"第 {index + 1} 条批注")
    source = raw.get("source")
    if source not in SOURCES:
        raise ValueError("批注 source 只接受 " + "/".join(SOURCES))
    source_id = _text(raw.get("source_id"), MAX_SOURCE_ID, "批注 source_id")
    item_key = _text(raw.get("item_key"), MAX_ITEM_KEY, "批注 item_key", required=True)
    canonical = f"{source}|{source_id}|{item_key}"
    if len(canonical) > MAX_ANNOTATION_KEY:
        raise ValueError("批注 key 超过长度上限")
    claimed = raw.get("key")
    if claimed is not None and _text(claimed, MAX_ANNOTATION_KEY, "批注 key") not in ("", canonical):
        raise ValueError("批注 key 必须等于 source|source_id|item_key")
    raw_strokes = raw.get("strokes", [])
    if raw_strokes is None:
        raw_strokes = []
    if not isinstance(raw_strokes, list) or len(raw_strokes) > MAX_STROKES:
        raise ValueError(f"单条批注的 strokes 不能超过 {MAX_STROKES} 笔")
    strokes = [_clean_stroke(stroke, f"第 {index + 1} 条批注 strokes[{position}]")
               for position, stroke in enumerate(raw_strokes)]
    return {
        "key": canonical,
        "source": source,
        "source_id": source_id,
        "item_key": item_key,
        "strokes": strokes,
    }


def _clean_document(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("请求体必须是对象")
    allowed = {"version", "active_key", "sessions", "annotations"}
    extra = sorted(key for key in payload if key not in allowed)
    if extra:
        raise ValueError("请求体含未知字段：" + "、".join(extra[:6]))
    raw_sessions = payload.get("sessions")
    if not isinstance(raw_sessions, list):
        raise ValueError("sessions 必须是数组")
    if len(raw_sessions) > MAX_SESSIONS:
        raise ValueError(f"最近会话最多保留 {MAX_SESSIONS} 条")
    sessions = [_clean_session(item) for item in raw_sessions]
    keys = [item["key"] for item in sessions]
    if len(keys) != len(set(keys)):
        raise ValueError("会话 key 重复")
    raw_annotations = payload.get("annotations", [])
    if raw_annotations is None:
        raw_annotations = []
    if not isinstance(raw_annotations, list):
        raise ValueError("annotations 必须是数组")
    if len(raw_annotations) > MAX_ANNOTATIONS:
        raise ValueError(f"批注最多保留 {MAX_ANNOTATIONS} 条")
    annotations = [_clean_annotation(item, index) for index, item in enumerate(raw_annotations)]
    annotation_keys = [item["key"] for item in annotations]
    if len(annotation_keys) != len(set(annotation_keys)):
        raise ValueError("批注 key 重复")
    active_key = _text(payload.get("active_key"), MAX_SESSION_KEY, "active_key")
    return {
        "version": 1,
        "active_key": active_key,
        "sessions": sessions,
        "annotations": annotations,
    }


def _group(rows: Any, field: str) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    if not isinstance(rows, list):
        return grouped
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = row.get(field)
        if isinstance(key, str) and key:
            grouped.setdefault(key, []).append(row)
    return grouped


def _load_document() -> dict[str, Any]:
    raw = toml_io.load(_path(), {})
    items_by_session = _group(raw.get("items"), "session_key")
    strokes_by_annotation = _group(raw.get("strokes"), "annotation_key")

    sessions: list[dict[str, Any]] = []
    seen_sessions: set[str] = set()
    for row in raw.get("sessions") if isinstance(raw.get("sessions"), list) else []:
        if not isinstance(row, dict):
            continue
        key = str(row.get("key") or "")
        if not key or key in seen_sessions or len(sessions) >= MAX_SESSIONS:
            continue
        raw_items = []
        for item in items_by_session.get(key, []):
            raw_items.append({name: value for name, value in item.items() if name != "session_key"})
        try:
            session = _clean_session({
                "key": key,
                "title": row.get("title"),
                "source": row.get("source"),
                "source_id": row.get("source_id", ""),
                "updated_at": row.get("updated_at", ""),
                "items": raw_items,
            })
        except ValueError:
            continue
        seen_sessions.add(key)
        sessions.append(session)

    annotations: list[dict[str, Any]] = []
    seen_annotations: set[str] = set()
    for row in raw.get("annotations") if isinstance(raw.get("annotations"), list) else []:
        if not isinstance(row, dict) or len(annotations) >= MAX_ANNOTATIONS:
            continue
        canonical = f"{row.get('source', '')}|{row.get('source_id', '')}|{row.get('item_key', '')}"
        if canonical in seen_annotations:
            continue
        raw_strokes = []
        for stroke in strokes_by_annotation.get(canonical, []):
            raw_strokes.append({name: value for name, value in stroke.items()
                                if name != "annotation_key"})
        try:
            annotation = _clean_annotation({
                "source": row.get("source"),
                "source_id": row.get("source_id", ""),
                "item_key": row.get("item_key"),
                "strokes": raw_strokes,
            }, len(annotations))
        except ValueError:
            continue
        seen_annotations.add(annotation["key"])
        annotations.append(annotation)

    active_key = raw.get("active_key") if isinstance(raw.get("active_key"), str) else ""
    return {
        "version": 1,
        "active_key": active_key[:MAX_SESSION_KEY],
        "sessions": sessions,
        "annotations": annotations,
    }


def _flatten(document: dict[str, Any]) -> dict[str, Any]:
    session_rows: list[dict[str, Any]] = []
    item_rows: list[dict[str, Any]] = []
    for session in document["sessions"]:
        session_rows.append({
            "key": session["key"],
            "title": session["title"],
            "source": session["source"],
            "source_id": session["source_id"],
            "updated_at": session["updated_at"],
        })
        for item in session["items"]:
            row = {"session_key": session["key"]}
            row.update(item)
            item_rows.append(row)

    annotation_rows: list[dict[str, Any]] = []
    stroke_rows: list[dict[str, Any]] = []
    for annotation in document["annotations"]:
        annotation_rows.append({
            "key": annotation["key"],
            "source": annotation["source"],
            "source_id": annotation["source_id"],
            "item_key": annotation["item_key"],
        })
        for stroke in annotation["strokes"]:
            row = {"annotation_key": annotation["key"]}
            row.update(stroke)
            stroke_rows.append(row)

    flat: dict[str, Any] = {
        "version": 1,
        "active_key": document["active_key"],
        "sessions": session_rows,
        "items": item_rows,
        "annotations": annotation_rows,
        "strokes": stroke_rows,
    }
    return flat


@router.get("/api/lecture-sessions", summary="读取当前工作区的讲题会话与批注")
async def read_lecture_sessions() -> dict[str, Any]:
    return _load_document()


@router.put(
    "/api/lecture-sessions",
    summary="保存当前工作区的讲题会话与批注（写令牌）",
    dependencies=[Depends(require_write_token)],
)
def write_lecture_sessions(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        document = _clean_document(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    flat = _flatten(document)
    try:
        encoded = toml_io.dumps(flat).encode("utf-8")
    except toml_io.TomlEncodeError as exc:
        raise HTTPException(status_code=400, detail=f"讲题记录无法保存：{exc}") from exc
    if len(encoded) > 2 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="讲题记录超过 2 MB 上限")
    try:
        toml_io.write(_path(), flat)
    except toml_io.TomlEncodeError as exc:
        raise HTTPException(status_code=400, detail=f"讲题记录无法保存：{exc}") from exc
    return _load_document()
