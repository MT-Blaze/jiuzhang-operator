from __future__ import annotations
from dataclasses import dataclass
from typing import Any
from app.core.contract_fields import (
    mapping as _mapping,
    present as _present,
    sequence as _sequence,
    text as _text, )
MAX_SOLUTIONS = 8
MAX_TITLE = 80
MAX_CONTENT = 50000
@dataclass(frozen=True)
class QuestionSolution:
    title: str | None
    content: str
    is_primary: bool = False
    @classmethod
    def from_document(cls, data: Any, path: str, errors: list[str]) -> QuestionSolution:
        mapping = _mapping(data, path, errors, {"title", "content", "is_primary"}) or {}
        _present(mapping, path, ("content",), errors)
        title: str | None = None
        if "title" in mapping and mapping["title"] is not None:
            raw_title = _text(mapping["title"], f"{path}.title", errors, maximum=MAX_TITLE)
            if raw_title is not None:
                title = raw_title.strip() or None
        content = _text(mapping.get("content"), f"{path}.content", errors,
                        minimum=1, maximum=MAX_CONTENT) or ""
        if content and not content.strip():
            errors.append(f"{path}.content: 不能为空")
        raw_primary = mapping.get("is_primary", False)
        if not isinstance(raw_primary, bool):
            errors.append(f"{path}.is_primary: 必须是布尔值")
            raw_primary = False
        return cls(title=title, content=content, is_primary=raw_primary)
    def as_document(self) -> dict[str, Any]:
        document: dict[str, Any] = {}
        if self.title is not None:
            document["title"] = self.title
        document["content"] = self.content
        document["is_primary"] = self.is_primary
        return document
def resolve_solutions(
    mapping: dict[str, Any],
    solution: str | None,
    path: str,
    errors: list[str],
) -> tuple[tuple[QuestionSolution, ...] | None, str | None]:
    if "solutions" not in mapping:
        return None, solution
    raw_items = _sequence(mapping["solutions"], path, errors,
                          minimum=0, maximum=MAX_SOLUTIONS)
    if raw_items is None:
        return None, solution
    parsed = [
        QuestionSolution.from_document(item, f"{path}[{index}]", errors)
        for index, item in enumerate(raw_items) ]
    if not parsed:
        if solution is not None:
            errors.append(f"{path}: 为空数组时不能同时提供 solution")
        return None, solution
    explicit = [index for index, item in enumerate(parsed) if item.is_primary]
    if len(explicit) > 1:
        errors.append(f"{path}: 最多只能有一条 is_primary=true 的主解析")
    if explicit:
        primary = explicit[0]
    elif solution is not None:
        matched = [index for index, item in enumerate(parsed) if item.content == solution]
        primary = matched[0] if len(matched) == 1 else 0
    else:
        primary = 0
    if solution is not None and solution != parsed[primary].content:
        errors.append(f"{path}: 主解内容与 solution 不一致")
    canonical = tuple(
        QuestionSolution(item.title, item.content, index == primary)
        for index, item in enumerate(parsed) )
    return canonical, parsed[primary].content
__all__ = ["MAX_CONTENT", "MAX_SOLUTIONS", "MAX_TITLE", "QuestionSolution",
           "resolve_solutions"]
