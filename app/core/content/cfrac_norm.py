from __future__ import annotations
import re
from app.core.content import latex_style_dict as style
__all__ = ["promote", "FRACTION_NAMES"]
FRACTION_NAMES = frozenset({"frac", "dfrac", "cfrac", "tfrac"})
_FRACTION_TOKEN = re.compile(r"\\(?:c|d|t)?frac(?![A-Za-z])")
_FRAC, _CFRAC = "frac", "cfrac"
class _Fraction:
    __slots__ = ("start", "end", "name", "args")
    def __init__(self, start: int, end: int, name: str,
                 args: tuple[tuple[int, int], ...] | None) -> None:
        self.start = start
        self.end = end
        self.name = name
        self.args = args
def _group_end(text: str, start: int) -> int | None:
    depth = 0
    index = start
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return None
def _read_two_groups(text: str, start: int) -> tuple[tuple[int, int], ...] | None:
    args: list[tuple[int, int]] = []
    cursor = start
    for _ in range(2):
        while cursor < len(text) and text[cursor] == " ":
            cursor += 1
        if cursor >= len(text) or text[cursor] != "{":
            return None
        end = _group_end(text, cursor)
        if end is None:
            return None
        args.append((cursor, end))
        cursor = end
    return tuple(args)
def _records(segment: str) -> list[_Fraction]:
    found: list[_Fraction] = []
    index = 0
    length = len(segment)
    while index < length:
        if segment[index] != "\\":
            index += 1
            continue
        name, tail = style.read_command(segment, index)
        if name is None:
            index = tail
            continue
        if name in FRACTION_NAMES:
            found.append(_Fraction(index, tail, name,
                                  _read_two_groups(segment, tail)))
        index = tail
    return found
def _inside(position: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= position < end for start, end in spans)
def _contains_fraction(segment: str, start: int, end: int,
                       protected: list[tuple[int, int]]) -> bool:
    for match in _FRACTION_TOKEN.finditer(segment, start, end):
        if not _inside(match.start(), protected):
            return True
    return False
def _contains(outer: _Fraction, inner: _Fraction) -> bool:
    return any(start <= inner.start < end for start, end in (outer.args or ()))
def _promote_segment(segment: str) -> tuple[str, int]:
    records = _records(segment)
    if not records:
        return segment, 0
    protected = style._protected_spans(segment)  # 同一份「文字组不动」清单，不另抄
    marked: set[int] = set()
    for index, record in enumerate(records):
        if record.name != _FRAC or record.args is None:
            continue
        if _inside(record.start, protected):
            continue
        if any(_contains_fraction(segment, start, end, protected)
               for start, end in record.args):
            marked.add(index)
    changed = bool(marked)
    while changed:
        changed = False
        for index, record in enumerate(records):
            if index in marked or record.name != _FRAC:
                continue
            if _inside(record.start, protected):
                continue
            if any(_contains(records[other], record) for other in marked):
                marked.add(index)
                changed = True
    if not marked:
        return segment, 0
    pieces: list[str] = []
    cursor = 0
    for index in sorted(marked):
        record = records[index]
        pieces.append(segment[cursor:record.start])
        pieces.append("\\cfrac")
        cursor = record.end
    pieces.append(segment[cursor:])
    return "".join(pieces), len(marked)
def promote(text: str) -> str:
    if not isinstance(text, str) or "frac" not in text:
        return text if isinstance(text, str) else ""
    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in style.math_spans(text):
        promoted, hits = _promote_segment(text[start:end])
        if hits:
            pieces.append(text[cursor:start])
            pieces.append(promoted)
            cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)
