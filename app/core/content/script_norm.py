"""指数幂分式与对立事件上划线的排版归一。

主公 2026-12-27 拍板：
- 指数（上标）里的分式统一写成 ``\\frac{分子}{分母}``（``^{n/10}``、
  ``^{\\dfrac{1}{2}}``、``^{\\tfrac{1}{2}}`` 等 → ``^{\\frac{n}{10}}`` /
  ``^{\\frac{1}{2}}``）；
- 对立事件的上划线统一写成 ``\\overline{A}``（``\\bar{A}``、``\\bar A``、
  ``\\bar{AB}`` 等 → ``\\overline{...}``）。

两条规则都只做写法归一，不改变语义，幂等；只处理数学公式里的指数幂，
不碰普通文本里的分式/日期/URL，不碰下标（如 ``\\log_{\\frac{1}{2}}``）。
"""
from __future__ import annotations

import re
from typing import Any

__all__ = [
    "normalize",
    "normalize_exponents",
    "normalize_overline",
]

_FRACTION_COMMANDS = frozenset({"dfrac", "tfrac"})
_SPACE_COMMANDS = frozenset({
    ",", ";", ":", "!", " ", "quad", "qquad", "enspace", "thinspace",
    "negthinspace", "medspace", "thickspace",
})
_SLASH_OPERAND = (
    r"(?:"
    r"\([^()]*\)"
    r"|\\[A-Za-z]+(?:\{[^{}]*\})?"
    r"|\{[^{}]*\}"
    r"|-?\d+(?:\.\d+)?"
    r"|-?[A-Za-z](?:_(?:\{[^{}]*\}|[A-Za-z0-9]))?"
    r")"
)
_SLASH_RE = re.compile(
    r"(?<![A-Za-z0-9_\\/])"
    r"(?P<num>" + _SLASH_OPERAND + r")"
    r"\s*/\s*"
    r"(?P<den>" + _SLASH_OPERAND + r")"
    r"(?![A-Za-z0-9_/])"
)


def _style() -> Any:
    from app.core.content import latex_style_dict
    return latex_style_dict


def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < span_end and end > span_start
               for span_start, span_end in spans)


def _is_date_like(num: str, den: str) -> bool:
    left = num.lstrip("-")
    right = den.lstrip("-")
    if not (left.isdigit() and right.isdigit()):
        return False
    if len(left) == 4 and len(right) <= 2:
        return True
    return False


def _skip_leading_spacing(content: str) -> tuple[int, bool]:
    """返回 (跳过后的起点, 是否全是空白/间距命令)。"""
    style = _style()
    index = 0
    length = len(content)
    while index < length:
        char = content[index]
        if char.isspace() or char == "~":
            index += 1
            continue
        if char == "\\":
            name, tail = style.read_command(content, index)
            if name in _SPACE_COMMANDS:
                index = tail
                continue
            if name is None and content[index + 1:index + 2] in _SPACE_COMMANDS:
                index += 2
                continue
        break
    return index, index < length


def _convert_fraction_commands(content: str, protected: list[tuple[int, int]]) -> str:
    r"""指数内 \dfrac / \tfrac → \frac（已有的 \frac 保持）。"""
    style = _style()
    pieces: list[str] = []
    index = 0
    length = len(content)
    while index < length:
        char = content[index]
        if char != "\\":
            pieces.append(char)
            index += 1
            continue
        name, tail = style.read_command(content, index)
        if name in _FRACTION_COMMANDS and not _overlaps(index, tail, protected):
            pieces.append("\\frac")
        else:
            pieces.append(content[index:tail])
        index = tail
    return "".join(pieces)


def _convert_slash_fractions(content: str, protected: list[tuple[int, int]]) -> str:
    """指数内简单斜线分式 a/b → \\frac{a}{b}（已有的吃不下就不动）。"""
    def repl(match: re.Match[str]) -> str:
        if _overlaps(match.start(), match.end(), protected):
            return match.group(0)
        num = match.group("num").strip()
        den = match.group("den").strip()
        if not num or not den or _is_date_like(num, den):
            return match.group(0)
        sign = ""
        while num.startswith("-"):
            sign += "-"
            num = num[1:]
        if not num:
            return match.group(0)
        return sign + "\\frac{" + num + "}{" + den + "}"

    return _SLASH_RE.sub(repl, content)


def _rewrite_exponent_content(content: str) -> str:
    style = _style()
    if not content:
        return content
    # 先处理指数内部的嵌套指数（如 ^{(x^{1/2})}）
    content = _normalize_powers(content)
    protected = style._protected_spans(content)
    content = _convert_fraction_commands(content, protected)
    content = _convert_slash_fractions(content, protected)
    protected = style._protected_spans(content)
    skip, has_more = _skip_leading_spacing(content)
    if skip and has_more and not _overlaps(0, skip, protected):
        rest = content[skip:]
        if rest.startswith("\\frac{") or rest.startswith("\\frac "):
            content = rest
    return content


def _normalize_powers(text: str) -> str:
    style = _style()
    if "^" not in text:
        return text
    protected = style._protected_spans(text)
    out: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        start_span = next(((a, b) for a, b in protected if a <= index < b), None)
        if start_span is not None:
            out.append(text[index:start_span[1]])
            index = start_span[1]
            continue
        if text[index] != "^":
            out.append(text[index])
            index += 1
            continue
        j = index + 1
        while j < length and text[j].isspace():
            j += 1
        if j < length and text[j] == "{":
            end = style.match_group(text, j)
            if end and end <= length and end > j + 1 and text[end - 1] == "}":
                inner = text[j + 1:end - 1]
                updated = _rewrite_exponent_content(inner)
                if updated != inner:
                    out.append("^{" + updated + "}")
                else:
                    out.append(text[index:end])
                index = end
                continue
        out.append("^")
        index += 1
    return "".join(out)


def normalize_exponents(text: Any) -> str:
    if not isinstance(text, str) or "^" not in text:
        return text if isinstance(text, str) else ""
    style = _style()
    pieces: list[str] = []
    cursor = 0
    for start, end, unclosed in style.math_spans(text):
        if unclosed:
            continue
        delim = "$$" if text.startswith("$$", start) else "$"
        inner = text[start + len(delim):end - len(delim)]
        updated = _normalize_powers(inner)
        if updated == inner:
            continue
        pieces.append(text[cursor:start])
        pieces.append(delim + updated + delim)
        cursor = end
    if not pieces:
        return text
    pieces.append(text[cursor:])
    return "".join(pieces)


def normalize_overline(text: Any) -> str:
    """\\bar{A} / \\bar A / \\bar{AB} → \\overline{...}，\\overline 保持幂等。"""
    if not isinstance(text, str) or "\\bar" not in text:
        return text if isinstance(text, str) else ""
    style = _style()
    protected = style._protected_spans(text)
    pieces: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        start_span = next(((a, b) for a, b in protected if a <= index < b), None)
        if start_span is not None:
            pieces.append(text[index:start_span[1]])
            index = start_span[1]
            continue
        char = text[index]
        if char != "\\":
            pieces.append(char)
            index += 1
            continue
        name, tail = style.read_command(text, index)
        if name != "bar":
            pieces.append(text[index:tail])
            index = tail
            continue
        j = tail
        while j < length and text[j].isspace():
            j += 1
        if j < length and text[j] == "{":
            end = style.match_group(text, j)
            if end and end <= length and end > j + 1 and text[end - 1] == "}":
                inner = text[j + 1:end - 1]
                inner = normalize_overline(inner)
                if inner.strip():
                    pieces.append("\\overline{" + inner + "}")
                    index = end
                    continue
            pieces.append("\\bar")
            index = tail
            continue
        if j < length and ((text[j].isascii() and text[j].isalnum()) or text[j] == "\\"):
            if text[j] == "\\":
                sub_name, sub_tail = style.read_command(text, j)
                if sub_name is None:
                    pieces.append("\\bar")
                    index = tail
                    continue
                operand = text[j:sub_tail]
                pieces.append("\\overline{" + operand + "}")
                index = sub_tail
                continue
            pieces.append("\\overline{" + text[j] + "}")
            index = j + 1
            continue
        pieces.append("\\bar")
        index = tail
    return "".join(pieces)


def normalize(text: Any) -> tuple[str, bool, list[str]]:
    """统一入口：返回 (text, changed, rules)。"""
    if not isinstance(text, str):
        return "", False, []
    original = text
    rules: list[str] = []
    updated = normalize_overline(text)
    if updated != text:
        text = updated
        rules.append("overline")
    updated = normalize_exponents(text)
    if updated != text:
        text = updated
        rules.append("exponent_frac")
    return text, text != original, rules
