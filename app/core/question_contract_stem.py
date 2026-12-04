"""题目契约·题干层：题干、选项与配图的 dataclass 与校验。

3.0 两层语义：Stem 是题干（正文/题型格式/模块/卷引用/选项/题源），
Question 是问法（prompt/ordinal/难度/答案/解析）。选项只挂在题干上，
选择题仅允许一问，因此旧文档根上的 options 仍按兼容字段接受。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.core.contract_fields import (
    MAX_ERRORS as _MAX_ERRORS,
    ContractError,
    enum as _enum,
    mapping as _mapping,
    present as _present,
    sequence as _sequence,
    text as _text,
    unique as _unique,
)
from app.core.question_contract_source import Source

QUESTION_TYPES = ("single_choice", "multiple_choice", "fill_blank", "solution", "proof")
CHOICE_TYPES = ("single_choice", "multiple_choice")
IMAGE_ROLES = ("stem", "option", "solution")

STEM_KEY_RE = re.compile(r"^s_[A-Za-z0-9_-]{8,64}$")
IMAGE_ID_RE = re.compile(r"^img_[A-Za-z0-9_-]{1,63}$")
OPTION_KEY_RE = re.compile(r"^[A-H]$")
URI_RE = re.compile(r"^(asset://img_[A-Za-z0-9_-]+|/static/uploads/[^\s]+)$")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


@dataclass(frozen=True)
class ImageLayout:
    align: str = "center"
    size: str = "auto"
    @classmethod
    def from_document(cls, data: Any, path: str, errors: list[str]) -> ImageLayout:
        mapping = _mapping(data, path, errors, {"align", "size"}) or {}
        align = _enum(mapping.get("align", "center"), f"{path}.align", errors,
                      ("inline", "left", "center", "right")) or "center"
        size = _enum(mapping.get("size", "auto"), f"{path}.size", errors,
                     ("auto", "small", "medium", "large")) or "auto"
        return cls(align=align, size=size)
    def as_document(self) -> dict[str, Any]:
        return {"align": self.align, "size": self.size}


@dataclass(frozen=True)
class Image:
    id: str
    role: str
    uri: str
    option_key: str | None = None
    alt: str | None = None
    sha256: str | None = None
    layout: ImageLayout | None = None
    tikz_code: str | None = None
    @classmethod
    def from_document(cls, data: Any, path: str, errors: list[str]) -> Image:
        allowed = {"id", "role", "option_key", "uri", "alt", "sha256", "layout", "tikz_code"}
        mapping = _mapping(data, path, errors, allowed) or {}
        _present(mapping, path, ("id", "role", "uri"), errors)
        image_id = _text(mapping.get("id"), f"{path}.id", errors, pattern=IMAGE_ID_RE) or ""
        role = _enum(mapping.get("role"), f"{path}.role", errors, IMAGE_ROLES) or "stem"
        uri = _text(mapping.get("uri"), f"{path}.uri", errors, pattern=URI_RE) or ""
        option_key = None
        if "option_key" in mapping:
            option_key = _text(mapping["option_key"], f"{path}.option_key", errors,
                               pattern=OPTION_KEY_RE)
        if role == "option" and option_key is None:
            errors.append(f"{path}.option_key: role=option 时必须提供选项标号")
        alt = None
        if "alt" in mapping:
            alt = _text(mapping["alt"], f"{path}.alt", errors, maximum=200)
        sha256 = None
        if "sha256" in mapping:
            sha256 = _text(mapping["sha256"], f"{path}.sha256", errors, pattern=SHA256_RE)
        layout = None
        if "layout" in mapping:
            layout = ImageLayout.from_document(mapping["layout"], f"{path}.layout", errors)
        tikz_code = (_text(mapping["tikz_code"], f"{path}.tikz_code", errors, maximum=20000)
                     if "tikz_code" in mapping else None)
        return cls(image_id, role, uri, option_key, alt, sha256, layout, tikz_code)
    def as_document(self) -> dict[str, Any]:
        document = {"id": self.id, "role": self.role, "uri": self.uri}
        for key in ("option_key", "alt", "sha256", "tikz_code"):
            value = getattr(self, key)
            if value is not None:
                document[key] = value
        if self.layout is not None:
            document["layout"] = self.layout.as_document()
        return document


@dataclass(frozen=True)
class QuestionOption:
    key: str
    content: str
    image_ids: tuple[str, ...] | None = None
    @classmethod
    def from_document(cls, data: Any, path: str, errors: list[str]) -> QuestionOption:
        mapping = _mapping(data, path, errors, {"key", "content", "image_ids"}) or {}
        _present(mapping, path, ("key", "content"), errors)
        key = _text(mapping.get("key"), f"{path}.key", errors, pattern=OPTION_KEY_RE) or ""
        content = _text(mapping.get("content"), f"{path}.content", errors, maximum=5000) or ""
        image_ids = None
        if "image_ids" in mapping:
            items = _sequence(mapping["image_ids"], f"{path}.image_ids", errors, maximum=4)
            if items is not None:
                for index, item in enumerate(items):
                    _text(item, f"{path}.image_ids[{index}]", errors, pattern=IMAGE_ID_RE)
                _unique(items, f"{path}.image_ids", errors)
                image_ids = tuple(items)
        return cls(key, content, image_ids)
    def as_document(self) -> dict[str, Any]:
        document: dict[str, Any] = {"key": self.key, "content": self.content}
        if self.image_ids is not None:
            document["image_ids"] = list(self.image_ids)
        return document


@dataclass(frozen=True)
class Stem:
    """题干：一层一个，多个问法共用同一个 stem_key。"""

    stem_key: str
    content: str
    format: str
    module_code: str
    exam_key: str | None = None
    volume_code: str | None = None
    options: tuple[QuestionOption, ...] | None = None
    source: Source | None = None
    @classmethod
    def from_document(cls, data: Any, path: str = "(root)",
                      errors: list[str] | None = None) -> Stem:
        caught: list[str] = [] if errors is None else errors
        allowed = {"stem_key", "content", "format", "module_code", "exam_key",
                   "volume_code", "options", "source"}
        mapping = _mapping(data, path, caught, allowed) or {}
        _present(mapping, path,
                 ("stem_key", "content", "format", "module_code"), caught)
        stem_key = _text(mapping.get("stem_key"), f"{path}.stem_key", caught,
                         pattern=STEM_KEY_RE) or ""
        content = _text(mapping.get("content"), f"{path}.content", caught,
                        minimum=1, maximum=50000) or ""
        fmt = _enum(mapping.get("format"), f"{path}.format", caught, QUESTION_TYPES) or "solution"
        module_code = _text(mapping.get("module_code"), f"{path}.module_code", caught,
                            minimum=1, maximum=64) or ""
        exam_key = (_text(mapping["exam_key"], f"{path}.exam_key", caught, maximum=120)
                    if "exam_key" in mapping else None)
        volume_code = (_text(mapping["volume_code"], f"{path}.volume_code", caught, maximum=64)
                       if "volume_code" in mapping else None)

        options = None
        if "options" in mapping:
            items = _sequence(mapping["options"], f"{path}.options", caught,
                              minimum=2, maximum=12)
            if items is not None:
                options = tuple(
                    QuestionOption.from_document(item, f"{path}.options[{index}]", caught)
                    for index, item in enumerate(items)
                )
        if fmt in CHOICE_TYPES:
            if options is None:
                caught.append(f"{path}.options: 选择题必须提供选项")
        elif options is not None:
            caught.append(f"{path}.options: 只有选择题/多选题可以带选项")

        source = (Source.from_document(mapping["source"], f"{path}.source", caught)
                  if "source" in mapping else None)

        if len(caught) > _MAX_ERRORS:
            del caught[_MAX_ERRORS:]
        if errors is None and caught:
            raise ContractError(caught)
        return cls(stem_key, content, fmt, module_code, exam_key, volume_code, options, source)
    def as_document(self) -> dict[str, Any]:
        document: dict[str, Any] = {
            "stem_key": self.stem_key,
            "content": self.content,
            "format": self.format,
            "module_code": self.module_code,
        }
        for key in ("exam_key", "volume_code"):
            value = getattr(self, key)
            if value is not None:
                document[key] = value
        if self.options is not None:
            document["options"] = [item.as_document() for item in self.options]
        if self.source is not None:
            document["source"] = self.source.as_document()
        return document


def validate_stem(document: Any) -> Stem:
    """按契约校验并返回题干 dataclass；不合契约抛 ContractError。"""
    errors: list[str] = []
    stem = Stem.from_document(document, errors=errors)
    if errors:
        raise ContractError(errors)
    return stem


__all__ = [
    "CHOICE_TYPES", "IMAGE_ROLES", "Image", "ImageLayout", "OPTION_KEY_RE",
    "QUESTION_TYPES", "QuestionOption", "STEM_KEY_RE", "Stem", "validate_stem",
]
