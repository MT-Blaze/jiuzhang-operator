"""混合中文 / Markdown / LaTeX 的确定性规范化片段（入库链共用）。

源自 JudgePeach/math-question-bank，AGPL-3.0-only，已修改。
参考文件：``mathbank/math_markdown.py`` 的
``normalize_fillin_macro`` / ``compact_solution_markdown`` / ``strip_page_markers`` /
``restore_literal_newlines`` / ``restore_doubled_control_words`` /
``_replace_math_operators``。改动范围：只抽出入库归一链需要的纯函数，去掉与
九章无关的题面补定界符主入口（该入口由 editor 的 ``ingest/reference/math_markdown`` 承担）。
"""

from __future__ import annotations

import re

__all__ = [
    "canonicalize_fillin_outside_math",
    "compact_solution_markdown",
    "ensure_fillin_period",
    "fillin_period_edit_count",
    "normalize_fillin_macro",
    "replace_math_operators",
    "restore_doubled_control_words",
    "restore_literal_newlines",
    "strip_page_markers",
]

_LITERAL_NEWLINE_RE = re.compile(r"\\n(?![a-z])")
_DOUBLED_CONTROL_WORD_RE = re.compile(
    r"(?<!\\)\\{2}(?=(?:mathit|mathbf|mathrm|mathbb|mathcal|mathfrak|boldsymbol|"
    r"operatorname|frac|dfrac|tfrac|cfrac|sqrt|overrightarrow|overleftarrow|"
    r"overline|underline|vec|begin|end|text|textbf|textit|emph)\b)")
_PAGE_MARKER_RE = re.compile(
    r"<!--\s*(?:PAGE|PAGE_BREAK|PAGE_NO|page)[^>]*-->|"
    r"<!--\s*第\s*\d+\s*页[^>]*-->|"
    r"\[\[PAGE[^\]]*\]\]",
    re.I,
)
_MATH_MUL_STAR_RE = re.compile(r"(?<=[A-Za-z0-9)}\]])\*(?=[A-Za-z0-9({\[])")
_FILLIN_UNDERSCORE_RE = re.compile(r"(?<!\\)_{3,}(?![A-Za-z0-9\\])(?!\s*\d)")
_FILLIN_ESCAPED_UNDERSCORE_RE = re.compile(r"(?:\\_){3,}(?![A-Za-z0-9\\])(?!\s*\d)")
_FILLIN_TRAILING_PUNCTUATION = {"。": ".", "．": "."}
_FILLIN_MACRO_RE = re.compile(r"\\fillin(?![A-Za-z])")
_FILLIN_PERIOD_CHARS = frozenset({".", "。", "．"})
_CODE_SPAN_RE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]*`")
_UNDERLINE_BLANK_TOKEN_RE = re.compile(
    r"[ \t\r\n\xa0　_]+"
    r"|\\hspace\*?\s*\{[^{}]*\}"
    r"|\\qquad"
    r"|\\quad"
    r"|\\fillin"
    r"|{}"
)


def _is_escaped(value: str, index: int) -> bool:
    cursor = index - 1
    while cursor >= 0 and value[cursor] == "\\":
        cursor -= 1
    return (index - cursor - 1) % 2 == 1


def _replace_delimited_math(value: str, replace) -> str:
    """Visit complete math spans without treating escaped dollars as delimiters."""
    parts: list[str] = []
    cursor = 0
    copied = 0
    while cursor < len(value):
        opening = next((token for token in ("$$", "$", r"\(", r"\[")
                        if value.startswith(token, cursor)), None)
        if opening is None or _is_escaped(value, cursor):
            cursor += 1
            continue
        closing = {r"\(": r"\)", r"\[": r"\]"}.get(opening, opening)
        end = value.find(closing, cursor + len(opening))
        while end >= 0 and _is_escaped(value, end):
            end = value.find(closing, end + len(closing))
        if end < 0:
            cursor += len(opening)
            continue
        end += len(closing)
        parts.extend((value[copied:cursor], replace(value[cursor:end])))
        cursor = copied = end
    parts.append(value[copied:])
    return "".join(parts)


def restore_literal_newlines(value: str) -> str:
    """字面「反斜杠 + n」还原成真换行（入库链最早一步）。"""
    if not isinstance(value, str) or "\\n" not in value:
        return value or ""
    return _LITERAL_NEWLINE_RE.sub("\n", value)


def restore_doubled_control_words(value: str) -> str:
    r"""多转义控制词压回单反斜杠（``\\mathit`` → ``\mathit``）；``A \\ B`` 不碰。"""
    if not isinstance(value, str) or "\\\\" not in value:
        return value or ""
    return _DOUBLED_CONTROL_WORD_RE.sub(r"\\", value)


def strip_page_markers(value: str) -> str:
    """删除跨页协议页标及其留下的空行；无页标时零改动。"""
    if not isinstance(value, str) or not value:
        return value or ""
    cleaned = _PAGE_MARKER_RE.sub("", value)
    if cleaned == value:
        return value
    cleaned = re.sub(r"[ \t]*\n[ \t]*\n[ \t]*\n+", "\n\n", cleaned)
    return re.sub(r"\n{3,}", "\n\n", cleaned)


def compact_solution_markdown(value: str) -> str:
    """只压解析里的多余空行，保留代码围栏与 ``$$...$$``。"""
    if not isinstance(value, str) or not value:
        return value or ""
    placeholders: list[tuple[str, str]] = []

    def save(pattern: str, text: str) -> str:
        def repl(match: re.Match[str]) -> str:
            marker = f"\ue000{len(placeholders)}\ue001"
            placeholders.append((marker, match.group(0)))
            return marker
        return re.sub(pattern, repl, text)

    protected = save(r"```[\s\S]*?```", value)
    protected = save(r"`[^`\n]*`", protected)
    protected = re.sub(r"\n{3,}", "\n\n", protected)
    for marker, original in reversed(placeholders):
        protected = protected.replace(marker, original)
    return protected


def _underline_group_is_blank(inner: str) -> bool:
    pos = 0
    length = len(inner)
    while pos < length:
        match = _UNDERLINE_BLANK_TOKEN_RE.match(inner, pos)
        if not match or match.end() == pos:
            return False
        pos = match.end()
    return True


def _strip_underline_group(text: str) -> str:
    r"""纯占位的 ``\underline{...}`` → ``\fillin``；有实际内容的组原样保留。"""
    out: list[str] = []
    index = 0
    token = "\\underline"
    length = len(text)
    while index < length:
        if text.startswith(token, index):
            cursor = index + len(token)
            while cursor < length and text[cursor] in " \t":
                cursor += 1
            if cursor < length and text[cursor] == "{":
                depth = 0
                end = cursor
                while end < length:
                    if text[end] == "{":
                        depth += 1
                    elif text[end] == "}":
                        depth -= 1
                        if depth == 0:
                            break
                    end += 1
                if end < length:
                    if _underline_group_is_blank(text[cursor + 1:end]):
                        out.append("\\fillin")
                    else:
                        out.append(text[index:end + 1])
                    index = end + 1
                    continue
        out.append(text[index])
        index += 1
    return "".join(out)


def _fillin_period_edits(value: str) -> list[tuple[int, int, str]]:
    """扫独立 ``\\fillin`` 宏后应补/收敛的句点区间（幂等、不跨定界符）。

    代码围栏/行内代码里的 ``\\fillin`` 是举例或源码，原样不动。
    """
    edits: list[tuple[int, int, str]] = []
    length = len(value)
    code_spans = (
        [(item.start(), item.end()) for item in _CODE_SPAN_RE.finditer(value)]
        if "`" in value or "~~~" in value else []
    )
    for match in _FILLIN_MACRO_RE.finditer(value):
        if _is_escaped(value, match.start()):
            continue
        if any(start <= match.start() < end for start, end in code_spans):
            continue
        cursor = match.end()
        if cursor >= length:
            edits.append((cursor, cursor, "."))
            continue
        char = value[cursor]
        if char in _FILLIN_PERIOD_CHARS:
            if char != ".":
                edits.append((cursor, cursor + 1, "."))
            continue
        if not char.isspace():
            # 分号/逗号/汉字/右括号/$ 等其它字符：不动。
            continue
        scan = cursor
        while scan < length and value[scan].isspace():
            scan += 1
        if scan >= length:
            # 只剩末尾空白：收成 \fillin.
            edits.append((cursor, length, "."))
            continue
        if value[scan] in _FILLIN_PERIOD_CHARS:
            # 隔着半/全角空白后跟句点：去空白并统一半角句点。
            edits.append((cursor, scan + 1, "."))
            continue
        whitespace = value[cursor:scan]
        newline = min((index for index, item in enumerate(whitespace)
                       if item in "\r\n"), default=-1)
        if newline >= 0:
            # 行尾换行即视作句末：去掉行尾空白，在换行前补点。
            edits.append((cursor, cursor + newline, "."))
    return edits


def ensure_fillin_period(text: str) -> str:
    r"""独立 ``\\fillin`` 宏后统一补标准半角句点，输出无空格的 ``\\fillin.``。

    规则：后跟 ``.``/``。``/``．``（允许中间隔空白）收敛为 ``\\fillin.``；
    后跟分号/逗号/汉字/其它字符不动；句末/行尾或只剩空白时补 ``.``。
    不匹配 ``\\fillinform`` 之类字母后缀，纯文本级幂等；数学态保护由
    ``canonicalize_fillin_outside_math`` 的既有定界符隐藏逻辑承担。
    """
    if not isinstance(text, str) or "\\fillin" not in text:
        return text or ""
    edits = _fillin_period_edits(text)
    if not edits:
        return text
    pieces: list[str] = []
    copied = 0
    for start, end, replacement in edits:
        pieces.append(text[copied:start])
        pieces.append(replacement)
        copied = end
    pieces.append(text[copied:])
    return "".join(pieces)


def fillin_period_edit_count(text: str) -> int:
    """``ensure_fillin_period`` 会改写多少处（迁移统计用，不改文本）。"""
    if not isinstance(text, str) or "\\fillin" not in text:
        return 0
    return len(_fillin_period_edits(text))


def normalize_fillin_macro(text: str, *, punctuation: bool = True) -> str:
    r"""把 ``____`` / ``\underline{...}`` / ``\fillin[...]`` 统一成裸 ``\fillin``。

    与参考项目 ``math_markdown.normalize_fillin_macro`` 同口径：不进入已有
    ``$...$`` 数学态时应由调用方先保护；本函数本身是纯文本级规则且幂等。
    ``punctuation=False`` 只跳过第 6/7 步标点收敛（存量库写库边界使用，
    避免对已入库真题产生非必要改写；新识别文本保持参考默认口径）。
    默认路径末尾调用 ``ensure_fillin_period``：所有独立 ``\fillin`` 后统一补
    ``\fillin.``，分号/逗号/汉字后不动。
    """
    if not text or not isinstance(text, str):
        return text or ""
    text = _FILLIN_ESCAPED_UNDERSCORE_RE.sub(r"\\fillin", text)
    text = _FILLIN_UNDERSCORE_RE.sub(r"\\fillin", text)
    text = re.sub(r"\\fillin\s*\*(?!\s*[A-Za-z0-9])", r"\\fillin", text)
    text = re.sub(r"\\fillin\s*\*?\s*\[[^\]]*?\](?:\[[^\]]*?\])?", r"\\fillin", text)
    text = _strip_underline_group(text)
    text = re.sub(r"\\fillin\}", r"\\fillin", text)
    text = re.sub(r"\\fillin\s*\{[^{}]*\}", r"\\fillin", text)

    if punctuation:
        def trailing(match: re.Match[str]) -> str:
            return (match.group("head")
                    + _FILLIN_TRAILING_PUNCTUATION[match.group("punctuation")])

        text = re.sub(r"(?P<head>\\fillin)(?P<punctuation>[。．])", trailing, text)
        text = re.sub(r"(?P<head>\\fillin)(?P<gap>\s*)(?P<punctuation>[。．])", trailing, text)
        text = re.sub(r"\\fillin\s+\.", r"\\fillin.", text)
        text = ensure_fillin_period(text)
    return text


def canonicalize_fillin_outside_math(value: str) -> str:
    """只在数学态之外执行 ``normalize_fillin_macro``（保留 ``$a_1+_{23}$``）。"""
    if not isinstance(value, str) or not value:
        return value or ""
    hidden: list[tuple[str, str]] = []

    def hide(span: str) -> str:
        marker = f"\ue002{len(hidden)}\ue003"
        hidden.append((marker, span))
        return marker

    scaffold = _replace_delimited_math(value, hide)
    scaffold = normalize_fillin_macro(scaffold)
    for marker, span in reversed(hidden):
        scaffold = scaffold.replace(marker, span)
    return scaffold


def _replace_star_with_cdot(match: re.Match[str]) -> str:
    next_char = match.string[match.end():match.end() + 1]
    return r"\cdot " if next_char.isalpha() else r"\cdot"


def replace_math_operators(value: str) -> str:
    """数学段内夹在操作数之间的 ``*`` 统一为 ``\\cdot``；上下标星号不碰。"""
    if not isinstance(value, str) or "*" not in value:
        return value or ""
    return _replace_delimited_math(
        value, lambda math: _MATH_MUL_STAR_RE.sub(_replace_star_with_cdot, math))
