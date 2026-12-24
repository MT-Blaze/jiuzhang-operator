"""题目交换契约：dataclass 是唯一事实来源。

3.0 两层：题干（Stem，见 question_contract_stem.py）与问法（Question，本文件）分开；
题源/分类/审计在 question_contract_source.py。三个同目录兄弟文件，对外仍统一从
app.core.question_contract 导入——re-export 保持所有既有 import 路径不变。

文本字段统一 Markdown + LaTeX：行内 $...$，独立公式 $$...$$。契约里没有 score。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.core.contract import (
    CONTRACT_VERSION,
    DIFFICULTY_LEVELS,
    LEGACY_SCHEMA_VERSIONS,
    normalize_difficulty,
)
from app.core.contract_fields import (  # noqa: F401  契约错误类型在此再导出
    MAX_ERRORS as _MAX_ERRORS,
    ContractError,
    enum as _enum,
    integer as _integer,
    mapping as _mapping,
    present as _present,
    sequence as _sequence,
    text as _text,
    unique as _unique,
)
from app.core.question_contract_solution import (
    MAX_SOLUTIONS,
    MAX_TITLE as MAX_SOLUTION_TITLE,
    QuestionSolution,
    resolve_solutions as _resolve_solutions,
)
from app.core.question_contract_source import STATUSES, Meta, Source, Taxonomy
from app.core.question_contract_stem import (  # noqa: F401  题干层在此再导出
    CHOICE_TYPES,
    IMAGE_ROLES,
    OPTION_KEY_RE,
    QUESTION_TYPES,
    STEM_KEY_RE,
    Image,
    ImageLayout,
    QuestionOption,
    Stem,
    validate_stem,
)

ANSWER_KINDS = ("choice", "text", "expression", "proof", "unknown")

_ID_RE = re.compile(r"^q_[A-Za-z0-9_-]{8,64}$")
_EXTENSION_KEY_RE = re.compile(r"^[a-z0-9]+(\.[a-z0-9-]+)+$")


@dataclass(frozen=True)
class Answer:
    kind: str
    choice_keys: tuple[str, ...] | None = None
    content: str | None = None
    final: str | None = None
    @classmethod
    def from_document(cls, data: Any, path: str, errors: list[str]) -> Answer:
        mapping = _mapping(data, path, errors, {"kind", "choice_keys", "content", "final"}) or {}
        _present(mapping, path, ("kind",), errors)
        kind = _enum(mapping.get("kind"), f"{path}.kind", errors, ANSWER_KINDS) or "unknown"
        choice_keys = None
        if "choice_keys" in mapping:
            items = _sequence(mapping["choice_keys"], f"{path}.choice_keys", errors,
                              minimum=1, maximum=8)
            if items is not None:
                for index, item in enumerate(items):
                    _text(item, f"{path}.choice_keys[{index}]", errors, pattern=OPTION_KEY_RE)
                _unique(items, f"{path}.choice_keys", errors)
                choice_keys = tuple(items)
        content = None
        if "content" in mapping:
            content = _text(mapping["content"], f"{path}.content", errors, maximum=20000)
        final = None
        if "final" in mapping:
            final = _text(mapping["final"], f"{path}.final", errors, maximum=2000)
        if kind == "choice" and choice_keys is None:
            errors.append(f"{path}.choice_keys: kind=choice 时必填")
        if kind in ("text", "expression", "proof") and content is None:
            errors.append(f"{path}.content: kind={kind} 时必填")
        return cls(kind, choice_keys, content, final)
    def as_document(self) -> dict[str, Any]:
        document: dict[str, Any] = {"kind": self.kind}
        if self.choice_keys is not None:
            document["choice_keys"] = list(self.choice_keys)
        for key in ("content", "final"):
            value = getattr(self, key)
            if value is not None:
                document[key] = value
        return document


def _legacy_stem_key(question_id: str) -> str:
    """旧 1.0/2.0/2.1 文档没有 stem_key：按题目 id 派生稳定的单问法题干引用。"""
    suffix = question_id[2:] if question_id.startswith("q_") else question_id
    suffix = re.sub(r"[^A-Za-z0-9_-]", "", suffix)
    if len(suffix) < 8:
        suffix = (suffix + "0" * 8)[:8]
    return "s_" + suffix[:64]


@dataclass(frozen=True)
class Question:
    schema_version: str
    id: str
    type: str
    stem: str
    difficulty: str
    meta: Meta
    options: tuple[QuestionOption, ...] | None = None
    answer: Answer | None = None
    solution: str | None = None
    # 3.2 新增：一题多解。None 表示旧文档没传该字段（只有单值 solution）。
    solutions: tuple[QuestionSolution, ...] | None = None
    grade: str | None = None
    tags: tuple[str, ...] | None = None
    taxonomy: Taxonomy | None = None
    source: Source | None = None
    images: tuple[Image, ...] | None = None
    extensions: dict[str, Any] = field(default_factory=dict)
    # 3.0 新增：题干引用（s_ 前缀）、问法文字、小问序号。旧文档缺省时按单问法归一。
    stem_key: str = ""
    prompt: str = ""
    ordinal: int = 1
    @classmethod
    def from_document(cls, data: Any, path: str = "(root)",
                      errors: list[str] | None = None) -> Question:
        caught: list[str] = [] if errors is None else errors
        allowed = {"schema_version", "id", "type", "stem", "stem_key", "prompt", "ordinal",
                   "options", "answer", "solution", "solutions", "grade", "difficulty",
                   "level", "tags", "taxonomy", "source", "images", "extensions", "meta"}
        mapping = _mapping(data, path, caught, allowed) or {}
        _present(mapping, path, ("schema_version", "id", "type", "stem", "meta"), caught)
        raw_version = mapping.get("schema_version")
        version = (_text(raw_version, f"{path}.schema_version", caught)
                   if "schema_version" in mapping else None)
        if version is not None and version not in LEGACY_SCHEMA_VERSIONS \
                and version != CONTRACT_VERSION:
            caught.append(f"{path}.schema_version: 必须是 {CONTRACT_VERSION}")
        legacy = version is None or version in LEGACY_SCHEMA_VERSIONS
        if not legacy:
            _present(mapping, path, ("stem_key", "prompt"), caught)

        question_id = _text(mapping.get("id"), f"{path}.id", caught, pattern=_ID_RE) or ""
        qtype = _enum(mapping.get("type"), f"{path}.type", caught, QUESTION_TYPES) or "solution"
        stem = _text(mapping.get("stem"), f"{path}.stem", caught,
                     minimum=1, maximum=50000) or ""
        # level 是 difficulty 的别名（设计稿字段名用 difficulty），两者不一致直接拒。
        if "difficulty" not in mapping and "level" not in mapping:
            caught.append(f"{path}.difficulty: 必填字段缺失")
        elif ("difficulty" in mapping and "level" in mapping
              and mapping["difficulty"] != mapping["level"]):
            caught.append(f"{path}.level: 与 difficulty 不一致")
        difficulty = _enum(normalize_difficulty(mapping.get("difficulty", mapping.get("level"))),
                           f"{path}.difficulty", caught, DIFFICULTY_LEVELS) or "L1"
        stem_key = (_text(mapping["stem_key"], f"{path}.stem_key", caught, pattern=STEM_KEY_RE)
                    if "stem_key" in mapping else _legacy_stem_key(question_id))
        prompt = (_text(mapping["prompt"], f"{path}.prompt", caught, minimum=0, maximum=5000)
                  if "prompt" in mapping else "")
        ordinal = (_integer(mapping["ordinal"], f"{path}.ordinal", caught, minimum=1, maximum=99)
                   if "ordinal" in mapping else 1)
        grade = _text(mapping["grade"], f"{path}.grade", caught, maximum=20) if "grade" in mapping else None
        solution = (_text(mapping["solution"], f"{path}.solution", caught, minimum=1,
                          maximum=50000) if "solution" in mapping else None)
        solutions, solution = _resolve_solutions(
            mapping, solution, f"{path}.solutions", caught)

        options = None
        if "options" in mapping:
            items = _sequence(mapping["options"], f"{path}.options", caught,
                              minimum=2, maximum=12)
            if items is not None:
                options = tuple(QuestionOption.from_document(item, f"{path}.options[{index}]", caught)
                                for index, item in enumerate(items))
        if qtype in CHOICE_TYPES and options is None:
            caught.append(f"{path}.options: 选择题必须提供选项")
        elif options is not None and qtype not in CHOICE_TYPES and not legacy:
            # 旧 1.0/2.0/2.1 文档可能已把选项挂在非选择题上，归一阶段不追溯；
            # 3.0 起选项只挂题干，问法文档根上出现选项即拒。
            caught.append(f"{path}.options: 只有选择题/多选题可以带选项")

        answer = (Answer.from_document(mapping["answer"], f"{path}.answer", caught)
                  if "answer" in mapping else None)
        if answer is not None:
            if qtype == "single_choice":
                if answer.kind != "choice":
                    caught.append(f"{path}.answer.kind: 单选题答案必须是 choice")
                if answer.choice_keys is not None and len(answer.choice_keys) != 1:
                    caught.append(f"{path}.answer.choice_keys: 单选题必须恰好 1 项")
            elif qtype == "multiple_choice":
                if answer.kind != "choice":
                    caught.append(f"{path}.answer.kind: 多选题答案必须是 choice")
                if answer.choice_keys is not None and not 2 <= len(answer.choice_keys) <= 8:
                    caught.append(f"{path}.answer.choice_keys: 多选题需 2–8 项")
            elif qtype == "fill_blank" and answer.kind not in ("text", "expression"):
                caught.append(f"{path}.answer.kind: 填空题答案只收 text/expression")
            elif qtype in ("solution", "proof") and answer.kind not in (
                    "text", "expression", "proof"):
                caught.append(f"{path}.answer.kind: 解答/证明题答案只收 text/expression/proof")

        tags = None
        if "tags" in mapping:
            items = _sequence(mapping["tags"], f"{path}.tags", caught, maximum=32)
            if items is not None:
                for index, item in enumerate(items):
                    _text(item, f"{path}.tags[{index}]", caught, minimum=1, maximum=32)
                _unique(items, f"{path}.tags", caught)
                tags = tuple(items)

        taxonomy = (Taxonomy.from_document(mapping["taxonomy"], f"{path}.taxonomy", caught)
                    if "taxonomy" in mapping else None)
        source = (Source.from_document(mapping["source"], f"{path}.source", caught)
                  if "source" in mapping else None)
        images = None
        if "images" in mapping:
            items = _sequence(mapping["images"], f"{path}.images", caught, maximum=32)
            if items is not None:
                images = tuple(Image.from_document(item, f"{path}.images[{index}]", caught)
                               for index, item in enumerate(items))

        extensions: dict[str, Any] = {}
        if "extensions" in mapping:
            raw = mapping["extensions"]
            extension_map = (_mapping(raw, f"{path}.extensions", caught, set(raw))
                             if isinstance(raw, dict) else None)
            if not isinstance(raw, dict):
                caught.append(f"{path}.extensions: 必须是对象")
            if extension_map is not None:
                if len(extension_map) > 32:
                    caught.append(f"{path}.extensions: 最多 32 个键")
                for key in extension_map:
                    if not _EXTENSION_KEY_RE.match(key):
                        caught.append(f"{path}.extensions.{key}: 键必须是反向域名前缀")
                extensions = dict(extension_map)

        meta = (Meta.from_document(mapping["meta"], f"{path}.meta", caught)
                if "meta" in mapping else Meta("", "", 1, "draft"))

        if len(caught) > _MAX_ERRORS:
            del caught[_MAX_ERRORS:]
        if errors is None and caught:
            raise ContractError(caught)
        return cls(
            CONTRACT_VERSION, question_id, qtype, stem, difficulty, meta,
            options, answer, solution, solutions, grade, tags, taxonomy, source, images,
            extensions, stem_key or "", prompt or "", ordinal if ordinal is not None else 1,
        )
    def as_document(self) -> dict[str, Any]:
        document: dict[str, Any] = {
            "schema_version": self.schema_version,
            "id": self.id,
            "type": self.type,
            "stem_key": self.stem_key,
            "prompt": self.prompt,
            "ordinal": self.ordinal,
            "stem": self.stem,
            "difficulty": self.difficulty,
            "meta": self.meta.as_document(),
        }
        if self.options is not None:
            document["options"] = [item.as_document() for item in self.options]
        for key in ("answer", "solution", "grade", "taxonomy", "source"):
            value = getattr(self, key)
            if value is not None:
                document[key] = value.as_document() if hasattr(value, "as_document") else value
        if self.solutions is not None:
            document["solutions"] = [item.as_document() for item in self.solutions]
        if self.tags is not None:
            document["tags"] = list(self.tags)
        if self.images is not None:
            document["images"] = [item.as_document() for item in self.images]
        if self.extensions:
            document["extensions"] = dict(self.extensions)
        return document


def validate(document: Any) -> Question:
    """按契约校验并返回 dataclass；不合契约抛 ContractError。"""
    errors: list[str] = []
    question = Question.from_document(document, errors=errors)
    if errors:
        raise ContractError(errors)
    return question


def normalize_document(document: Any) -> dict[str, Any]:
    """旧版本（1.0/2.0/2.1）文档 → 当前 3.0 文档：版本、难度、题干引用一并归一。"""
    errors: list[str] = []
    question = Question.from_document(document, errors=errors)
    if errors:
        raise ContractError(errors)
    return question.as_document()


__all__ = [
    "ANSWER_KINDS", "CHOICE_TYPES", "CONTRACT_VERSION", "ContractError",
    "DIFFICULTY_LEVELS", "IMAGE_ROLES", "Image", "ImageLayout",
    "LEGACY_SCHEMA_VERSIONS", "MAX_SOLUTIONS", "MAX_SOLUTION_TITLE", "Meta",
    "OPTION_KEY_RE", "QUESTION_TYPES", "Question", "QuestionOption",
    "QuestionSolution", "STATUSES", "Source", "Stem", "Taxonomy",
    "normalize_document", "validate", "validate_stem",
]
