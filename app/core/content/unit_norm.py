"""数值＋单位归一：纯函数、确定性、可整块下架。

多字符/符号单位整段进公式，中文单位留文本并连一个不断行空格；范围/公差/尺寸按
定死口径；单字母只看题内角色与局部量词的维度交集，冲突或维度不符只记 pending。
已有公式、``\\text``、URL、代码、题号、日期与百分位统计名词不动；一个开关关掉即旧行为。
"""

from __future__ import annotations

import re
import unicodedata
from collections import namedtuple
from typing import Any

from app.core.content.unit_lexicon import (
    CJK_ORDER, PCT_STAT_NOUNS, SINGLE_LETTERS, SYMBOL_LATEX, SYMBOL_ORDER,
    dimension_evidence, latex_unit, letter_dimension, math_expr)

__all__ = ["ENABLE_UNIT_NORM", "build_symbols", "normalize_text", "normalize_question"]

ENABLE_UNIT_NORM = True
NBSP = "\u00a0"
_SPACES = " \t" + NBSP + "\u3000"
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
# 公式体是纯数字（可带正负号）时才允许把后面的裸单位吸进公式。
_QUANTITY_BODY = re.compile(r"[+\-\u2212]?\d+(?:\.\d+)?")
_SIGNS = "+-\u2212"
_CONNECTORS = "-–~～"
_CN_CONNECTORS = "至到"

# 题内单字母角色：scalar / function / point / statistic。
_SCALAR_RES = (re.compile(r"已知\s*([A-Za-z])\s*[<>≤≥≠=]"), re.compile(r"设\s*([A-Za-z])\s*为"),
               re.compile(r"(?<![A-Za-z])([A-Za-z])\s*(?:∈|\\in)\s*(?:R|\\mathbb\{R\})"))
_FUNCTION_RE = re.compile(r"(?<![A-Za-z\\])([A-Za-z])[ \t]*\(")
_POINT_RES = (re.compile(r"点\s*([A-Z])"), re.compile(r"(?:\\triangle|△)\s*([A-Z])"),
              re.compile(r"线段\s*([A-Z])"))
_STAT_RES = (re.compile(r"方差(?:记为|为)?\s*([A-Za-z])\s*(?:\^\{?2\}?|²)"),
             re.compile(r"标准差\s*(?:记为)?\s*([A-Za-z])"),
             re.compile(r"平均数\s*(?:记为)?\s*([A-Za-z])"))
_ROLE_RES = (("scalar", _SCALAR_RES), ("function", (_FUNCTION_RE,)),
             ("point", _POINT_RES), ("statistic", _STAT_RES))


def build_symbols(context: str) -> dict[str, frozenset[str]]:
    """题内单字母角色表：scalar / function / point / statistic（可多角色）。"""
    if not isinstance(context, str) or not context:
        return {}
    text = context.replace("$", "")
    roles: dict[str, set[str]] = {}
    for role, patterns in _ROLE_RES:
        for pattern in patterns:
            for match in pattern.finditer(text):
                roles.setdefault(match.group(1), set()).add(role)
    return {letter: frozenset(items) for letter, items in roles.items()}


def _is_cjk(char: str) -> bool:
    return bool(char) and unicodedata.east_asian_width(char) in ("W", "F")


def _skip(text: str, index: int) -> int:
    while index < len(text) and text[index] in _SPACES:
        index += 1
    return index


def _number_end(text: str, index: int) -> int:
    match = _NUMBER.match(text, index)
    return match.end() if match else index


def _unary_sign(text: str, pos: int) -> bool:
    """数字前的 +/− 是否负号/正号；前接数字、字母或右括号时按二元运算符留外面。"""
    if pos <= 0:
        return True
    prev = text[pos - 1]
    return not (prev.isascii() and (prev.isalnum() or prev in ")]}"))


def _dollar_end(text: str, index: int) -> int:
    if text.startswith("$$", index):
        end = text.find("$$", index + 2)
        return end + 2 if end > index + 1 else -1
    end = text.find("$", index + 1)
    while end > 0 and text[end - 1] == "\\":
        end = text.find("$", end + 1)
    return end + 1 if end > 0 else -1


def _url_end(text: str, index: int) -> int:
    head = re.match(r"(?:https?|ftp)://|www\.", text[index:], re.IGNORECASE)
    if not head:
        return -1
    cursor = index + head.end()
    while cursor < len(text):
        char = text[cursor]
        if char.isspace() or _is_cjk(char) or char in "\"'<>$`":
            break
        cursor += 1
    return cursor


def _brace_end(text: str, open_index: int) -> int:
    """``open_index`` 指向 ``{``，返回配对 ``}`` 的下标（找不到返回 -1）。"""
    depth = 0
    for cursor in range(open_index, len(text)):
        if text[cursor] == "{" and (cursor == 0 or text[cursor - 1] != "\\"):
            depth += 1
        elif text[cursor] == "}" and (cursor == 0 or text[cursor - 1] != "\\"):
            depth -= 1
            if depth == 0:
                return cursor
    return -1

_ANGLE_CORE = r"(?:\^\{\\circ\}|\\circ|\^\\circ|°)"
_TEMP = re.compile(r"(\d+(?:\.\d+)?)\s*(?:\\,)?\s*" + _ANGLE_CORE
                   + r"\s*(?:\\mathrm\{)?\s*([CF])\}?")
_CELSIUS = re.compile(r"(\d+(?:\.\d+)?)\s*℃")
_ANGLE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:\\,)?\s*" + _ANGLE_CORE
                    + r"(?!\s*(?:\\mathrm\{)?\s*[CF](?![A-Za-z]))")
_MATH_UNIT = re.compile(r"(\d+(?:\.\d+)?)\s*"
                        r"(kg/m\^?\{?3\}?|m/s\^?\{?[23]\}?|km/h|m/s|m\^?\{?[23]\}?|c[mn]\^?\{?[23]\}?)")
_MATH_SIMPLE_UNIT = re.compile(r"(\d+(?:\.\d+)?)\s*(?<![\\A-Za-z])"
                               r"(MPa|kPa|kHz|MHz|km|cm|mm|dm|kg|mg|mL|mol|min|Pa|Hz)(?![A-Za-z(])")
# 已在公式里写成裸 \mathrm 的贴体单位只补细空；Unicode 上标（²/³）直立成 ^{n}。
_MATH_STRICT_UNIT = re.compile(r"(\d+(?:\.\d+)?)\\mathrm\{([A-Za-z0-9/^{}]+)\}")
_MATH_SCRIPT_UNIT = re.compile(r"(\d+(?:\.\d+)?)\s*(m|cm|mm)([\u00b2\u00b3])")
_SCRIPT_N = {"²": "2", "³": "3"}
_PERCENT = re.compile(r"(?<!\\)%")
_TEXT_OPEN = re.compile(r"\\text\s*\{")
# 完整年月日与日期串原样跳过；孤立的「2025年」仍按中文单位加 NBSP。
_DATE_SPAN = re.compile(r"\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日")


def _math_chunk(chunk: str) -> str:
    chunk = _CELSIUS.sub(lambda m: "%s\\,^{\\circ}\\mathrm{C}" % m.group(1), chunk)
    chunk = _TEMP.sub(lambda m: "%s\\,^{\\circ}\\mathrm{%s}" % (m.group(1), m.group(2)), chunk)
    chunk = _ANGLE.sub(lambda m: "%s^\\circ" % m.group(1), chunk)
    chunk = _MATH_SCRIPT_UNIT.sub(
        lambda m: "%s\\,\\mathrm{%s^{%s}}" % (m.group(1), m.group(2), _SCRIPT_N[m.group(3)]), chunk)
    composite = lambda m: "%s\\,\\mathrm{%s}" % (m.group(1), latex_unit(m.group(2)))  # noqa: E731
    chunk = _MATH_UNIT.sub(composite, chunk)
    chunk = _MATH_SIMPLE_UNIT.sub(composite, chunk)
    strict = lambda m: (m.group(0) if m.group(2) not in SYMBOL_LATEX.values()  # noqa: E731
                        else "%s\\,\\mathrm{%s}" % (m.group(1), m.group(2)))
    chunk = _MATH_STRICT_UNIT.sub(strict, chunk)
    return _PERCENT.sub(
        lambda m: ("\\," if m.start() and m.string[m.start() - 1].isdigit() else "") + "\\%",
        chunk)


_LATEX_SPAN = re.compile(r"\\[A-Za-z]+\*?(?:\s*\{[^{}]*\})?|\\.|[{}]")
_VAR_NEIGHBORS = set("=<>≤≥≠≈+−-×÷·*/^_∈∉⊆⊂⊇⊃∩∪,(")


def _variable_letters(text: str,
                      symbols: dict[str, frozenset[str]]) -> frozenset[str]:
    """题内当变量用的拉丁字母：角色表 + 公式里贴着运算符/括号出现的单字母。

    ``unit_norm`` 只在解析/答案字段补公式后调用本函数；像 ``$x g$`` 里的 ``g``
    两侧没有运算符、紧邻的是变量或数字，不会被当成变量；``m=5a/b`` 里的 ``m``
    贴着 ``=`` 会进集合。这样 ``$mg$`` 才能按「变量 m + 单位 g」改写而不是毫摩尔。
    """
    letters = set(symbols or {})
    plain = re.sub(r"\\[A-Za-z]+", " ", str(text or ""))
    for match in re.finditer(r"(?<![A-Za-z])([A-Za-z])(?![A-Za-z])", plain):
        letter = match.group(1)
        before = plain[:match.start()].rstrip()
        after = plain[match.end():].lstrip()
        if before and before[-1].isdigit():
            if not (after and after[0] in _VAR_NEIGHBORS):
                continue
        if ((before and before[-1] in _VAR_NEIGHBORS)
                or (after and after[0] in _VAR_NEIGHBORS)):
            letters.add(letter)
    return frozenset(letters)


def _fix_math_single_units(segment: str, variables: frozenset[str]) -> str:
    """公式内单字母单位：``$10g$`` → ``$10\\,\\mathrm{g}$``、``$x g$`` → ``$x\\,\\mathrm{g}$``。

    只改「不是变量」的单字母单位（``g/m/s/h/t/...``）：数字紧贴、变量后隔空格、
    变量紧贴三种位置；前缀字母必须已在题内当过变量才按「变量×单位」拆开。
    """
    if not segment:
        return segment
    for letter in sorted(SINGLE_LETTERS):
        if letter in variables or letter not in segment:
            continue
        pattern = re.compile(
            r"(?<![A-Za-z0-9_.\\])(?P<num>\d+(?:\.\d+)?)\s*" + letter
            + r"(?![A-Za-z])"
            r"|(?P<var>[A-Za-z])\s*" + letter + r"(?![A-Za-z])")

        def replace(match: re.Match[str]) -> str:
            if match.group("num") is not None:
                return "%s\\,\\mathrm{%s}" % (match.group("num"), letter)
            variable = match.group("var")
            if variable in variables:
                return "%s\\,\\mathrm{%s}" % (variable, letter)
            return match.group(0)

        segment = pattern.sub(replace, segment)
    return segment


def _fix_math_units(chunk: str, variables: frozenset[str]) -> str:
    """跳过 LaTeX 命令本体，只对命令之外的公式文本做单字母单位改写。"""
    pieces: list[str] = []
    cursor = 0
    for match in _LATEX_SPAN.finditer(chunk):
        if match.start() > cursor:
            pieces.append(_fix_math_single_units(chunk[cursor:match.start()], variables))
        pieces.append(match.group(0))
        cursor = match.end()
    pieces.append(_fix_math_single_units(chunk[cursor:], variables))
    return "".join(pieces)


def _normalize_math(body: str, unit_ctx: frozenset[str] | None = None) -> str:
    """公式段内部：跳过 ``\\text{...}``，其余只规整单位写法，不重包。"""
    out: list[str] = []
    index = 0
    while index < len(body):
        if _TEXT_OPEN.match(body, index):
            brace = body.find("{", index)
            end = _brace_end(body, brace) if brace >= 0 else -1
            if end < 0:
                out.append(body[index:])
                break
            out.append(body[index:end + 1])
            index = end + 1
            continue
        nxt = _TEXT_OPEN.search(body, index + 1)
        stop = nxt.start() if nxt else len(body)
        chunk = _math_chunk(body[index:stop])
        if unit_ctx is not None:
            chunk = _fix_math_units(chunk, unit_ctx)
        out.append(chunk)
        index = stop
    return "".join(out)

_Unit = namedtuple("_Unit", "kind token latex end")
_ANGLE_UNITS = (("°C", "C", 2), ("°F", "F", 2), ("℃", "C", 1))


def _unit_at(text: str, pos: int) -> _Unit | None:
    if pos >= len(text):
        return None
    for token, latex, width in _ANGLE_UNITS:
        if text.startswith(token, pos):
            return _Unit("temp", token, latex, pos + width)
    if text.startswith("%", pos):
        cursor = pos + 1
        while cursor < len(text) and text[cursor] in _SPACES:
            cursor += 1
        if any(text.startswith(noun, cursor) for noun in PCT_STAT_NOUNS):
            return None
        nxt = text[pos + 1:pos + 2]
        if nxt and nxt.isascii() and nxt.isalnum():
            return None
        return _Unit("pct", "%", "", pos + 1)
    if text[pos] == "°":
        return _Unit("deg", "°", "", pos + 1)
    for token in SYMBOL_ORDER:
        end = pos + len(token)
        if not text.startswith(token, pos):
            continue
        if end < len(text) and text[end].isascii() and (text[end].isalnum() or text[end] == "_"):
            continue
        if token == "min" and end < len(text) and text[end] == "(":
            continue
        return _Unit("sym", token, SYMBOL_LATEX[token], end)
    for token in CJK_ORDER:
        if text.startswith(token, pos):
            return _Unit("cjk", token, "", pos + len(token))
    letter = text[pos]
    if letter not in SINGLE_LETTERS:
        return None
    token, latex, end = letter, letter, pos + 1
    if end < len(text) and text[end] in "²³":
        token = letter + text[end]
        latex = letter + "^{" + text[end] + "}"
        end += 1
    if end < len(text) and text[end].isascii() and (text[end].isalnum() or text[end] in "_("):
        return None
    if end < len(text) and text[end] == "/" and len(token) == 1:
        return None
    return _Unit("letter", token, latex, end)


def _accepts(unit: _Unit, text: str, start: int, end: int,
             symbols: dict[str, frozenset[str]],
             pending: list[dict[str, Any]] | None) -> bool:
    """多字符单位直接收；单字母要看角色与局部量词的维度交集。"""
    if unit.kind != "letter":
        return True
    letter = unit.token[0]
    roles = symbols.get(letter, frozenset())
    found = dimension_evidence(text, start, end, letter_dimension(unit.token))
    if roles & {"scalar", "statistic"}:
        if found and pending is not None:
            pending.append({"kind": "unit_conflict", "letter": letter, "token": text[start:end],
                            "roles": sorted(roles), "evidence": found[0]})
        return False
    if not found:
        return False
    if letter_dimension(unit.token) & found[1]:
        return True
    if pending is not None:
        pending.append({"kind": "unit_dim_mismatch", "letter": letter,
                        "token": text[start:end], "unit_dim": sorted(letter_dimension(unit.token)),
                        "evidence": found[0], "evidence_dim": sorted(found[1])})
    return False


def _single(number: str, unit: _Unit) -> str:
    if unit.kind == "cjk":
        return number + NBSP + unit.token
    return "$" + number + math_expr(unit) + "$"


def _absorb_unit(text: str, chunk: str, start: int, end: int,
                 symbols: dict[str, frozenset[str]],
                 pending: list[dict[str, Any]] | None) -> tuple[str, int]:
    r"""公式段结束处紧跟的裸单位吸进公式：$3$ cm → $3\,\mathrm{cm}$。

    只处理公式体是纯数字的行内段；$x=1$ m 这类变量式原样保留。
    中文单位不进公式，退成正文＋不断行空格。
    """
    if not chunk.startswith("$") or chunk.startswith("$$") or not chunk.endswith("$"):
        return chunk, end
    body = chunk[1:-1].strip()
    if not _QUANTITY_BODY.fullmatch(body):
        return chunk, end
    unit = _unit_at(text, _skip(text, end))
    if unit is None or not _accepts(unit, text, start, unit.end, symbols, pending):
        return chunk, end
    return _single(body, unit), unit.end


def _range(left: str, right: str, unit: _Unit, connector: str,
           left_has_unit: bool) -> str:
    if unit.kind == "cjk":
        if left_has_unit:
            return left + NBSP + unit.token + " " + connector + " " + right + NBSP + unit.token
        gap = " " if connector in _CN_CONNECTORS or unit.token != "年" else ""
        return left + gap + connector + gap + right + NBSP + unit.token
    if connector in _CN_CONNECTORS:
        return "$" + left + "$ " + connector + " $" + right + math_expr(unit) + "$"
    return "$" + left + "\\sim" + right + math_expr(unit) + "$"


def _tolerance(left: str, right: str, unit: _Unit) -> str:
    if unit.kind == "cjk":
        return left + "±" + right + NBSP + unit.token
    return "$" + left + "\\pm" + right + math_expr(unit) + "$"


def _dimension(left: str, right: str, unit1: _Unit, unit2: _Unit) -> str:
    if unit1.kind == "cjk" or unit2.kind == "cjk":
        return left + NBSP + unit1.token + "×" + right + NBSP + unit2.token
    return "$" + left + math_expr(unit1) + "\\times" + right + math_expr(unit2) + "$"


def _connector(text: str, pos: int) -> tuple[str, int] | None:
    if pos < len(text) and (text[pos] in _CN_CONNECTORS
                            or (text[pos] in _CONNECTORS and not text.startswith("--", pos))):
        return text[pos], pos + 1
    return None


def _second(text: str, at: int) -> tuple[str, _Unit] | None:
    """``at`` 起取「数值＋单位」；缺任一返回 None。"""
    start = _skip(text, at)
    end = _number_end(text, start)
    unit = _unit_at(text, _skip(text, end)) if end > start else None
    return (text[start:end], unit) if unit else None


def _hit(second: tuple[str, _Unit] | None, text: str, index: int,
         symbols: dict[str, frozenset[str]],
         pending: list[dict[str, Any]] | None) -> bool:
    return bool(second) and _accepts(second[1], text, index, second[1].end, symbols, pending)


def _try_quantity(text: str, index: int, symbols: dict[str, frozenset[str]],
                  pending: list[dict[str, Any]] | None) -> tuple[str, int] | None:
    start = index
    sign = ""
    if text[index] in _SIGNS:
        sign, start = text[index], index + 1
    first_end = _number_end(text, start)
    if first_end <= start:
        return None
    first = sign + text[start:first_end]
    pos = _skip(text, first_end)
    if pos < len(text) and text[pos] == "±":
        second = _second(text, pos + 1)
        if _hit(second, text, index, symbols, pending):
            return _tolerance(first, second[0], second[1]), second[1].end
        return None
    connector = _connector(text, pos)
    if connector:
        second = _second(text, connector[1])
        if _hit(second, text, index, symbols, pending):
            return _range(first, second[0], second[1], connector[0], False), second[1].end
        return None
    unit = _unit_at(text, pos)
    if unit is None or not _accepts(unit, text, index, unit.end, symbols, pending):
        return None
    after = _skip(text, unit.end)
    if text.startswith("×", after):
        second = _second(text, after + 1)
        if second and second[1].kind != "letter" and _hit(second, text, index, symbols, pending):
            return _dimension(first, second[0], unit, second[1]), second[1].end
    connector = _connector(text, after)
    if connector:
        second = _second(text, connector[1])
        if (second and second[1].kind == unit.kind and second[1].token == unit.token
                and _hit(second, text, index, symbols, pending)):
            return _range(first, second[0], unit, connector[0], True), second[1].end
    return _single(first, unit), unit.end


def _di_span_end(text: str, index: int) -> int:
    """``第3～5题``／``第3页``：整段原样跳过，内层数字不再动；``0`` 表不是第N。"""
    cursor = index - 1
    while cursor >= 0 and text[cursor] in _SPACES:
        cursor -= 1
    if cursor < 0 or text[cursor] != "第":
        return 0
    end = _number_end(text, index)
    cursor = _skip(text, end)
    connector = _connector(text, cursor)
    if connector:
        second = _skip(text, connector[1])
        second_end = _number_end(text, second)
        if second_end > second:
            end = second_end
            cursor = _skip(text, second_end)
    for token in CJK_ORDER:
        if text.startswith(token, cursor):
            return cursor + len(token)
    return end


def _protected(text: str, index: int,
               unit_ctx: frozenset[str] | None = None
               ) -> tuple[str, int] | None:
    """``$...$``／代码／URL／``\\text{}``／日期整段原样跳过；公式段内部顺带规整。"""
    char = text[index]
    if text.startswith("\\$", index):
        end = text.find("\\$", index + 2)
        return (("\\$" + _math_chunk(text[index + 2:end]) + "\\$", end + 2)
                if end > index + 2 else ("\\$", index + 2))
    if char == "$":
        end = _dollar_end(text, index)
        if end > 0:
            width = 2 if text.startswith("$$", index) else 1
            return (text[index:index + width]
                    + _normalize_math(text[index + width:end - width], unit_ctx)
                    + text[end - width:end]), end
        return None
    if char == "`":
        end = text.find("`", index + 1)
        return (text[index:end + 1], end + 1) if end > 0 else None
    end = _url_end(text, index)
    if end > index:
        return text[index:end], end
    if _TEXT_OPEN.match(text, index):
        brace = text.find("{", index)
        end = _brace_end(text, brace) if brace >= 0 else -1
        return (text[index:end + 1], end + 1) if end > 0 else None
    if char.isdigit() and char.isascii() and (date := _DATE_SPAN.match(text, index)):
        return date.group(), date.end()
    return None


def normalize_text(text: str, symbols: dict[str, frozenset[str]] | None = None,
                   pending: list[dict[str, Any]] | None = None,
                   unit_ctx: frozenset[str] | None = None) -> str:
    """单段正文归一；已有公式段只整理内部写法，不重复包。"""
    if not ENABLE_UNIT_NORM or not isinstance(text, str) or not text:
        return text if isinstance(text, str) else ""
    table = symbols if symbols is not None else build_symbols(text)
    out: list[str] = []
    index = 0
    while index < len(text):
        skip = _protected(text, index, unit_ctx)
        if skip:
            piece, end = _absorb_unit(text, skip[0], index, skip[1], table, pending)
            out.append(piece)
            index = end
            continue
        char = text[index]
        if (char in _SIGNS and index + 1 < len(text) and text[index + 1].isascii()
                and text[index + 1].isdigit() and _unary_sign(text, index)):
            found = _try_quantity(text, index, table, pending)
            if found:
                out.append(found[0])
                index = found[1]
                continue
        if char.isdigit() and char.isascii():
            previous = text[index - 1] if index else ""
            at_boundary = not (previous and previous.isascii() and (
                previous.isalnum() or previous in "._^\\"))
            if at_boundary:
                end = _di_span_end(text, index)
                if end:
                    out.append(text[index:end])
                    index = end
                    continue
                found = _try_quantity(text, index, table, pending)
                if found:
                    out.append(found[0])
                    index = found[1]
                    continue
        out.append(char)
        index += 1
    return "".join(out)


def normalize_question(question: Any,
                       pending: list[dict[str, Any]] | None = None) -> Any:
    """处理 stem／solution／solutions[].content／options[].content；answer 不动，返回新 dict。

    有 ``solutions`` 时每条解析走同一变换，并把主解同步回 ``solution``（契约要求一致）。
    """
    if not ENABLE_UNIT_NORM or not isinstance(question, dict):
        return question
    parts = [question[key] for key in ("stem", "solution")
             if isinstance(question.get(key), str)]
    raw_solutions = question.get("solutions")
    if isinstance(raw_solutions, list):
        parts += [item["content"] for item in raw_solutions
                  if isinstance(item, dict) and isinstance(item.get("content"), str)]
    if isinstance(question.get("options"), list):
        parts += [option["content"] for option in question["options"]
                  if isinstance(option, dict) and isinstance(option.get("content"), str)]
    symbols = build_symbols("\n".join(parts))
    unit_ctx = _variable_letters("\n".join(parts), symbols)
    result = dict(question)
    for key in ("stem", "solution"):
        if isinstance(result.get(key), str):
            result[key] = normalize_text(result[key], symbols, pending, unit_ctx)
    if isinstance(raw_solutions, list):
        cleaned_solutions: list[Any] = []
        for item in raw_solutions:
            if isinstance(item, dict):
                item = dict(item)
                if isinstance(item.get("content"), str):
                    item["content"] = normalize_text(
                        item["content"], symbols, pending, unit_ctx)
            cleaned_solutions.append(item)
        result["solutions"] = cleaned_solutions
        entries = [item for item in cleaned_solutions if isinstance(item, dict)]
        if entries:
            primary = next(
                (item for item in entries if item.get("is_primary") is True), entries[0])
            for item in entries:
                item["is_primary"] = item is primary
            if isinstance(primary.get("content"), str) and primary["content"].strip():
                result["solution"] = primary["content"]
    options = result.get("options")
    if isinstance(options, list):
        cleaned: list[Any] = []
        for option in options:
            if isinstance(option, dict):
                option = dict(option)
                if isinstance(option.get("content"), str):
                    option["content"] = normalize_text(
                        option["content"], symbols, pending, unit_ctx)
            cleaned.append(option)
        result["options"] = cleaned
    return result