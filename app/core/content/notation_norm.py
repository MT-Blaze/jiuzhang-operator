from __future__ import annotations
import re
from typing import Any
__all__ = [
    "normalize", "normalize_with_rules", "normalize_span", "normalize_complement",
    "NUMBER_SET_LETTERS", ]
NUMBER_SET_LETTERS = "RNZQC"
_NUMBER_SET_BRACED = re.compile(r"\\mathbb\s*\{\s*([RNZQC])\s*\}(?![A-Za-z0-9])")
_NUMBER_SET_BARE = re.compile(r"\\mathbb\s+([RNZQC])(?![A-Za-z0-9])")
_CASES_OPEN = re.compile(
    r"\\left\s*(?:\\\{|\\lbrace)\s*\\begin\{(?P<env>aligned|matrix|array)\}" )
_CASES_RIGHT = re.compile(r"[\s,，.。;；]*\\right\s*(?:\.|(?=\$)|$)")
_CASES_ENV_ALIAS = re.compile(
    r"\\(?P<kind>begin|end)\{(?P<env>(?:d|r|dr)cases\*?|cases\*)\}" )
_BARE_LOG = re.compile(
    r"(?<![\\A-Za-z])(?P<name>ln|log|lg)"
    r"(?=(?:[\s\d(\[{_\\])|(?:[A-Za-z](?![A-Za-z0-9])))" )
_MISSING_RIGHT_DELIM = re.compile(
    r"\\right(?!\.)(?![A-Za-z])(?=\s*(?:\$|$|\\\\|&|[,，。;；、]))" )
def _read_command(text: str, start: int) -> tuple[str | None, int]:
    index = start + 1
    if index >= len(text):
        return None, index
    char = text[index]
    if char.isascii() and char.isalpha():
        end = index
        while end < len(text) and text[end].isascii() and text[end].isalpha():
            end += 1
        return text[index:end], end
    return None, index + 1
def _skip_ws(text: str, index: int) -> int:
    while index < len(text) and text[index].isspace():
        index += 1
    return index
def _brace_end(text: str, start: int) -> int | None:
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
def _find_body_end(text: str, start: int, env: str) -> tuple[int, int] | None:
    depth = 0
    index = start
    n = len(text)
    while index < n:
        if text[index] == "\\":
            if text.startswith("\\\\", index):
                index += 2
                continue
            name, tail = _read_command(text, index)
            if name in ("begin", "end"):
                if depth == 0 and name == "end" and text.startswith("\\end{%s}" % env, index):
                    return index, index + len("\\end{%s}" % env)
                return None
            index = tail
            continue
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth < 0:
                return None
        index += 1
    return None
def _split_comma(row: str) -> tuple[str, str] | None:
    stack: list[str] = []
    closing = {")": "(", "]": "[", "}": "{"}
    index = 0
    while index < len(row):
        char = row[index]
        if char == "\\":
            index += 2
            continue
        if char in "([{":
            stack.append(char)
        elif char in ")]}":
            if stack and stack[-1] == closing[char]:
                stack.pop()
        elif char == "," and not stack:
            return row[:index], row[index + 1:]
        index += 1
    return None
def _row_body(row: str) -> str | None:
    cells: list[str] = []
    buffer: list[str] = []
    depth = 0
    index = 0
    n = len(row)
    while index < n:
        char = row[index]
        if char == "\\":
            buffer.append(row[index:index + 2])
            index += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth < 0:
                return None
        elif char == "&" and depth == 0:
            cells.append("".join(buffer))
            buffer = []
            index += 1
            continue
        buffer.append(char)
        index += 1
    if depth != 0:
        return None
    cells.append("".join(buffer))
    if len([cell for cell in cells if cell.strip()]) > 2:
        return None
    return "".join(cells)
def _convert_rows(body: str) -> str | None:
    if "\\begin{" in body or "\\end{" in body:
        return None
    rows: list[str] = []
    seps: list[str] = []
    buffer: list[str] = []
    depth = 0
    index = 0
    n = len(body)
    while index < n:
        char = body[index]
        if char == "\\":
            if body.startswith("\\\\", index):
                if depth == 0:
                    end = index + 2
                    sep = "\\\\"
                    if end < n and body[end] == "[":
                        close = body.find("]", end)
                        if close < 0:
                            return None
                        sep = body[index:close + 1]
                        end = close + 1
                    rows.append("".join(buffer))
                    seps.append(sep)
                    buffer = []
                    index = end
                    continue
                buffer.append("\\\\")
                index += 2
                continue
            buffer.append(body[index:index + 2])
            index += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth < 0:
                return None
        buffer.append(char)
        index += 1
    if depth != 0:
        return None
    rows.append("".join(buffer))
    while rows and not rows[-1].strip():
        rows.pop()
        if seps:
            seps.pop()
    if not rows:
        return None
    converted: list[str] = []
    for row in rows:
        raw = _row_body(row)
        if raw is None:
            return None
        row = re.sub(r"[ \t]{2,}", " ", raw).strip()
        if not row:
            return None
        split = _split_comma(row)
        if split is None:
            text = row
        else:
            left, right = split
            left, right = left.rstrip(), right.strip()
            if not left or not right:
                return None
            text = left + ", & " + right
        if "\\begin{" in text or "\\end{" in text:
            return None
        converted.append(text)
    pieces = [converted[0]]
    for sep, text in zip(seps, converted[1:]):
        pieces.append(" " + sep + " " + text)
    return "".join(pieces)
def _text_spans(segment: str) -> list[tuple[int, int]]:
    from app.core.content import latex_style_dict as style
    return [(start, end) for start, end in style._protected_spans(segment)
            if not segment.startswith(("\\begin", "\\end"), start)]
def _cases(segment: str) -> tuple[str, bool]:
    if "\\begin{" not in segment:
        return segment, False
    protected = _text_spans(segment)
    changed = False
    search_from = 0
    while True:
        match = _CASES_OPEN.search(segment, search_from)
        if match is None:
            return segment, changed
        if _overlaps(match.start(), match.end(), protected):
            search_from = match.end()
            continue
        env = match.group("env")
        body_start = match.end()
        if env == "array":
            body_start = _skip_ws(segment, body_start)
            if body_start >= len(segment) or segment[body_start] != "{":
                search_from = match.end()
                continue
            spec_end = _brace_end(segment, body_start)
            if spec_end is None:
                return segment, changed
            body_start = _skip_ws(segment, spec_end)
        end = _find_body_end(segment, body_start, env)
        if end is None:
            search_from = match.end()
            continue
        body_end, env_end = end
        right_start = _skip_ws(segment, env_end)
        right = _CASES_RIGHT.match(segment, right_start)
        if right is None:
            search_from = match.end()
            continue
        body = _convert_rows(segment[body_start:body_end])
        if body is None:
            search_from = match.end()
            continue
        replacement = "\\begin{cases}" + body + "\\end{cases}"
        segment = segment[:match.start()] + replacement + segment[right.end():]
        changed = True
        search_from = match.start() + len(replacement)
    return segment, changed
def _cases_envs(segment: str) -> tuple[str, bool]:
    if "cases" not in segment:
        return segment, False
    protected = _text_spans(segment)
    changed = False
    def replace(match: re.Match[str]) -> str:
        nonlocal changed
        if _overlaps(match.start(), match.end(), protected):
            return match.group(0)
        changed = True
        return "\\" + match.group("kind") + "{cases}"
    segment = _CASES_ENV_ALIAS.sub(replace, segment)
    return segment, changed
def _log_functions(segment: str) -> tuple[str, bool]:
    if "l" not in segment:
        return segment, False
    protected = _text_spans(segment)
    changed = False
    def replace(match: re.Match[str]) -> str:
        nonlocal changed
        if _overlaps(match.start(), match.end(), protected):
            return match.group(0)
        changed = True
        name = match.group("name")
        tail = match.end()
        if tail < len(segment) and segment[tail].isascii() and segment[tail].isalnum():
            return "\\" + name + " "
        return "\\" + name
    segment = _BARE_LOG.sub(replace, segment)
    return segment, changed
def _right_delimiters(segment: str) -> tuple[str, bool]:
    if "\\right" not in segment:
        return segment, False
    protected = _text_spans(segment)
    changed = False
    def replace(match: re.Match[str]) -> str:
        nonlocal changed
        if _overlaps(match.start(), match.end(), protected):
            return match.group(0)
        changed = True
        return "\\right."
    segment = _MISSING_RIGHT_DELIM.sub(replace, segment)
    return segment, changed
def _protected_spans(segment: str) -> list[tuple[int, int]]:
    from app.core.content import latex_style_dict as style
    return style._protected_spans(segment)
def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < span_end and end > span_start for span_start, span_end in spans)
def _number_sets(segment: str) -> tuple[str, bool]:
    if "\\mathbb" not in segment:
        return segment, False
    spans = _protected_spans(segment)
    changed = False
    def replace(match: re.Match[str]) -> str:
        nonlocal changed
        if _overlaps(match.start(), match.end(), spans):
            return match.group(0)
        changed = True
        return "\\mathbf{" + match.group(1) + "}"
    segment = _NUMBER_SET_BRACED.sub(replace, segment)
    segment = _NUMBER_SET_BARE.sub(replace, segment)
    return segment, changed
_PARTIAL = re.compile(r"\\partial(?![A-Za-z])")
_ACCENT_NAMES = r"widetilde|tilde|check|breve"
_ACCENT_HEAD = re.compile(r"\\(" + _ACCENT_NAMES + r")\s*$")
_COMPLEMENT_GLYPH = r"(?:[oOQC]|\\alpha(?![A-Za-z]))"
_ACCENT_COMPLEMENT = re.compile(
    r"\\(?P<accent>" + _ACCENT_NAMES + r")\s*"
    r"(?:"
    r"\{\s*(?:\\(?:mathrm|mathbf|mathsf|text|mathfrak)\s*"
    r"(?:\{\s*(?P<wrapped>" + _COMPLEMENT_GLYPH + r")\s*\}"
    r"|(?P<wrapped_bare>" + _COMPLEMENT_GLYPH + r")(?![A-Za-z]))"
    r"|(?P<plain>" + _COMPLEMENT_GLYPH + r"))\s*\}"
    r"|(?P<bare>" + _COMPLEMENT_GLYPH + r")(?![A-Za-z])"
    r")" )
_ACCENT_COMPLEMENT_CMD = re.compile(
    r"\\(?P<accent>" + _ACCENT_NAMES + r")\s*"
    r"(?:\{\s*\\complement\s*\}|\\complement(?![A-Za-z]))" )
_SET_CONTEXT = re.compile(
    r"\\cup|\\bigcup|\\cap|\\bigcap|\\subseteq|\\subsetneqq"
    r"|\\subset(?![A-Za-z])|\\supseteq|\\supset(?![A-Za-z])"
    r"|\\setminus|\\varnothing|\\emptyset|\\complement"
    r"|\\in(?![A-Za-z])|\\notin|\\left\s*\\\{|\\\{", )
_SUBSCRIPT_LETTER = re.compile(
    r"\s*(?:[A-Z]|\\math(?:bf|rm|bb)\s*\{\s*[A-Z]\s*\})\s*\Z", )
_SET_OPERAND = re.compile(
    r"\s*(?:[A-Z]|\\math(?:bf|rm|bb)\s*\{\s*[A-Z]\s*\}"
    r"|\\left\s*\\\{|\\\{|\\complement)", )
_ACCENT_OPERAND = re.compile(
    r"\s*(?:\(|\\left\s*\(|\\\{|\\left\s*\\\{|\\complement"
    r"|[A-Z]|\\math(?:bf|rm|bb)\s*\{\s*[A-Z]\s*\})", )
_OCR_COMPLEMENT_CHARS = "痌痠痧癥"
_TEXT_COMPLEMENT = re.compile(
    r"\\text\s*\{\s*(?P<char>[" + _OCR_COMPLEMENT_CHARS + r"])\s*\}" )
_ORPHAN_COMPLEMENT = re.compile(
    r"(?P<lead>[(=]|\\left\s*\()\s*(?:"
    r"_\s*(?:\{\s*(?P<sub_braced>[A-Z])\s*\}|\s*(?P<sub_plain>[A-Z]))"
    r"|(?P<bare_sub>U))(?=\s*(?:[A-Z]|\\left\b))" )
_EXISTING_COMPLEMENT_SUB = re.compile(
    r"\\complement\s*_\s*(?:\{\s*([A-Z])\s*\}|\s*([A-Z]))" )
def _missing_complement_subscript(segment: str) -> str:
    found: set[str] = set()
    for match in _EXISTING_COMPLEMENT_SUB.finditer(segment):
        found.add(match.group(1) or match.group(2) or "")
    for match in _ORPHAN_COMPLEMENT.finditer(segment):
        sub = match.group("sub_braced") or match.group("sub_plain") or match.group("bare_sub")
        if sub:
            found.add(sub)
    found.discard("")
    return next(iter(found)) if len(found) == 1 else ""
def _escaped(text: str, index: int) -> bool:
    count = 0
    cursor = index - 1
    while cursor >= 0 and text[cursor] == "\\":
        count += 1
        cursor -= 1
    return count % 2 == 1
def _read_subscript(text: str, index: int) -> tuple[str, int] | None:
    cursor = _skip_ws(text, index)
    if cursor >= len(text) or text[cursor] != "_":
        return None
    cursor = _skip_ws(text, cursor + 1)
    if cursor < len(text) and text[cursor] == "{":
        end = _brace_end(text, cursor)
        if end is None:
            return None
        return text[cursor + 1:end - 1], end
    if cursor < len(text):
        return text[cursor], cursor + 1
    return None
def _decorated_partial(text: str, partial_start: int) -> tuple[int, int] | None:
    index = partial_start
    braced = False
    if index > 0 and text[index - 1] == "{" and not _escaped(text, index - 1):
        index -= 1
        braced = True
    head = _ACCENT_HEAD.search(text[:index])
    if head is None:
        return None
    if not braced:
        return head.start(), partial_start + len("\\partial")
    close = _skip_ws(text, partial_start + len("\\partial"))
    if close >= len(text) or text[close] != "}":
        return None
    return head.start(), close + 1
_BIG_SET_OP = re.compile(r"\\big(?P<kind>cap|cup)(?![A-Za-z])")
_BIG_SET_LIMITS = re.compile(r"\s*(?:\\limits\b|\\nolimits\b|[_^])")
def _has_left_operand(text: str, end: int) -> bool:
    left = text[:end].rstrip()
    if not left:
        return False
    char = left[-1]
    if char in ")]}":
        return True
    if not char.isalnum():
        return False
    index = len(left) - 1
    while index >= 0 and left[index].isalnum():
        index -= 1
    return index < 0 or left[index] != "\\"
def _has_right_operand(text: str, start: int) -> bool:
    rest = text[start:].lstrip()
    if not rest:
        return False
    return rest[0] not in "+-=,;)}]"
def _binary_set_ops(segment: str) -> tuple[str, bool]:
    if "\\bigcap" not in segment and "\\bigcup" not in segment:
        return segment, False
    protected = _protected_spans(segment)
    edits: list[tuple[int, int, str]] = []
    for match in _BIG_SET_OP.finditer(segment):
        if _overlaps(match.start(), match.end(), protected):
            continue
        if _BIG_SET_LIMITS.match(segment, match.end()):
            continue
        if not _has_left_operand(segment, match.start()):
            continue
        if not _has_right_operand(segment, match.end()):
            continue
        edits.append((match.start(), match.end(), "\\" + match.group("kind")))
    if not edits:
        return segment, False
    pieces: list[str] = []
    cursor = 0
    for start, end, replacement in edits:
        pieces.append(segment[cursor:start])
        pieces.append(replacement)
        cursor = end
    pieces.append(segment[cursor:])
    return "".join(pieces), True
_SET_INCLUSION_COMMANDS: dict[str, str] = {
    "subseteqq": "subseteq",
    "subsetneqq": "subsetneq",
    "varsubsetneq": "subsetneq",
    "varsubsetneqq": "subsetneq",
    "supseteqq": "supseteq",
    "supsetneqq": "supsetneq",
    "varsupsetneq": "supsetneq",
    "varsupsetneqq": "supsetneq", }
_SET_INCLUSION_GLYPHS: dict[str, str] = {
    "⊆": "\\subseteq", "⫅": "\\subseteq",
    "⊊": "\\subsetneq", "⫋": "\\subsetneq",
    "⊇": "\\supseteq", "⫆": "\\supseteq",
    "⊋": "\\supsetneq", "⫌": "\\supsetneq", }
_SET_INCLUSION = re.compile(
    r"\\(?P<cmd>" + "|".join(
        sorted(_SET_INCLUSION_COMMANDS, key=len, reverse=True)) + r")(?![A-Za-z])"
    r"|(?P<glyph>[" + "".join(_SET_INCLUSION_GLYPHS) + r"])" )
def _set_inclusion(segment: str) -> tuple[str, bool]:
    if not _SET_INCLUSION.search(segment):
        return segment, False
    protected = _protected_spans(segment)
    edits: list[tuple[int, int, str]] = []
    for match in _SET_INCLUSION.finditer(segment):
        if _overlaps(match.start(), match.end(), protected):
            continue
        if _escaped(segment, match.start()):
            continue
        cmd = match.group("cmd")
        if cmd is not None:
            replacement = "\\" + _SET_INCLUSION_COMMANDS[cmd]
        else:
            replacement = _SET_INCLUSION_GLYPHS[match.group("glyph")]
        if segment[match.start():match.end()] == replacement:
            continue
        edits.append((match.start(), match.end(), replacement))
    if not edits:
        return segment, False
    pieces: list[str] = []
    cursor = 0
    for start, end, replacement in edits:
        pieces.append(segment[cursor:start])
        pieces.append(replacement)
        cursor = end
    pieces.append(segment[cursor:])
    return "".join(pieces), True
def _complement(segment: str, context: bool = False) -> tuple[str, bool]:
    has_accent = _ACCENT_COMPLEMENT.search(segment) is not None
    has_accent_cmd = _ACCENT_COMPLEMENT_CMD.search(segment) is not None
    has_text_ocr = _TEXT_COMPLEMENT.search(segment) is not None
    has_orphan = _ORPHAN_COMPLEMENT.search(segment) is not None
    if ("\\partial" not in segment and not has_accent and not has_accent_cmd
            and not has_text_ocr and not has_orphan):
        return segment, False
    protected = _protected_spans(segment)
    context = context or _SET_CONTEXT.search(segment) is not None
    edits: list[tuple[int, int, str]] = []
    if context and has_text_ocr:
        inferred = _missing_complement_subscript(segment)
        for match in _TEXT_COMPLEMENT.finditer(segment):
            subscript = _read_subscript(segment, match.end())
            if subscript is None:
                content, end = None, match.end()
            else:
                content, end = subscript
            if not (_SET_OPERAND.match(segment, end)
                    or _ACCENT_OPERAND.match(segment, end)):
                continue
            sub = (content or "").strip() or inferred
            replacement = "\\complement" + ("_{" + sub + "}" if sub else "")
            edits.append((match.start(), end, replacement))
    if context and has_orphan:
        for match in _ORPHAN_COMPLEMENT.finditer(segment):
            if _overlaps(match.start(), match.end(), protected):
                continue
            sub = (match.group("sub_braced") or match.group("sub_plain")
                   or match.group("bare_sub") or "").strip()
            if not sub:
                continue
            replacement = match.group("lead") + "\\complement_{" + sub + "}"
            edits.append((match.start(), match.end(), replacement))
    if has_accent_cmd:
        for match in _ACCENT_COMPLEMENT_CMD.finditer(segment):
            if _overlaps(match.start(), match.end(), protected):
                continue
            subscript = _read_subscript(segment, match.end())
            if subscript is None:
                content, end = None, match.end()
            else:
                content, end = subscript
            replacement = "\\complement"
            if content is not None:
                replacement += "_{" + content.strip() + "}"
            edits.append((match.start(), end, replacement))
    if has_accent:
        for match in _ACCENT_COMPLEMENT.finditer(segment):
            if _overlaps(match.start(), match.end(), protected):
                continue
            subscript = _read_subscript(segment, match.end())
            if subscript is None:
                content, end = None, match.end()
            else:
                content, end = subscript
            if not (context or _ACCENT_OPERAND.match(segment, end)):
                continue
            replacement = "\\complement"
            if content is not None:
                replacement += "_{" + content.strip() + "}"
            edits.append((match.start(), end, replacement))
    for match in _PARTIAL.finditer(segment):
        if _overlaps(match.start(), match.end(), protected):
            continue
        decoration = _decorated_partial(segment, match.start())
        if decoration is not None:
            start, head_end = decoration
            if _overlaps(start, head_end, protected):
                continue
            subscript = _read_subscript(segment, head_end)
            if subscript is None:
                edits.append((start, head_end, "\\complement"))
            else:
                content, end = subscript
                edits.append((start, end, "\\complement_{" + content.strip() + "}"))
            continue
        if not context:
            continue
        subscript = _read_subscript(segment, match.end())
        if subscript is None:
            continue
        content, sub_end = subscript
        if not _SUBSCRIPT_LETTER.match(content):
            continue
        if not _SET_OPERAND.match(segment, sub_end):
            continue
        edits.append((match.start(), sub_end, "\\complement_{" + content.strip() + "}"))
    if not edits:
        return segment, False
    edits.sort(key=lambda edit: edit[0])
    pieces: list[str] = []
    cursor = 0
    for start, end, replacement in edits:
        if start < cursor:
            continue
        pieces.append(segment[cursor:start])
        pieces.append(replacement)
        cursor = end
    pieces.append(segment[cursor:])
    return "".join(pieces), True
_LEFT_CMD = re.compile(r"\\left(?![A-Za-z])")
_RIGHT_CMD = re.compile(r"\\right(?![A-Za-z])")
_JOIN_CHARS = frozenset("或且、，,；;及与和")
_JOIN_LIMIT = 6
def _outside(pattern: re.Pattern[str], segment: str,
             protected: list[tuple[int, int]]) -> int:
    return sum(1 for match in pattern.finditer(segment)
               if not _overlaps(match.start(), match.end(), protected))
def _delimiter_tail(segment: str, start: int) -> int:
    cursor = _skip_ws(segment, start)
    if segment.startswith("\\{", cursor) or segment.startswith("\\}", cursor):
        return cursor + 2
    if cursor < len(segment) and segment[cursor] in "{}":
        return cursor + 1
    return cursor
def _brace_gap(segment: str, protected: list[tuple[int, int]]) -> int:
    spans = list(protected)
    opens = 0
    closes = 0
    index = 0
    while index < len(segment):
        while spans and index >= spans[0][1]:
            spans.pop(0)
        if spans and spans[0][0] <= index < spans[0][1]:
            index = spans[0][1]
            continue
        char = segment[index]
        if char == "\\":
            name, tail = _read_command(segment, index)
            if name in ("left", "right"):
                index = _delimiter_tail(segment, tail)
                continue
            following = segment[index + 1:index + 2]
            if following == "{":
                opens += 1
            elif following == "}":
                closes += 1
            index += 2
            continue
        if char == "{":
            opens += 1
        elif char == "}":
            closes += 1
        index += 1
    return opens - closes
def _delimiter_gap(segment: str) -> tuple[int, int]:
    protected = _protected_spans(segment)
    return (_outside(_LEFT_CMD, segment, protected)
            - _outside(_RIGHT_CMD, segment, protected),
            _brace_gap(segment, protected))
def _mirror(gap: tuple[int, int], other: tuple[int, int]) -> bool:
    if gap[0] < 0 or gap[1] < 0 or other[0] > 0 or other[1] > 0:
        return False
    return bool((gap[0] or gap[1]) and (other[0] or other[1]))
def _unmatched_braces(segment: str,
                      protected: list[tuple[int, int]]) -> tuple[list[int], list[int]]:
    spans = list(protected)
    stack: list[int] = []
    extra_closes: list[int] = []
    index = 0
    while index < len(segment):
        while spans and index >= spans[0][1]:
            spans.pop(0)
        if spans and spans[0][0] <= index < spans[0][1]:
            index = spans[0][1]
            continue
        char = segment[index]
        if char == "\\":
            name, tail = _read_command(segment, index)
            if name in ("left", "right"):
                index = _delimiter_tail(segment, tail)
                continue
            following = segment[index + 1:index + 2]
            if following == "{":
                stack.append(index + 1)
            elif following == "}":
                if stack:
                    stack.pop()
                else:
                    extra_closes.append(index + 1)
            index += 2
            continue
        if char == "{":
            stack.append(index)
        elif char == "}":
            if stack:
                stack.pop()
            else:
                extra_closes.append(index)
        index += 1
    return stack, extra_closes
def _escape_seam(segment: str, positions: list[int]) -> str:
    chars = list(segment)
    for index in positions:
        if index > 0 and segment[index - 1] == "\\":
            continue
        chars[index] = "\\" + chars[index]
    return "".join(chars)
def _repair_pair(head: str, connector: str, tail: str) -> str | None:
    unmatched_opens, _ = _unmatched_braces(head, _protected_spans(head))
    _, unmatched_closes = _unmatched_braces(tail, _protected_spans(tail))
    joined = (_escape_seam(head, unmatched_opens)
              + ("\\text{" + connector + "}" if connector else "")
              + _escape_seam(tail, unmatched_closes))
    return joined if _delimiter_gap(joined) == (0, 0) else None
def _line_odd_dollars(text: str, index: int) -> bool:
    start = text.rfind("\n", 0, index) + 1
    end = text.find("\n", index)
    line = text[start:len(text) if end < 0 else end]
    count = 0
    cursor = 0
    while cursor < len(line):
        if line[cursor] == "\\":
            cursor += 2
            continue
        if line[cursor] == "$":
            count += 1
        cursor += 1
    return count % 2 == 1
def _merge_split_spans(text: str) -> tuple[str, bool]:
    from app.core.content import latex_style_dict as style
    changed = False
    for _round in range(len(text) // 4 + 2):
        spans = [span for span in style.math_spans(text) if not span[2]]
        merged = False
        for index in range(len(spans) - 1):
            left, right = spans[index], spans[index + 1]
            head = text[left[0]:left[1]]
            tail = text[right[0]:right[1]]
            if head.startswith("$$") or tail.startswith("$$"):
                continue
            gap = text[left[1]:right[0]]
            if "\n" in gap or "\r" in gap or _line_odd_dollars(text, left[0]):
                continue
            connector = gap.strip()
            if (len(connector) > _JOIN_LIMIT
                    or any(char not in _JOIN_CHARS for char in connector)):
                continue
            if not _mirror(_delimiter_gap(head[1:-1]), _delimiter_gap(tail[1:-1])):
                continue
            body = _repair_pair(head[1:-1], connector, tail[1:-1])
            if body is None:
                continue
            text = text[:left[0]] + "$" + body + "$" + text[right[1]:]
            changed = merged = True
            break
        if not merged:
            break
    return text, changed
def normalize_span(segment: str, context: bool = False) -> tuple[str, list[str]]:
    rules: list[str] = []
    segment, env_hit = _cases_envs(segment)
    if env_hit:
        rules.append("cases_env")
    segment, log_hit = _log_functions(segment)
    if log_hit:
        rules.append("log_function")
    segment, cases_hit = _cases(segment)
    if cases_hit:
        rules.append("cases")
    segment, right_hit = _right_delimiters(segment)
    if right_hit:
        rules.append("right_delimiter")
    segment, set_hit = _number_sets(segment)
    if set_hit:
        rules.append("number_set")
    segment, big_hit = _binary_set_ops(segment)
    if big_hit:
        rules.append("set_operator")
    segment, inclusion_hit = _set_inclusion(segment)
    if inclusion_hit:
        rules.append("set_inclusion")
    segment, complement_hit = _complement(segment, context)
    if complement_hit:
        rules.append("complement")
    return segment, rules
def _set_context_near(text: str, start: int, end: int, radius: int = 40) -> bool:
    window = text[max(0, start - radius):start] + text[end:min(len(text), end + radius)]
    return _SET_CONTEXT.search(window) is not None
def normalize_with_rules(text: str) -> tuple[str, list[str]]:
    if not isinstance(text, str):
        return "", []
    from app.core.content import latex_style_dict as style
    text, merged = _merge_split_spans(text)
    rules: list[str] = ["delimiter_split"] if merged else []
    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in style.math_spans(text):
        pieces.append(text[cursor:start])
        segment, hits = normalize_span(
            text[start:end], _set_context_near(text, start, end))
        pieces.append(segment)
        for name in hits:
            if name not in rules:
                rules.append(name)
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces), rules
def normalize_complement(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    from app.core.content import latex_style_dict as style
    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in style.math_spans(text):
        pieces.append(text[cursor:start])
        segment, _hit = _complement(
            text[start:end], _set_context_near(text, start, end))
        pieces.append(segment)
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)
def normalize(text: str) -> str:
    return normalize_with_rules(text)[0]
