from __future__ import annotations
import re
import unicodedata
from typing import Iterator
_OPEN = {"(": ")", "[": "]", "{": "}"}
_CLOSE = frozenset(_OPEN.values())
_TERM_EXTRA = frozenset("_^{}'′")
_COORD_EXTRA = frozenset("+-*/.^_'{}")
_INTERVAL_OPEN = {"(": ")", "[": "]"}
_INTERVAL_CLOSE = frozenset(")]")
_INTERVAL_EXTRA = frozenset("+-*/.^_'{}∞")
_COORD_OPEN = {"(": ")", "（": "）"}
_SENTENCE_TAIL = {",": "，", ".": "。", ":": "：", ";": "；", "?": "？",
                  "!": "！"}
def _top_level_commas(text: str) -> Iterator[int]:
    depth = 0
    for index, char in enumerate(text):
        if char in _OPEN:
            depth += 1
        elif char in _CLOSE:
            depth = max(0, depth - 1)
        elif char == "," and depth == 0 and not (
                index > 0 and text[index - 1] == "\\"):
            yield index
def _parts(text: str) -> list[str] | None:
    cuts = list(_top_level_commas(text))
    if not cuts:
        return None
    bounds = [-1, *cuts, len(text)]
    parts = [text[bounds[i] + 1:bounds[i + 1]].strip()
             for i in range(len(bounds) - 1)]
    if len(parts) < 2 or any(not part for part in parts):
        return None
    return parts
def _is_simple_term(part: str) -> bool:
    if not part or any(char.isspace() for char in part):
        return False
    if part.count("{") != part.count("}"):
        return False
    has_letter = False
    for char in part:
        if "\u4e00" <= char <= "\u9fff":
            return False
        if char.isdigit() or char in _TERM_EXTRA:
            continue
        if char.isalpha():
            has_letter = True
            continue
        return False
    return has_letter
def _is_ascii_coordinate(text: str) -> bool:
    core = text.strip()
    if len(core) < 5 or core[0] != "(" or core[-1] != ")":
        return False
    inner = core[1:-1]
    if any(char in "()[]" for char in inner):
        return False
    if not any(char.isdigit() for char in inner):
        return False
    parts = _parts(inner)
    if not parts:
        return False
    for part in parts:
        if any(char.isspace() for char in part):
            return False
        if any(char in "$\\" for char in part):
            return False
        for char in part:
            if "\u4e00" <= char <= "\u9fff":
                return False
            if char.isalnum() or char in _COORD_EXTRA:
                continue
            return False
    return True
def normalize_coordinate(text: str) -> str | None:
    if not isinstance(text, str):
        return None
    folded = unicodedata.normalize("NFKC", text).strip()
    return folded if _is_ascii_coordinate(folded) else None
def is_bare_coordinate(text: str) -> bool:
    return normalize_coordinate(text) is not None
def _is_interval_part(part: str) -> bool:
    if not part or any(char.isspace() for char in part):
        return False
    if part.count("{") != part.count("}"):
        return False
    has_value = False
    for char in part:
        if "\u4e00" <= char <= "\u9fff":
            return False
        if char.isalnum() or char in _INTERVAL_EXTRA:
            has_value = has_value or char.isalnum() or char == "∞"
            continue
        return False
    return has_value
def _is_ascii_interval(text: str) -> bool:
    core = text.strip()
    if len(core) < 5 or core[0] not in _INTERVAL_OPEN:
        return False
    if core[-1] not in _INTERVAL_CLOSE:
        return False
    inner = core[1:-1]
    if any(char in "()[]" for char in inner):
        return False
    if "$" in inner or "\\" in inner:
        return False
    if not any(char.isdigit() or char == "∞" for char in inner):
        return False
    parts = _parts(inner)
    if not parts or len(parts) != 2:
        return False
    return all(_is_interval_part(part) for part in parts)
def normalize_interval(text: str) -> str | None:
    if not isinstance(text, str):
        return None
    folded = unicodedata.normalize("NFKC", text).strip().replace("−", "-")
    return folded if _is_ascii_interval(folded) else None
def is_bare_interval(text: str) -> bool:
    return normalize_interval(text) is not None
def _looks_mathy(parts: list[str]) -> bool:
    if all(len(part) == 1 and part.isalpha() for part in parts):
        return True
    for part in parts:
        if any(char.isdigit() or char in "_^{}" or not char.isascii()
               for char in part):
            return True
    return False
def split_parallel(text: str) -> list[str] | None:
    parts = _parts(text)
    if not parts or not _looks_mathy(parts):
        return None
    for part in parts:
        if not (_is_simple_term(part) or is_bare_coordinate(part)):
            return None
    return parts
def split_sentence_tail(text: str) -> tuple[str, str]:
    index = len(text)
    while index > 0 and text[index - 1] in _SENTENCE_TAIL:
        index -= 1
    if index == len(text):
        return text, ""
    return text[:index], "".join(_SENTENCE_TAIL[char] for char in text[index:])
def coordinate_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    index = 0
    length = len(text)
    while index < length:
        start = next((pos for pos in range(index, length)
                      if text[pos] in _COORD_OPEN), -1)
        if start < 0:
            break
        end = text.find(_COORD_OPEN[text[start]], start + 1)
        if end < 0:
            break
        candidate = text[start:end + 1]
        if is_bare_coordinate(candidate):
            spans.append((start, end + 1))
            index = end + 1
        else:
            index = start + 1
    return spans
def wrap_coordinates(text: str) -> str:
    spans = coordinate_spans(text)
    if not spans:
        return text
    pieces: list[str] = []
    cursor = 0
    for start, end in spans:
        pieces.append(text[cursor:start])
        pieces.append("$" + normalize_coordinate(text[start:end]) + "$")
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)
def interval_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    index = 0
    length = len(text)
    while index < length:
        start = next((pos for pos in range(index, length)
                      if text[pos] in ("(", "（", "[", "【")), -1)
        if start < 0:
            break
        close = ")" if text[start] in ("(", "（") else "]"
        end = next((pos for pos in range(start + 1, length)
                    if text[pos] in (close, ")", "）", "]", "】")), -1)
        if end < 0:
            break
        candidate = text[start:end + 1]
        if normalize_interval(candidate):
            spans.append((start, end + 1))
            index = end + 1
        else:
            index = start + 1
    return spans
_SUPERSCRIPTS = {
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
    "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "⁺": "+", "⁻": "-", "⁼": "=", "⁽": "(", "⁾": ")",
    "ⁿ": "n", "ⁱ": "i", }
_SUPER_GROUP = re.compile(
    "[" + "".join(re.escape(char) for char in _SUPERSCRIPTS) + "]+")
_TEXT_GROUP_RE = re.compile(r"\\text\s*\{[^{}]*\}")
_SET_ASCII = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")
_SET_MATH_SYMBOLS = frozenset(
    "+-−*/=<>!|:'._^(),[]"
    "≤≥≠≈∈∉∋⊆⊂⊇⊃∩∪∖∁∅∞…√×÷π"
    "αβγδεζηθικλμνξοπρστυφχψωΓΔΘΛΞΠΣΥΦΨΩ")
_SET_OPERATORS = frozenset(
    "+-−*/=<>!|:^_()[]≤≥≠≈∈∉∋⊆⊂⊇⊃∩∪∖∁∅∞…√×÷π")
_BRACE_BLOCKERS = frozenset("\\^_}]")
_SINGLE_TERM = re.compile(
    r"[A-Za-z\u0370-\u03ff](?:[_^](?:x|[A-Za-z0-9]))?$")
def _convert_superscripts(text: str) -> str:
    return _SUPER_GROUP.sub(
        lambda match: "^{" + "".join(
            _SUPERSCRIPTS[char] for char in match.group(0)) + "}",
        text)
def normalize_superscripts(text: str) -> str:
    if not isinstance(text, str) or not text or not _SUPER_GROUP.search(text):
        return text
    pieces: list[str] = []
    cursor = 0
    for match in _TEXT_GROUP_RE.finditer(text):
        pieces.append(_convert_superscripts(text[cursor:match.start()]))
        pieces.append(match.group(0))
        cursor = match.end()
    pieces.append(_convert_superscripts(text[cursor:]))
    return "".join(pieces)
def _matching_group(text: str, start: int) -> int | None:
    if start >= len(text) or text[start] != "{":
        return None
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
def _strip_script_groups(inner: str) -> str | None:
    pieces: list[str] = []
    index = 0
    while index < len(inner):
        char = inner[index]
        if char in "^_" and index + 1 < len(inner) and inner[index + 1] == "{":
            end = _matching_group(inner, index + 1)
            if end is None:
                return None
            body = inner[index + 2:end - 1]
            if not body or any(
                    ch in "\\{}$\n\r\t"
                    or "\u4e00" <= ch <= "\u9fff" for ch in body):
                return None
            pieces.append(char + "x")
            index = end
            continue
        pieces.append(char)
        index += 1
    return "".join(pieces)
def _set_inner_ok(inner: str) -> bool:
    stripped = inner.strip()
    if not stripped or len(stripped) > 80:
        return False
    if inner.count("(") != inner.count(")") or inner.count("[") != inner.count("]"):
        return False
    check = _strip_script_groups(inner)
    if check is None:
        return False
    for char in check:
        if char in _SUPERSCRIPTS:
            continue
        if char in _SET_ASCII or char in _SET_MATH_SYMBOLS or char.isspace():
            continue
        return False
    has_digit = any(char.isdigit() for char in check)
    has_operator = any(char in _SET_OPERATORS for char in check)
    if "," not in check:
        if has_digit or has_operator:
            return True
        core = check.strip()
        return len(core) == 1 and core.isalpha()
    parts = [part.strip() for part in check.split(",")]
    if any(not part for part in parts):
        return False
    if has_digit or has_operator:
        return True
    return all(_SINGLE_TERM.fullmatch(part) for part in parts)
def is_set_literal(text: str) -> bool:
    if not isinstance(text, str):
        return False
    core = text.strip()
    if len(core) < 3 or core[0] != "{" or core[-1] != "}":
        return False
    return _set_inner_ok(core[1:-1])
def normalize_set_literal(text: str) -> str | None:
    if not is_set_literal(text):
        return None
    core = text.strip()
    inner = normalize_superscripts(core[1:-1])
    return "\\{" + inner + "\\}"
def _brace_blocked(text: str, index: int) -> bool:
    cursor = index - 1
    while cursor >= 0 and text[cursor] in " \t\r\n":
        cursor -= 1
    if cursor < 0:
        return False
    char = text[cursor]
    if char in _BRACE_BLOCKERS:
        return True
    return char.isascii() and char.isalnum()
def set_literal_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    if not isinstance(text, str) or "{" not in text:
        return spans
    index = 0
    length = len(text)
    while index < length:
        if text[index] != "{":
            index += 1
            continue
        if _brace_blocked(text, index):
            end = _matching_group(text, index)
            index = end if end is not None else index + 1
            continue
        end = _matching_group(text, index)
        if end is None:
            index += 1
            continue
        if is_set_literal(text[index:end]):
            spans.append((index, end))
            index = end
            continue
        index += 1
    return spans
def normalize_set_braces(text: str) -> str:
    if not isinstance(text, str) or "{" not in text:
        return text
    pieces: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        if text[index] != "{":
            pieces.append(text[index])
            index += 1
            continue
        end = _matching_group(text, index)
        if _brace_blocked(text, index):
            if end is not None:
                pieces.append(text[index:end])
                index = end
            else:
                pieces.append(text[index])
                index += 1
            continue
        if end is None:
            pieces.append(text[index])
            index += 1
            continue
        candidate = text[index:end]
        if is_set_literal(candidate):
            pieces.append(normalize_set_literal(candidate) or candidate)
        else:
            pieces.append(candidate)
        index = end
    return "".join(pieces)
def normalize_math_content(text: str) -> str:
    if not isinstance(text, str) or not text:
        return text
    return normalize_set_braces(normalize_superscripts(text))
__all__ = ["is_bare_coordinate", "normalize_coordinate", "split_sentence_tail",
           "split_parallel", "coordinate_spans", "wrap_coordinates",
           "is_bare_interval", "normalize_interval", "interval_spans",
           "normalize_superscripts", "is_set_literal", "normalize_set_literal",
           "set_literal_spans", "normalize_set_braces",
           "normalize_math_content"]
