"""题目文本的版面记号归一：小问标号、作答位拆包、落单 ``$``、向量写法。

纯函数、无 IO；由 ``question_text.normalize_question_notation`` 统一调度，
识别回填（``clean_recognized_text``）与落库收口（``finalize_answer_slots``）
共用这一份实现。所有步骤幂等。
"""

from __future__ import annotations

import re
from typing import Any

from app.core.content import latex_style_dict

# ---------------------------------------------------------------- 小问标号
# 标准写法：全角括号 + Unicode 罗马数字（Ⅰ…Ⅹ）；只改大写罗马标号，
# 阿拉伯数字 (1)/(2) 与小写 (i)/(ii)/(iii) 原样保留。
_UNICODE_ROMAN = "ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ"
_UPPER_ROMAN = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X")
_UPPER_TO_UNICODE = dict(zip(_UPPER_ROMAN, _UNICODE_ROMAN))
# 标准罗马（长式在前）+ Unicode 罗马 + OCR 把 1–3 个 I/L/1 认成罗马（须含 I 或 L）。
_ROMAN_CORE = (
    r"(?:X|IX|VIII|VII|VI|V|IV|III|II|I"
    r"|[ⅩⅨⅧⅦⅥⅤⅣⅢⅡⅠ]|(?=[IL1]*[IL])[IL1]{1,3})"
)
_LABEL_RE = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"(?:\\left[ \t]*)?[（(][ \t]*(?:\$[ \t]*)?"
    r"(?:\\(?:mathrm|text|rm|mathbf|operatorname)[ \t]*\{[ \t]*)?"
    r"(?P<tok>" + _ROMAN_CORE + r")"
    r"[ \t]*\}?[ \t]*(?:\$[ \t]*)?(?:\\right[ \t]*)?[）)]"
)
_CANON_LABEL_RE = re.compile(r"（[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]）")


def _canonical_label(token: str) -> str:
    if token in _UNICODE_ROMAN:
        return "（" + token + "）"
    if token in _UPPER_TO_UNICODE:
        return "（" + _UPPER_TO_UNICODE[token] + "）"
    # OCR 混写（L / IL / LI / LL / LLL / 1I 等）：按字符个数落成 Ⅰ/Ⅱ/Ⅲ。
    return "（" + _UNICODE_ROMAN[len(token) - 1] + "）"


def _math_gap_piece(gap: str) -> str:
    """数学段里夹在标号之间的剩余内容：数字/句读留正文，其余式子仍包 ``$...$``。"""
    stripped = gap.strip()
    if not stripped:
        return " " if gap else ""
    if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?|[,;.，、；。]+", stripped):
        return gap
    if "\n" in stripped:
        return gap
    lead = gap[: len(gap) - len(gap.lstrip())]
    trail = gap[len(gap.rstrip()):]
    return lead + "$" + stripped + "$" + trail


def _extract_math_labels(text: str) -> str:
    spans = latex_style_dict.math_spans(text)
    if not spans or not any(_CANON_LABEL_RE.search(text[s:e])
                            for s, e, _ in spans):
        return text
    pieces: list[str] = []
    cursor = 0
    for start, end, unclosed in spans:
        if unclosed:
            continue
        delim = "$$" if text.startswith("$$", start) else "$"
        inner = text[start + len(delim): end - len(delim)]
        matches = list(_CANON_LABEL_RE.finditer(inner))
        if not matches:
            continue
        pieces.append(text[cursor:start])
        parts: list[str] = []
        pos = 0
        for match in matches:
            parts.append(_math_gap_piece(inner[pos:match.start()]))
            parts.append(match.group(0))
            pos = match.end()
        parts.append(_math_gap_piece(inner[pos:]))
        pieces.append("".join(parts).strip())
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def normalize_labels(text: str) -> str:
    out = _LABEL_RE.sub(lambda match: _canonical_label(match.group("tok")), text)
    return _extract_math_labels(out)


# ---------------------------------------------------------------- 作答位拆包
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
    """``\\fillin`` / ``\\paren`` 绝不留在 ``$...$`` 里；剩余数学内容仍成对包。"""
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


# ---------------------------------------------------------------- 落单 $
_IMAGE_TOKEN = r"!\[[^\]]*\]\([^)]*\)|<img\b[^>]*>|@@JZOIMG\d+@@"
_DOLLAR_IMAGE_MATH = re.compile(
    r"\$([ \t]*(?:" + _IMAGE_TOKEN + r")[ \t]*)\$([^$\n]+)\$", re.I)
# ``$...$`` 内漏了闭合定界符的 ``$B$``：``$3 km, $B$`` → ``$3 km, B$``。
_UNCLOSED_BEFORE_LETTER = re.compile(
    r"(\$[^$\n]*[^$\s][^$\n]*),[ \t]*\$([A-Z])\$")
# 字母列表后被多包一个 $：``,NI$ $P`` → ``,NI $P``。
_LIST_EXTRA_DOLLAR = re.compile(r"([,，][ \t]*[A-Za-z]+)\$[ \t]+\$")
_TRAILING_STRAY_DOLLAR = re.compile(
    r"([。．.；;：:！!？?，,、])\$[ \t]*(?=\n|$)")


def repair_unmatched_dollars(text: str) -> str:
    """按「删除落单 $、恢复自然配对」清理已知形态的多余 ``$``；幂等。

    只在 ``$`` 总数为奇数时动手：总数成对的文本不动，避免把正常的
    ``$A, B$, $C$`` 误并成一段。
    """
    if not isinstance(text, str) or "$" not in text:
        return text
    out = text
    for rewrite in (
        lambda value: _DOLLAR_IMAGE_MATH.sub(
            lambda m: m.group(1) + "$" + m.group(2) + "$", value),
        lambda value: _UNCLOSED_BEFORE_LETTER.sub(r"\1, \2$", value),
        lambda value: _LIST_EXTRA_DOLLAR.sub(r"\1 $", value),
    ):
        if out.count("$") % 2 == 1:
            out = rewrite(out)
    if out.count("$") % 2 == 1:
        trimmed = _TRAILING_STRAY_DOLLAR.sub(r"\1", out)
        if trimmed != out:
            out = trimmed
    return out


# ---------------------------------------------------------------- 向量写法
_VEC_TOKEN = r"(?:\\vec\{[^{}]+\}|\\overrightarrow\{[A-Za-z]+\})"
_VEC_MULTI_RE = re.compile(r"\\vec[ \t]*\{([A-Z]{2,})\}")
_OVERARROW_SPACE_RE = re.compile(
    r"\\overrightarrow[ \t]*\{[ \t]*([A-Za-z](?:[ \t]+[A-Za-z])*)[ \t]*\}")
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
    s = _VEC_BRACE_SPACE_RE.sub(lambda m: "\\vec{" + m.group(1) + "}", s)
    s = re.sub(r"\\bot(?![A-Za-z])", r"\\perp", s)
    s = _SIMPLE_ABS_RE.sub(r"|\1|", s)
    s = _TWO_BAR_ABS_RE.sub(r"|\1|", s)
    return s


def normalize_vectors(text: str) -> str:
    """数学段内的向量写法归一：去命令空格、``\\bot``→``\\perp``、简单模长去伸缩。"""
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


# ---------------------------------------------------------------- 事件补集上划线
# 概率/事件语境里 \bar{A} 表示事件的对立（补事件），标准写法是 \overline{A}
# （上划线覆盖整个事件表达式；复合事件 \overline{M \cup N} 更必须用上划线）。
# 平均数 \bar{x}、共轭复数 \bar{z} 以及非概率语境里的 \bar 一律不动。
_PROB_CONTEXT_RE = re.compile(
    r"事件|概率|对立|互斥|相互独立|独立重复|随机|样本空间|样本点|样本|试验|"
    r"P\s*(?:\\(?:left|Big|big|Bigg|bigg|Bigl|bigl|Bigr|bigr)\s*)?\("
)
_BAR_BRACE_RE = re.compile(
    r"\\bar\s*\{\s*(?:\{\s*([^{}]*?)\s*\}|([^{}]*?))\s*\}")
_EVENT_EXPR_RE = re.compile(
    r"^[A-Z](?:[A-Z0-9_{} \t]|\\(?:cup|cap|bigcup|bigcap)(?![A-Za-z]))*$")


def normalize_event_complements(text: str) -> str:
    """概率/事件语境下把 ``\\bar{事件}`` 统一成 ``\\overline{事件}``；幂等。"""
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


# ---------------------------------------------------------------- 三角形 / 直角三角形
# 直角三角形统一写法：``\mathrm{Rt}\triangle ABC``（Rt 正体，整段同一数学段）。
# 三角形漏网写法：△（U+25B3）/ Δ（U+0394）/ \Delta / 中文「三角形」，支持
# Rt / \mathrm{Rt} 前缀与 3 个带撇号/下标的顶点（AD'O、A_1B_1C_1、O₁O₂E）；
# 四点 ABCD、Δx、判别式 Δ>0、已有 \triangle ABC、\text{...} 都不误伤。
_UNICODE_SUBSCRIPTS = "₀₁₂₃₄₅₆₇₈₉"
_TRI_POINT = (
    r"[A-Z](?:['′]|[_^](?:\{[^{}]+\}|[0-9]+|[a-z])|["
    + _UNICODE_SUBSCRIPTS + r"]+)*"
)
_TRI_POINTS = r"(?:" + _TRI_POINT + r"){3}(?![A-Za-z_])"
# Rt 只在后面紧跟三角形记号时才归一（Rt\triangle / Rt△ / 三角形）；OCR 把 Rt
# 拆成 R\,\mathrm{t} 时，后面紧跟三角形也一并收回 \mathrm{Rt}。
_RT_TRI_HEAD = (
    r"(?:\\mathrm\{Rt\}"
    r"|\\mathrm\{R\}[ \t]*\\,[ \t]*\\mathrm\{t\}"
    r"|R[ \t]*\\,[ \t]*\\mathrm\{t\}"
    r"|(?<![A-Za-z])Rt)"
)
_TRIANGLE_RE = re.compile(
    r"(?P<rt>" + _RT_TRI_HEAD + r"[ \t]*)?"
    r"(?:(?:△|三角形|Δ)[ \t]*|\\Delta\s*)"
    r"(?P<pts>" + _TRI_POINTS + r")")
# 存量/旧口径统一还原成 Rt△XYZ，再交给 _TRIANGLE_RE 统一包/并入公式段：
# MinerU：Rt_{\triangle}XYZ、\mathrm{Rt}_{\triangle}XYZ、Rt_{\triangle XYZ}；
# 既有紧凑写法：$Rt\triangle ABC$、Rt\triangle ABC。
_RT_TRI_COMMAND_RE = re.compile(
    _RT_TRI_HEAD + r"[ \t]*(?:"
    r"_\{\\triangle[ \t]*(?P<inner>[^{}]*)\}"
    r"|_\{?\\triangle\}?"
    r"|\\triangle)"
    r"[ \t]*(?P<pts>" + _TRI_POINTS + r")?"
)
# 畸形定界：$Rt$\triangle ABC$ / $Rt$ $\triangle ABC$ / Rt$\triangle ABC$。
_BROKEN_RT_TRI_RE = re.compile(
    r"(?P<lead>\$?)" + _RT_TRI_HEAD + r"[ \t]*\$(?P<gap>[ \t]*)(?P<open>\$?)"
    r"\\triangle[ \t]*(?P<pts>" + _TRI_POINTS + r")[ \t]*\$"
)
# 拆段形态：$Rt△$ $AA_1P$ / $Rt△$ $O_{2}\,O_{1}\,D_{1}$ 合并成一个数学段。
_SPLIT_RT_TRI_RE = re.compile(
    r"\$" + _RT_TRI_HEAD + r"[ \t]*[△Δ]\$[ \t]*\$(?P<pts>[^$\n]+)\$"
)


def _overlaps_protected(start: int, end: int,
                        spans: list[tuple[int, int]]) -> bool:
    return any(start < span_end and end > span_start
               for span_start, span_end in spans)


def _format_triangle_points(points: str) -> str:
    """三角形顶点下标归一：Unicode 下标 / 单数字下标折成 ``_{...}``。"""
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
    r"""把一段数学段内的三角形漏网写法就地换成标准 ``\mathrm{Rt}\triangle``。"""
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
    """数学段外的三角形漏网写法：成对包 ``$...$``，紧贴相邻公式段时并进去。"""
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
            # 夹在两个已有公式段之间且两侧都紧贴：各留一个空格，避免拼出 $$。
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
    r"""直角三角形 / 三角形记号归一（幂等，供清洗与存量回填共用）。

    - 数学段内：``Rt△ABC`` → ``\mathrm{Rt}\triangle ABC``；``△ABC`` →
      ``\triangle ABC``；支持撇号/下标（``AD'O``、``A_1B_1C_1``、``O₁O₂E``）。
    - 数学段外：成对包 ``$...$``，紧贴既有公式段时并进该段。
    - 存量坏形态：``Rt_{\triangle}XYZ`` / ``\mathrm{Rt}_{\triangle}XYZ`` /
      ``Rt_{\triangle XYZ}`` / ``$Rt$\triangle ABC$`` / ``$Rt$ $\triangle ABC$`` /
      ``$Rt\triangle ABC$`` / ``$Rt△$ $AA_1P$`` 一并归一到标准写法。
    """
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


def normalize_markup(text: str) -> tuple[str, list[str]]:
    """统一调度：小问标号 → 落单 ``$`` → 作答位拆包 → 向量写法 → 事件补集；迭代至稳定。"""
    rules: list[str] = []
    original = text
    steps = (
        ("labels", normalize_labels),
        ("dollar_delimiter", repair_unmatched_dollars),
        ("answer_slot", unwrap_slots_from_math),
        ("dollar_delimiter", repair_unmatched_dollars),
        ("vector", normalize_vectors),
        ("complement", normalize_event_complements),
    )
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
    "normalize_markup",
]
