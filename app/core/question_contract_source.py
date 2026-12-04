"""题目契约·来源与元信息：题源、分类、审计字段的 dataclass 与校验。

从 ``app.core.question_contract`` 拆出的同目录兄弟文件（不加目录层级）：
题干/选项/配图在 ``question_contract_stem.py``，整题问法与入口留在
``question_contract.py``，并靠 re-export 保持外部 import 路径不变。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.core.contract import SOURCE_KINDS
from app.core.contract_fields import (
    enum as _enum,
    integer as _integer,
    mapping as _mapping,
    present as _present,
    sequence as _sequence,
    text as _text,
    unique as _unique,
)

STATUSES = ("draft", "published", "archived")
_SCHOOL_ID_RE = re.compile(r"^sch_[A-Za-z0-9_-]{4,40}$")


@dataclass(frozen=True)
class Taxonomy:
    textbook: str | None = None
    chapter: str | None = None
    section: str | None = None
    topic: str | None = None
    exam_point_ids: tuple[str, ...] | None = None
    knowledge_point_ids: tuple[str, ...] | None = None
    # 编码 → 中文名：回显给前端胶囊用，写库时由后端按编码重新解析，名称不入关系表。
    exam_point_names: dict[str, str] | None = None
    knowledge_names: dict[str, str] | None = None
    @classmethod
    def from_document(cls, data: Any, path: str, errors: list[str]) -> Taxonomy:
        # topic_ids 是旧版考点字段名，只读兼容；写出一律用 exam_point_ids。
        allowed = {"textbook", "chapter", "section", "topic", "exam_point_ids", "topic_ids",
                   "exam_direction_ids", "knowledge_point_ids", "exam_point_names",
                   "knowledge_names"}
        mapping = _mapping(data, path, errors, allowed) or {}
        values = {
            key: _text(mapping[key], f"{path}.{key}", errors, minimum=1, maximum=64)
            if key in mapping else None
            for key in ("textbook", "chapter", "section", "topic")
        }

        def ids_of(raw_key: str, *aliases: str) -> tuple[str, ...] | None:
            raw_ids = mapping.get(raw_key)
            for alias in aliases:
                if raw_ids is not None:
                    break
                raw_ids = mapping.get(alias)
            if raw_ids is None:
                return None
            items = _sequence(raw_ids, f"{path}.{raw_key}", errors, maximum=8)
            if items is None:
                return None
            for index, item in enumerate(items):
                _text(item, f"{path}.{raw_key}[{index}]", errors, minimum=1, maximum=64)
            _unique(items, f"{path}.{raw_key}", errors)
            return tuple(item for item in items if isinstance(item, str) and item.strip())

        def names_of(key: str) -> dict[str, str] | None:
            if key not in mapping:
                return None
            raw = mapping[key]
            if not isinstance(raw, dict):
                errors.append(f"{path}.{key}: 必须是对象")
                return None
            names: dict[str, str] = {}
            for code, name in raw.items():
                if not isinstance(code, str) or not code.strip():
                    errors.append(f"{path}.{key}: 键必须是非空编码")
                    continue
                if not isinstance(name, str) or not name.strip():
                    errors.append(f"{path}.{key}.{code}: 名称必须是非空字符串")
                    continue
                if len(code) > 64 or len(name) > 120:
                    errors.append(f"{path}.{key}.{code}: 编码最长 64、名称最长 120")
                    continue
                names[code] = name
            return names

        return cls(
            exam_point_ids=ids_of("exam_point_ids", "topic_ids", "exam_direction_ids"),
            knowledge_point_ids=ids_of("knowledge_point_ids"),
            exam_point_names=names_of("exam_point_names"),
            knowledge_names=names_of("knowledge_names"),
            **values,
        )
    def as_document(self) -> dict[str, Any]:
        document: dict[str, Any] = {}
        for key in ("textbook", "chapter", "section", "topic"):
            value = getattr(self, key)
            if value is not None:
                document[key] = value
        for key in ("exam_point_ids", "knowledge_point_ids"):
            value = getattr(self, key)
            if value is not None:
                document[key] = list(value)
        for key in ("exam_point_names", "knowledge_names"):
            value = getattr(self, key)
            if value is not None:
                document[key] = dict(value)
        return document


@dataclass(frozen=True)
class Source:
    # 3.0 保留 kind 作可选题源标签（real_exam/mock/school_exam/competition/self_made）；
    # 写库判据仍由 stem_exams → exams 推导，自编 = 不挂卷。契约里没有 score。
    kind: str | None = None
    year: int | None = None
    region: str | None = None
    body: str | None = None
    school: str | None = None
    school_id: str | None = None
    school_ids: tuple[str, ...] | None = None
    scene_type: str | None = None
    exam_type: str | None = None
    exam_org_name: str | None = None
    month: int | None = None
    mock_round: int | None = None
    semester: str | None = None
    paper_title: str | None = None
    question_no: str | None = None
    @classmethod
    def from_document(cls, data: Any, path: str, errors: list[str]) -> Source:
        allowed = {"kind", "year", "region", "body", "school", "school_id", "school_ids",
                   "scene_type", "exam_type", "exam_org_name", "month", "mock_round",
                   "semester", "paper_title", "question_no"}
        mapping = _mapping(data, path, errors, allowed) or {}
        kind = (_enum(mapping["kind"], f"{path}.kind", errors, SOURCE_KINDS)
                if "kind" in mapping else None)
        year = None
        if "year" in mapping:
            year = _integer(mapping["year"], f"{path}.year", errors, minimum=1900, maximum=2100)
        month = (
            _integer(mapping["month"], f"{path}.month", errors, minimum=1, maximum=12)
            if "month" in mapping else None
        )
        mock_round = (
            _integer(mapping["mock_round"], f"{path}.mock_round", errors, minimum=1, maximum=10)
            if "mock_round" in mapping else None
        )
        semester = (
            _enum(mapping["semester"], f"{path}.semester", errors, ("上学期", "下学期"))
            if "semester" in mapping else None
        )
        text_fields: dict[str, str | None] = {}
        limits = {"region": 64, "body": 64, "school": 64, "scene_type": 64,
                  "exam_type": 64, "exam_org_name": 120, "paper_title": 120,
                  "question_no": 32}
        for key, limit in limits.items():
            text_fields[key] = (_text(mapping[key], f"{path}.{key}", errors, maximum=limit)
                                if key in mapping else None)
        school_id = (_text(mapping["school_id"], f"{path}.school_id", errors,
                           pattern=_SCHOOL_ID_RE) if "school_id" in mapping else None)
        school_ids = None
        if "school_ids" in mapping:
            items = _sequence(mapping["school_ids"], f"{path}.school_ids", errors, maximum=24)
            if items is not None:
                for index, item in enumerate(items):
                    _text(item, f"{path}.school_ids[{index}]", errors, pattern=_SCHOOL_ID_RE)
                _unique(items, f"{path}.school_ids", errors)
                school_ids = tuple(items)
        return cls(kind=kind, year=year, month=month, mock_round=mock_round,
                   semester=semester, school_id=school_id, school_ids=school_ids,
                   **text_fields)
    def as_document(self) -> dict[str, Any]:
        document: dict[str, Any] = {}
        for key in ("kind", "year", "region", "body", "school", "school_id", "scene_type",
                    "exam_type", "exam_org_name", "month", "mock_round", "semester",
                    "paper_title", "question_no"):
            value = getattr(self, key)
            if value is not None:
                document[key] = value
        if self.school_ids is not None:
            document["school_ids"] = list(self.school_ids)
        return document


@dataclass(frozen=True)
class Meta:
    created_at: str
    updated_at: str
    revision: int
    status: str
    author: str | None = None
    @classmethod
    def from_document(cls, data: Any, path: str, errors: list[str]) -> Meta:
        mapping = _mapping(data, path, errors,
                           {"created_at", "updated_at", "revision", "status", "author"}) or {}
        _present(mapping, path, ("created_at", "updated_at", "revision", "status"), errors)
        created_at = _text(mapping.get("created_at"), f"{path}.created_at", errors) or ""
        updated_at = _text(mapping.get("updated_at"), f"{path}.updated_at", errors) or ""
        revision = _integer(mapping.get("revision"), f"{path}.revision", errors, minimum=1) or 1
        status = _enum(mapping.get("status"), f"{path}.status", errors, STATUSES) or "draft"
        author = (_text(mapping["author"], f"{path}.author", errors, maximum=64)
                  if "author" in mapping else None)
        return cls(created_at, updated_at, revision, status, author)
    def as_document(self) -> dict[str, Any]:
        document: dict[str, Any] = {
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "revision": self.revision,
            "status": self.status,
        }
        if self.author is not None:
            document["author"] = self.author
        return document


__all__ = ["Meta", "STATUSES", "Source", "Taxonomy"]
