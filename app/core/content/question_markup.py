from __future__ import annotations
import re
from typing import Any
from app.core.content import latex_style_dict, question_rules
def normalize_labels(text: str) -> str:
    """题头罗马小问标号统一：小写 ``$(i)$``、大写 ``$(\\mathrm{I})$``。

    规则单源在 :mod:`app.core.content.question_rules`：只认题头位置，
    正文引用与原数学段保持不动；旧的大写/Unicode/公式包裹变体全部兼容。
    """
    return question_rules.normalize_roman_labels(text)


_SLOT_CMD_RE = re.compile(
    r"\\(?:fillin|paren)(?![A-Za-z])\*?(?:\[[^\]]*\])?(?:\{[^{}]*\})?")
_PUNCT_ONLY_RE = re.compile(r"^[。．.；;：:！!？?，,、]+$")
def _unwrap_slots_in_span(inner: str) -> str:
    matches = list(_SLOT_CMD_RE.finditer(inner))
    if not matches:
        return inner
    tokens: list[tuple[str, str]] = []
    pos = 0
    for match in matches:
        tokens.append(("gap", inner[pos:match.start()]))
        tokens.append(("slot", match.group(0)))
        pos = match.end()
    tokens.append(("gap", inner[pos:]))
    out: list[tuple[str, str]] = []
    for kind, value in tokens:
        if kind == "slot":
            out.append(("slot", value))
            continue
        core = value.strip()
        if not core:
            continue
        if _PUNCT_ONLY_RE.match(core):
            out.append(("punct", core))
        elif "\n" in core:
            out.append(("text", core))
        else:
            out.append(("math", core))
    parts: list[str] = []
    prev: str | None = None
    for kind, value in out:
        piece = "$" + value + "$" if kind == "math" else value
        if prev is not None and not (kind == "punct" or prev == "punct"):
            parts.append(" ")
        parts.append(piece)
        prev = kind
    return "".join(parts)
def unwrap_slots_from_math(text: str) -> str:
    if "\\fillin" not in text and "\\paren" not in text:
        return text
    spans = latex_style_dict.math_spans(text)
    if not spans:
        return text
    pieces: list[str] = []
    cursor = 0
    changed = False
    for start, end, unclosed in spans:
        if unclosed:
            continue
        delim = "$$" if text.startswith("$$", start) else "$"
        inner = text[start + len(delim): end - len(delim)]
        if not _SLOT_CMD_RE.search(inner):
            continue
        pieces.append(text[cursor:start])
        pieces.append(_unwrap_slots_in_span(inner))
        cursor = end
        changed = True
    if not changed:
        return text
    pieces.append(text[cursor:])
    return "".join(pieces)
_IMAGE_TOKEN = r"!\[[^\]]*\]\([^)]*\)|<img\b[^>]*>|@@JZOIMG\d+@@"
_DOLLAR_IMAGE_MATH = re.compile(
    r"\$([ \t]*(?:" + _IMAGE_TOKEN + r")[ \t]*)\$([^$\n]+)\$", re.I)
_UNCLOSED_BEFORE_LETTER = re.compile(
    r"(\$[^$\n]*[^$\s][^$\n]*),[ \t]*\$([A-Z])\$")
_LIST_EXTRA_DOLLAR = re.compile(r"([,，][ \t]*[A-Za-z]+)\$[ \t]+\$")
_TRAILING_STRAY_DOLLAR = re.compile(
    r"([。．.；;：:！!？?，,、])\$[ \t]*(?=\n|$)")
def repair_unmatched_dollars(text: str) -> str:
    if not isinstance(text, str) or "$" not in text:
        return text
    out = text
    for rewrite in (
        lambda value: _DOLLAR_IMAGE_MATH.sub(
            lambda m: m.group(1) + "$" + m.group(2) + "$", value),
        lambda value: _UNCLOSED_BEFORE_LETTER.sub(r"\1, \2$", value),
        lambda value: _LIST_EXTRA_DOLLAR.sub(r"\1 $", value), ):
        if out.count("$") % 2 == 1:
            out = rewrite(out)
    if out.count("$") % 2 == 1:
        trimmed = _TRAILING_STRAY_DOLLAR.sub(r"\1", out)
        if trimmed != out:
            out = trimmed
    return out
_VEC_TOKEN = r"(?:\\vec\{[^{}]+\}|\\overrightarrow\{[A-Za-z]+\})"
_VEC_MULTI_RE = re.compile(r"\\vec[ \t]*\{([A-Z]{2,})\}")
_OVERARROW_SPACE_RE = re.compile(
    r"\\overrightarrow[ \t]*\{[ \t]*([A-Za-z](?:[ \t]+[A-Za-z])*)[ \t]*\}")
# 单个字母的向量统一用 \vec：\overrightarrow{a} → \vec{a}（两字母 AB 等保留 \overrightarrow）。
_OVERARROW_SINGLE_RE = re.compile(
    r"\\overrightarrow[ \t]*\{[ \t]*([A-Za-z])[ \t]*\}")
_VEC_BRACE_SPACE_RE = re.compile(r"\\vec[ \t]*\{[ \t]*(.*?)[ \t]*\}")
_VEC_BARE_LETTER_RE = re.compile(r"\\vec[ \t]+([A-Za-z])(?![A-Za-z])")
_SIMPLE_ABS_RE = re.compile(
    r"\\left[ \t]*\|[ \t]*(" + _VEC_TOKEN + r")[ \t]*\\right[ \t]*\|")
_TWO_BAR_ABS_RE = re.compile(r"\|[ \t]*(" + _VEC_TOKEN + r")[ \t]*\|")
def _normalize_vector_span(inner: str) -> str:
    if "\\vec" not in inner and "\\overrightarrow" not in inner \
            and "\\bot" not in inner:
        return inner
    s = _VEC_BARE_LETTER_RE.sub(r"\\vec{\1}", inner)
    s = _VEC_MULTI_RE.sub(r"\\overrightarrow{\1}", s)
    s = _OVERARROW_SPACE_RE.sub(
        lambda m: "\\overrightarrow{" + re.sub(r"[ \t]+", "", m.group(1)) + "}",
        s)
    s = _OVERARROW_SINGLE_RE.sub(r"\\vec{\1}", s)
    s = _VEC_BRACE_SPACE_RE.sub(lambda m: "\\vec{" + m.group(1) + "}", s)
    s = re.sub(r"\\bot(?![A-Za-z])", r"\\perp", s)
    s = _SIMPLE_ABS_RE.sub(r"|\1|", s)
    s = _TWO_BAR_ABS_RE.sub(r"|\1|", s)
    return s
def normalize_vectors(text: str) -> str:
    if not isinstance(text, str) or (
            "\\vec" not in text and "\\overrightarrow" not in text
            and "\\bot" not in text):
        return text
    if text.count("$") % 2 == 1:
        return text
    spans = latex_style_dict.math_spans(text)
    if not spans:
        return text
    pieces: list[str] = []
    cursor = 0
    changed = False
    for start, end, unclosed in spans:
        if unclosed:
            continue
        delim = "$$" if text.startswith("$$", start) else "$"
        inner = text[start + len(delim): end - len(delim)]
        updated = _normalize_vector_span(inner)
        if updated == inner:
            continue
        pieces.append(text[cursor:start])
        pieces.append(delim + updated + delim)
        cursor = end
        changed = True
    if not changed:
        return text
    pieces.append(text[cursor:])
    return "".join(pieces)
_PROB_CONTEXT_RE = re.compile(
    r"事件|概率|对立|互斥|相互独立|独立重复|随机|样本空间|样本点|样本|试验|"
    r"P\s*(?:\\(?:left|Big|big|Bigg|bigg|Bigl|bigl|Bigr|bigr)\s*)?\(" )
_BAR_BRACE_RE = re.compile(
    r"\\bar\s*\{\s*(?:\{\s*([^{}]*?)\s*\}|([^{}]*?))\s*\}")
_EVENT_EXPR_RE = re.compile(
    r"^[A-Z](?:[A-Z0-9_{} \t]|\\(?:cup|cap|bigcup|bigcap)(?![A-Za-z]))*$")
def normalize_event_complements(text: str) -> str:
    if not isinstance(text, str) or "\\bar" not in text:
        return text
    if not _PROB_CONTEXT_RE.search(text):
        return text
    def replace(match: re.Match[str]) -> str:
        inner = (match.group(1) if match.group(1) is not None
                 else (match.group(2) or "")).strip()
        if not inner or not _EVENT_EXPR_RE.match(inner):
            return match.group(0)
        inner = re.sub(r"[ \t]+", " ", inner).strip()
        return "\\overline{" + inner + "}"
    return _BAR_BRACE_RE.sub(replace, text)
_UNICODE_SUBSCRIPTS = "₀₁₂₃₄₅₆₇₈₉"
_TRI_POINT = (
    r"[A-Z](?:['′]|[_^](?:\{[^{}]+\}|[0-9]+|[a-z])|["
    + _UNICODE_SUBSCRIPTS + r"]+)*" )
_TRI_POINTS = r"(?:" + _TRI_POINT + r"){3}(?![A-Za-z_])"
_RT_TRI_HEAD = (
    r"(?:\\mathrm\{Rt\}"
    r"|\\mathrm\{R\}[ \t]*\\,[ \t]*\\mathrm\{t\}"
    r"|R[ \t]*\\,[ \t]*\\mathrm\{t\}"
    r"|(?<![A-Za-z])Rt)" )
_TRIANGLE_RE = re.compile(
    r"(?P<rt>" + _RT_TRI_HEAD + r"[ \t]*)?"
    r"(?:(?:△|三角形|Δ)[ \t]*|\\Delta\s*)"
    r"(?P<pts>" + _TRI_POINTS + r")")
_RT_TRI_COMMAND_RE = re.compile(
    _RT_TRI_HEAD + r"[ \t]*(?:"
    r"_\{\\triangle[ \t]*(?P<inner>[^{}]*)\}"
    r"|_\{?\\triangle\}?"
    r"|\\triangle)"
    r"[ \t]*(?P<pts>" + _TRI_POINTS + r")?" )
_BROKEN_RT_TRI_RE = re.compile(
    r"(?P<lead>\$?)" + _RT_TRI_HEAD + r"[ \t]*\$(?P<gap>[ \t]*)(?P<open>\$?)"
    r"\\triangle[ \t]*(?P<pts>" + _TRI_POINTS + r")[ \t]*\$" )
_SPLIT_RT_TRI_RE = re.compile(
    r"\$" + _RT_TRI_HEAD + r"[ \t]*[△Δ]\$[ \t]*\$(?P<pts>[^$\n]+)\$" )
def _overlaps_protected(start: int, end: int,
                        spans: list[tuple[int, int]]) -> bool:
    return any(start < span_end and end > span_start
               for span_start, span_end in spans)
def _format_triangle_points(points: str) -> str:
    def unicode_sub(match: re.Match[str]) -> str:
        digits = "".join(
            str(_UNICODE_SUBSCRIPTS.index(char)) for char in match.group(0))
        return "_{" + digits + "}"
    points = re.sub("[" + _UNICODE_SUBSCRIPTS + "]+", unicode_sub, points)
    points = re.sub(r"_([0-9]+)(?!\})", r"_{\1}", points)
    return re.sub(r"_([a-z])(?!\})", r"_{\1}", points)
def _triangle_repl(match: re.Match[str]) -> str:
    prefix = "\\mathrm{Rt}" if match.group("rt") else ""
    return prefix + "\\triangle " + _format_triangle_points(match.group("pts"))
def _replace_unprotected(pattern: re.Pattern[str], text: str,
                         replace) -> str:
    protected = latex_style_dict._protected_spans(text)
    pieces: list[str] = []
    cursor = 0
    changed = False
    for match in pattern.finditer(text):
        if _overlaps_protected(match.start(), match.end(), protected):
            continue
        replacement = replace(match)
        if replacement == match.group(0):
            continue
        pieces.append(text[cursor:match.start()])
        pieces.append(replacement)
        cursor = match.end()
        changed = True
    if not changed:
        return text
    pieces.append(text[cursor:])
    return "".join(pieces)
def _rewrite_command_triangle(match: re.Match[str]) -> str:
    inner = (match.group("inner") or "").strip()
    pts = match.group("pts") or ""
    raw = (inner + pts) if (inner and pts) else (inner or pts)
    if not raw or not re.fullmatch(_TRI_POINTS, raw):
        return match.group(0)
    return "Rt△" + _format_triangle_points(raw)
def _rewrite_broken_triangle(match: re.Match[str]) -> str:
    return "Rt△" + _format_triangle_points(match.group("pts"))
def _rewrite_split_triangle(match: re.Match[str]) -> str:
    pts = match.group("pts").strip()
    if (not re.fullmatch(r"[A-Za-z0-9_^{}\\,.'′’ \t]+", pts)
            or len(re.findall(r"[A-Z]", pts)) < 2):
        return match.group(0)
    return "$\\mathrm{Rt}\\triangle " + pts + "$"
def _triangle_segment(text: str, start: int, end: int,
                      matches: list[re.Match[str]]) -> str:
    if not matches:
        return text[start:end]
    pieces: list[str] = []
    cursor = start
    for match in matches:
        pieces.append(text[cursor:match.start()])
        pieces.append(_triangle_repl(match))
        cursor = match.end()
    pieces.append(text[cursor:end])
    return "".join(pieces)
def _insert_before_math_close(segment: str, extra: str, delim: str) -> str:
    return segment[:-len(delim)] + extra + delim
def _rewrite_triangle_gap(text: str, start: int, end: int,
                          matches: list[re.Match[str]],
                          pieces: list[str], prev_delim: str | None,
                          next_delim: str | None) -> tuple[str, str]:
    out: list[str] = []
    prefix = ""
    cursor = start
    index = 0
    while index < len(matches):
        run = [matches[index]]
        index += 1
        while index < len(matches) and matches[index].start() == run[-1].end():
            run.append(matches[index])
            index += 1
        run_start, run_end = run[0].start(), run[-1].end()
        at_start = run_start == start
        at_end = run_end == end
        content = "".join(_triangle_repl(match) for match in run)
        out.append(text[cursor:run_start])
        if at_start and at_end and prev_delim and next_delim:
            out.append(" $" + content + "$ ")
        elif at_start and prev_delim:
            pieces[-1] = _insert_before_math_close(
                pieces[-1], content, prev_delim)
        elif at_end and next_delim:
            prefix += content
        else:
            out.append("$" + content + "$")
        cursor = run_end
    out.append(text[cursor:end])
    return "".join(out), prefix
def normalize_triangle_notation(text: Any) -> dict[str, Any]:
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": []}
    original = text
    text = _replace_unprotected(
        _BROKEN_RT_TRI_RE, text, _rewrite_broken_triangle)
    text = _replace_unprotected(
        _SPLIT_RT_TRI_RE, text, _rewrite_split_triangle)
    text = _replace_unprotected(
        _RT_TRI_COMMAND_RE, text, _rewrite_command_triangle)
    spans = latex_style_dict.math_spans(text)
    protected = latex_style_dict._protected_spans(text)
    matches = [match for match in _TRIANGLE_RE.finditer(text)
               if not _overlaps_protected(match.start(), match.end(), protected)]
    pieces: list[str] = []
    cursor = 0
    match_index = 0
    prev_delim: str | None = None
    pending_prefix = ""
    for start, end, unclosed in spans:
        gap_matches: list[re.Match[str]] = []
        while match_index < len(matches) and matches[match_index].start() < start:
            gap_matches.append(matches[match_index])
            match_index += 1
        gap_delim = "$$" if text.startswith("$$", start) else "$"
        gap_text, pending_prefix = _rewrite_triangle_gap(
            text, cursor, start, gap_matches, pieces, prev_delim, gap_delim)
        pieces.append(gap_text)
        inner_matches: list[re.Match[str]] = []
        while match_index < len(matches) and matches[match_index].start() < end:
            inner_matches.append(matches[match_index])
            match_index += 1
        segment = _triangle_segment(text, start, end, inner_matches)
        if pending_prefix:
            if gap_delim == "$$":
                segment = "$$" + pending_prefix + segment[2:]
            else:
                segment = "$" + pending_prefix + segment[1:]
            pending_prefix = ""
        pieces.append(segment)
        cursor = end
        prev_delim = None if unclosed else gap_delim
    tail_matches = matches[match_index:]
    tail_text, pending_prefix = _rewrite_triangle_gap(
        text, cursor, len(text), tail_matches, pieces, prev_delim, None)
    pieces.append(tail_text)
    out = re.sub(r"\\triangle[ \t]{2,}", "\\\\triangle ", "".join(pieces))
    return {"text": out, "changed": out != original,
            "rules": ["symbols"] if out != original else []}
_TEXT_MACRO_HEAD_RE = re.compile(
    r"\\(textbf|textit|emph|text|textrm|textnormal|textsf|texttt)\s*\{")
# OCR 常把公式定界符吃进花括号：\textbf{详解：$}A$选项 → 先把 $ 挪回花括号外。
_MALFORMED_TEXT_MACRO_RE = re.compile(r"\\(textbf|textit|emph)\s*\{([^{}$]*)\$\}")
def _format_text_macro(command: str, inner: str) -> str:
    inner = inner.strip()
    return f"**{inner}**" if command == "textbf" else inner
def _balanced_group_end(text: str, brace: int) -> int:
    depth = 0
    index = brace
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
    return -1
def normalize_text_commands(text: str) -> str:
    """解析里的 ``\\textbf{分析：}`` 转为 ``**分析：**``（数学段内不动）。"""
    if "\\text" not in text and "\\emph" not in text:
        return text
    text = _MALFORMED_TEXT_MACRO_RE.sub(
        lambda m: _format_text_macro(m.group(1), m.group(2)) + "$", text)
    out: list[str] = []
    index = 0
    length = len(text)
    in_math = False
    while index < length:
        char = text[index]
        if char == "\\" and index + 1 < length and text[index + 1] == "$":
            out.append(text[index:index + 2])
            index += 2
            continue
        if char == "$":
            if text.startswith("$$", index):
                out.append("$$")
                index += 2
            else:
                out.append("$")
                index += 1
            in_math = not in_math
            continue
        if not in_math and char == "\\":
            match = _TEXT_MACRO_HEAD_RE.match(text, index)
            if match:
                brace = match.end() - 1
                end = _balanced_group_end(text, brace)
                if end > 0:
                    inner = text[brace + 1:end - 1]
                    lead = trail = ""
                    if inner.endswith("$"):
                        inner, trail = inner[:-1], "$"
                    if inner.startswith("$"):
                        inner, lead = inner[1:], "$"
                    if inner.strip():
                        out.append(lead + _format_text_macro(match.group(1), inner) + trail)
                        index = end
                        continue
                else:
                    # OCR 丢了右花括号：只把行首「详解：」这类短标签加粗，其余正文原样保留。
                    head = text[brace + 1:brace + 20]
                    colon = re.search(r"[：:]", head.split("\n", 1)[0])
                    if colon and colon.start() <= 10:
                        stop = brace + 1 + colon.end()
                        out.append(_format_text_macro(
                            match.group(1), text[brace + 1:stop]))
                        index = stop
                    else:
                        index = match.end()
                    continue
        out.append(char)
        index += 1
    return "".join(out)
def _circled_char(raw: str) -> str | None:
    value = re.sub(
        r"\\(?:mathrm|mathbf|text|rm)\s*\{([^{}]*)\}", r"\1", raw).strip()
    if value.isdigit():
        number = int(value)
        if number == 0:
            return "⓪"
        if 1 <= number <= 20:
            return chr(0x2460 + number - 1)
        if 21 <= number <= 35:
            return chr(0x3251 + number - 21)
        if 36 <= number <= 50:
            return chr(0x32B1 + number - 36)
        return None
    if len(value) == 1 and "A" <= value <= "Z":
        return chr(0x24B6 + ord(value) - ord("A"))
    if len(value) == 1 and "a" <= value <= "z":
        return chr(0x24D0 + ord(value) - ord("a"))
    return None
def normalize_circled_numbers(text: str) -> str:
    """循环圈号 ``\\textcircled{2}`` / ``\\textcircled 2`` → Unicode ``②``（MathJax 不认）。"""
    if not isinstance(text, str) or "\\textcircled" not in text:
        return text
    out: list[str] = []
    cursor = 0
    length = len(text)
    while True:
        start = text.find("\\textcircled", cursor)
        if start < 0:
            break
        out.append(text[cursor:start])
        probe = start + len("\\textcircled")
        if probe < length and text[probe].isalpha():
            out.append(text[start:probe])
            cursor = probe
            continue
        while probe < length and text[probe] in " \t":
            probe += 1
        char = None
        end = probe
        if probe < length and text[probe] == "{":
            end = _balanced_group_end(text, probe)
            if end > 0:
                char = _circled_char(text[probe + 1:end - 1])
        elif probe < length and text[probe].isalnum():
            char = _circled_char(text[probe])
            end = probe + 1
        if char:
            out.append(char)
            cursor = end
        else:
            out.append(text[start:max(end, probe)])
            cursor = max(end, probe)
    out.append(text[cursor:])
    return "".join(out)
def normalize_markup(text: str) -> tuple[str, list[str]]:
    rules: list[str] = []
    original = text
    steps = (
        ("labels", normalize_labels),
        ("dollar_delimiter", repair_unmatched_dollars),
        ("answer_slot", unwrap_slots_from_math),
        ("dollar_delimiter", repair_unmatched_dollars),
        ("text_macro", normalize_text_commands),
        ("circled", normalize_circled_numbers),
        ("vector", normalize_vectors),
        ("complement", normalize_event_complements), )
    for _ in range(3):
        before = text
        for name, step in steps:
            updated = step(text)
            if updated != text:
                if name not in rules:
                    rules.append(name)
                text = updated
        if text == before:
            break
    return text, (rules if text != original else [])
__all__ = [
    "normalize_labels",
    "unwrap_slots_from_math",
    "repair_unmatched_dollars",
    "normalize_vectors",
    "normalize_event_complements",
    "normalize_triangle_notation",
    "normalize_text_commands",
    "normalize_circled_numbers",
    "normalize_markup", ]
