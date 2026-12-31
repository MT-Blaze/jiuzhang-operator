from __future__ import annotations
import re
from typing import Any
from app.core.content import (
    blank_slots, cfrac_norm, dollar_number, latex_norm, latex_style_dict,
    math_markdown, notation_norm, question_markup, question_rules, script_norm, )
from app.core.content.section_head import (
    is_section_head, section_kind, strip_section_heads,  # noqa: F401  门面再导出
)
def normalize_latex(text: str) -> str:
    """底层文本整理（定界符/记号/指数上划线）；入库唯一链见 latex_normalize。"""
    if not isinstance(text, str):
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"(?<!\\)\\\(", "$", text)
    text = re.sub(r"(?<!\\)\\\)", "$", text)
    text = re.sub(r"(?<!\\)\\\[", "$$", text)
    text = re.sub(r"(?<!\\)\\\]", "$$", text)
    text = cfrac_norm.promote(text)
    text = notation_norm.normalize(text)
    # rewrite_text_aliases 内部已跑 script_norm（指数分式/overline），不重复跑。
    text = latex_norm.rewrite_text_aliases(text)
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
_DELIMITER_HEADS = frozenset("([")
_CHOICES_BLOCK = re.compile(r"\\begin\{choices\}([\s\S]*?)\\end\{choices\}")
_LIST_ENV = re.compile(r"[ \t]*\\(?:begin|end)\{(?:enumerate|itemize)\}[ \t]*\n?")
_CHOICES_ITEM = re.compile(r"\\item(?![A-Za-z])\s*")
_LIST_ITEM = re.compile(r"\\item(?![A-Za-z])\s*")
_DISPLAYSTYLE = re.compile(r"\\displaystyle\s*")
_TEXT_MACROS = re.compile(r"\\(textbf|textit|emph)\{([^{}]*)\}")
_MACRO_MARK = {"textbf": "**", "textit": "*", "emph": "*"}
_WHITESPACE_DIRT = re.compile(r"[ \t]+\n|\n{3,}|\r|\u200b|\ufeff")
MAX_CLEAN_OPTIONS = 8
def _math_delimiters(text: str) -> bool:
    index = 0
    while index < len(text) - 1:
        if text[index] == "\\":
            if text[index + 1] in _DELIMITER_HEADS:
                return True
            index += 2
            continue
        index += 1
    return False
def _clean_fragment(text: str, rules: list[str]) -> str:
    if _math_delimiters(text):
        rules.append("delimiters")
    if latex_style_dict.contains_alias(text):
        rules.append("symbols")
    if _DISPLAYSTYLE.search(text):
        text = _DISPLAYSTYLE.sub("", text)
        rules.append("displaystyle")
    def macro(match: re.Match[str]) -> str:
        rules.append(match.group(1))
        mark = _MACRO_MARK[match.group(1)]
        return mark + match.group(2) + mark
    text = _TEXT_MACROS.sub(macro, text)
    if _LIST_ENV.search(text):
        text = _LIST_ENV.sub("", text)
        rules.append("list")
    if _LIST_ITEM.search(text):
        text = _LIST_ITEM.sub("· ", text)
        rules.append("list")
    if _WHITESPACE_DIRT.search(text):
        rules.append("whitespace")
    normalized = normalize_latex(text)
    normalized, unwrapped = dollar_number.unwrap_bare_number_dollars(normalized)
    if unwrapped:
        rules.append("dollar_number")
    written = latex_norm.clean(normalized)
    if written["changed"]:
        rules.extend(written["rules"])
        return written["text"]
    return normalized
def _rewrite_blank_slots(text: str, rules: list[str],
                         warnings: list[str]) -> str:
    cleaned, found = blank_slots.rewrite(text, blank_slots.CONTEXT_KINDS)
    if cleaned != text and "fillin" not in rules:
        rules.append("fillin")
    warnings.extend(found)
    return cleaned
def clean_dirty_latex(text: Any) -> dict[str, Any]:
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": [], "options": [],
                "warnings": []}
    rules: list[str] = []
    warnings: list[str] = []
    body = text
    raw_options: list[str] = []
    block = _CHOICES_BLOCK.search(body)
    if block:
        pieces = [piece.strip() for piece in _CHOICES_ITEM.split(block.group(1))]
        raw_options = [piece for piece in pieces if piece]
        if len(raw_options) < 2:
            raw_options = []
        else:
            body = body[: block.start()] + body[block.end():]
            rules.append("choices")
    cleaned = _rewrite_blank_slots(_clean_fragment(body, rules), rules, warnings)
    options = [
        {"key": chr(ord("A") + index),
         "content": _rewrite_blank_slots(_clean_fragment(item, rules),
                                          rules, warnings)}
        for index, item in enumerate(raw_options[:MAX_CLEAN_OPTIONS]) ]
    return {
        "text": cleaned,
        "changed": cleaned != text,
        "rules": list(dict.fromkeys(rules)),
        "options": options,
        "warnings": list(dict.fromkeys(warnings)), }
_ENV_BETWEEN_RE = re.compile(r"(\\end\{[A-Za-z]+\})[ \t\r\n]*(?=\\begin\{)")
_ENV_EMPTY_RE = re.compile(r"(\\begin\{([A-Za-z]+)\})[ \t\r\n]*(?=\\end\{\2\})")
def normalize_exam_source_env_spacing(text: Any) -> str:
    out = _ENV_BETWEEN_RE.sub(r"\1\n", str(text or ""))
    return _ENV_EMPTY_RE.sub(r"\1\n\n", out)
def clean_exam_source(text: Any) -> dict[str, Any]:
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": [], "unknown": [],
                "warnings": []}
    rules: list[str] = []
    warnings: list[str] = []
    if _math_delimiters(text):
        rules.append("delimiters")
    if latex_style_dict.contains_alias(text):
        rules.append("symbols")
    if _WHITESPACE_DIRT.search(text):
        rules.append("whitespace")
    normalized = normalize_latex(text)
    written = latex_norm.clean(normalized)
    for name in written["rules"]:
        if name not in rules:
            rules.append(name)
    cleaned = written["text"] if written["changed"] else normalized
    cleaned = _rewrite_blank_slots(cleaned, rules, warnings)
    spaced = normalize_exam_source_env_spacing(cleaned)
    if spaced != cleaned:
        cleaned = spaced
        rules.append("env_spacing")
    return {
        "text": cleaned,
        "changed": cleaned != text,
        "rules": rules,
        "unknown": written["unknown"],
        "warnings": list(dict.fromkeys(warnings)), }
PAREN = blank_slots.PAREN
FILLIN = blank_slots.FILLIN
_PAREN_TOKEN = re.compile(blank_slots.PAREN_TOKEN)
_MULTI_MARK_RE = re.compile(r"[（(]\s*多选\s*[）)]")
_IMAGE_BLOCK_SRC = (
    r"!\[[^\]]*\]\(\s*[^)\s][^)]*\)"
    r"|<img\b[^>]*>"
    r"|@@JZOIMG\d+@@" )
_TAIL_PUNCT = r"[ \t\u3000\xa0$。．.；;：:！!？?…，,、]"
_TRAILING_IMAGE_RE = re.compile(
    rf"(?:[ \t]*\n)*[ \t]*(?:\$[ \t]*(?P<wrapped>{_IMAGE_BLOCK_SRC})[ \t]*\$"
    rf"|(?P<bare>{_IMAGE_BLOCK_SRC}))[ \t]*"
    rf"(?P<paren>{blank_slots.PAREN_TOKEN})?"
    rf"{_TAIL_PUNCT}*\Z",
    re.I, )
def _split_trailing_image_blocks(text: str) -> tuple[str, list[str]]:
    core = str(text or "").rstrip()
    blocks: list[str] = []
    while True:
        match = _TRAILING_IMAGE_RE.search(core)
        if match is None:
            return core, blocks
        blocks.insert(0, match.group("wrapped") or match.group("bare"))
        core = core[:match.start()].rstrip()
def _join_trailing_image_blocks(core: str, blocks: list[str]) -> str:
    if not blocks:
        return core
    body = str(core or "").rstrip()
    joined = "\n\n".join(blocks)
    return body + "\n\n" + joined if body else joined
def _append_fillin(text: str) -> str:
    text = text.rstrip()
    if text and text[-1].isascii() and (text[-1].isalnum() or text[-1] in "$}"):
        return text + " " + FILLIN
    return text + FILLIN
_TERMINAL = re.compile(r"[。；：！？…;:!?]\s*$")
_BLOCK_HEAD = re.compile(
    r"^\s*(?:\\begin\{|\\end\{|\\item(?![A-Za-z])|[（(]\s*\d{1,3}\s*[）)]"
    r"|\d{1,3}\s*[.．、]|[①②③④⑤⑥⑦⑧⑨⑩]|[（(]\s*多选\s*[）)]|【)")
_NUMERIC_FRAGMENT = re.compile(r"^\d{1,4}(?:\.\d{1,4})?$")
# 表格行不能被折行合并吞掉：Markdown 竖线表、HTML 表格标签、tabular 环境里的
# 每一行各自成行（否则 `| a |\n| --- |` 会被拼成 `| a || --- |`，表格再也认不出）。
_TABLE_TAG = re.compile(
    r"^\s*</?(?:table|thead|tbody|tfoot|tr|td|th|caption|colgroup|col)\b", re.I)
_TABLE_OPEN = re.compile(r"\\begin\{tabular\}|<table\b", re.I)
_TABLE_CLOSE = re.compile(r"\\end\{tabular\}|</table\s*>", re.I)
def _is_table_line(line: str) -> bool:
    return line.lstrip().startswith("|") or bool(_TABLE_TAG.match(line))
_FUNC_GLUE = re.compile(
    r"\\(arcsin|arccos|arctan|cot|sec|csc|sin|cos|tan|log|ln|lg)(?=[A-Z])")
_PARALLEL = re.compile(r"(^|[^:/])//")
_KINDS = {
    "choice": "single_choice", "单选": "single_choice", "single": "single_choice",
    "multiple": "multiple_choice", "多选": "multiple_choice",
    "fill": "fill_blank", "blank": "fill_blank", "填空": "fill_blank",
    "填空题": "fill_blank",
    "proof": "proof", "证明": "proof", "解答": "solution", }
def _kind_of(kind: Any) -> str:
    text = str(kind or "").strip().lower()
    return _KINDS.get(text, text)
def _choice_slot(text: str, multi: bool) -> str:
    del multi  # 入参保留给调用方兼容；多选标记不再写进题干。
    text = _MULTI_MARK_RE.sub("", text)
    core, image_blocks = _split_trailing_image_blocks(text)
    if image_blocks:
        core = _PAREN_TOKEN.sub("", core).rstrip()
        core = blank_slots.strip_trailing_hand_slots(core)
        return _join_trailing_image_blocks(core + PAREN, image_blocks)
    text = core
    text = blank_slots.remove(text, blank_slots.CHOICE_KINDS).rstrip()
    text, tail = blank_slots.collapse_trailing_slots(text)
    text = text.rstrip()
    hand_slot = tail is not None and tail.kind == blank_slots.KIND_SLOT_PAREN
    if hand_slot:
        text = blank_slots.replace_trailing_slot(text, tail, PAREN)
        hand_slot = False
    filled_at = blank_slots.trailing_filled_paren(text)
    kept = [False]
    def keep_first(match: re.Match[str]) -> str:
        if kept[0]:
            return ""
        kept[0] = True
        return match.group(0)
    text = _PAREN_TOKEN.sub(keep_first, text)
    if not kept[0] and not hand_slot and filled_at < 0:
        text += PAREN
    return text
def _blank_slot(text: str) -> tuple[str, list[str]]:
    return blank_slots.rewrite(text, blank_slots.SLOT_KINDS)
def finalize_answer_slots(document: Any) -> dict[str, Any]:
    if not isinstance(document, dict):
        return {}
    stem = document.get("stem")
    if isinstance(stem, str) and stem:
        section = strip_section_heads(stem)
        cleaned = section["text"]
        cleaned, score_marker = question_rules.strip_leading_score_marker(cleaned)
        if score_marker:
            cleaned = question_rules.normalize_roman_labels(cleaned)
        head_only = is_section_head(cleaned)
        kind = _kind_of(document.get("type"))
        if not kind and section["kind"]:
            kind = section["kind"]
            document["type"] = kind
        core, image_blocks = _split_trailing_image_blocks(cleaned)
        early = normalize_question_notation(cleaned)
        if early["changed"]:
            cleaned = early["text"]
            core, image_blocks = _split_trailing_image_blocks(cleaned)
        if image_blocks and kind in ("single_choice", "multiple_choice"):
            core = _PAREN_TOKEN.sub("", core).rstrip()
            core = blank_slots.strip_trailing_hand_slots(core)
            cleaned = _join_trailing_image_blocks(core + PAREN, image_blocks)
        elif image_blocks:
            core, _slot = blank_slots.collapse_trailing_slots(core)
            cleaned = _join_trailing_image_blocks(core, image_blocks)
        else:
            cleaned, slot = blank_slots.collapse_trailing_slots(cleaned)
            if kind in ("single_choice", "multiple_choice") \
                    and slot is not None \
                    and slot.kind == blank_slots.KIND_SLOT_PAREN:
                cleaned = blank_slots.replace_trailing_slot(cleaned, slot, PAREN)
        if kind in ("solution", "proof"):
            rewritten, _blank_warnings = blank_slots.rewrite(
                cleaned, blank_slots.CONTEXT_KINDS)
            cleaned = rewritten
        if kind == "fill_blank" and not head_only:
            if (not _PAREN_TOKEN.search(cleaned)
                    and "\\fillin" not in cleaned
                    and not blank_slots.count_blanks(cleaned)):
                cleaned = _append_fillin(cleaned)
        cleaned = standardize_math_symbols(
            normalize_math_symbols(repair_stray_dollars(cleaned))["text"])
        cleaned = normalize_question_notation(cleaned)["text"]
        cleaned = math_markdown.ensure_fillin_period(cleaned)
        if cleaned != stem:
            document["stem"] = cleaned
    solution = document.get("solution")
    if isinstance(solution, str) and solution:
        repaired = standardize_math_symbols(
            normalize_math_symbols(repair_stray_dollars(solution))["text"])
        repaired = normalize_question_notation(repaired)["text"]
        repaired = math_markdown.ensure_fillin_period(repaired)
        if repaired != solution:
            document["solution"] = repaired
    solutions = document.get("solutions")
    if isinstance(solutions, list):
        for item in solutions:
            if isinstance(item, dict) and isinstance(item.get("content"), str):
                fixed = math_markdown.ensure_fillin_period(item["content"])
                if fixed != item["content"]:
                    item["content"] = fixed
    options = document.get("options")
    if isinstance(options, list):
        for option in options:
            if isinstance(option, dict) and isinstance(option.get("content"), str):
                content = standardize_math_symbols(
                    normalize_math_symbols(repair_stray_dollars(option["content"]))["text"])
                content = normalize_question_notation(content)["text"]
                content = math_markdown.ensure_fillin_period(content)
                if content != option["content"]:
                    option["content"] = content
    answer = document.get("answer")
    if isinstance(answer, dict):
        for key in ("content", "final"):
            value = answer.get(key)
            if isinstance(value, str) and value:
                cleaned = normalize_question_notation(value)["text"]
                cleaned = math_markdown.ensure_fillin_period(cleaned)
                if cleaned != value:
                    answer[key] = cleaned
    elif isinstance(answer, str) and answer:
        fixed = math_markdown.ensure_fillin_period(answer)
        if fixed != answer:
            document["answer"] = fixed
    prompt = document.get("prompt")
    if isinstance(prompt, str) and prompt:
        cleaned = normalize_question_notation(prompt)["text"]
        cleaned = math_markdown.ensure_fillin_period(cleaned)
        if cleaned != prompt:
            document["prompt"] = cleaned
    source = document.get("source")
    if isinstance(source, dict):
        for key, value in source.items():
            if isinstance(value, str) and value:
                fixed = math_markdown.ensure_fillin_period(value)
                if fixed != value:
                    source[key] = fixed
    # 罗马小问标号、题头分值（已在开头剥离）与选项图改判统一收口；幂等。
    question_rules.apply_document_rules(document, score=False)
    return document
def clean_answer_slot(text: Any, kind: Any) -> dict[str, Any]:
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": [], "warnings": []}
    kind = _kind_of(kind)
    warnings: list[str] = []
    if kind in ("single_choice", "multiple_choice"):
        out = _choice_slot(text, kind == "multiple_choice")
    elif kind == "fill_blank":
        out, warnings = _blank_slot(text)
    elif kind in ("solution", "proof"):
        out, warnings = blank_slots.rewrite(text, blank_slots.CONTEXT_KINDS)
    else:
        out = text
    return {"text": out, "changed": out != text,
            "rules": ["answer_slot"] if out != text else [],
            "warnings": warnings}
def _is_fragment(line: str) -> bool:
    core = line.strip()
    return bool(_NUMERIC_FRAGMENT.match(core)) and sum(ch.isdigit() for ch in core) <= 4
def _join_lines(prev: str, cur: str) -> str:
    if prev and cur and prev[-1].isascii() and prev[-1].isalnum() \
            and cur[0].isascii() and cur[0].isalnum():
        return prev + " " + cur
    return prev + cur
def merge_wrapped_lines(text: Any, label: str = "") -> dict[str, Any]:
    if not isinstance(text, str):
        return {"text": "", "changed": False, "warnings": []}
    out: list[str] = []
    warnings: list[str] = []
    prev_blank = True
    barrier = False
    in_table = False
    for order, raw in enumerate(text.split("\n"), start=1):
        line = raw.rstrip()
        if not line.strip():
            if out and out[-1] != "":
                out.append("")
            prev_blank = True
            barrier = False
            in_table = False
            continue
        cur = line.strip()
        fragment = _is_fragment(cur)
        opens = bool(_TABLE_OPEN.search(cur))
        closes = bool(_TABLE_CLOSE.search(cur))
        table_line = in_table or opens or _is_table_line(line)
        if prev_blank or not out or out[-1] == "":
            out.append(cur)
        elif (barrier or table_line or _is_table_line(out[-1])
              or _BLOCK_HEAD.match(line) or _TERMINAL.search(out[-1])):
            if fragment and not barrier:
                warnings.append(
                    "%s第 %d 行「%s」像被拆开的分数碎片，未并入上一行，请人工核对"
                    % (label, order, cur))
            out.append(cur)
        elif fragment:
            warnings.append(
                "%s第 %d 行「%s」像被拆开的分数碎片，未并入上一行，请人工核对"
                % (label, order, cur))
            out.append(cur)
        else:
            out[-1] = _join_lines(out[-1], cur)
        if opens:
            in_table = not closes
        elif closes:
            in_table = False
        prev_blank = False
        barrier = fragment
    merged = "\n".join(out)
    merged = re.sub(r"\n{3,}", "\n\n", merged).strip()
    return {"text": merged, "changed": merged != text, "warnings": warnings}
def normalize_math_symbols(text: Any) -> dict[str, Any]:
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": []}
    original = text
    text = question_markup.normalize_triangle_notation(text)["text"]
    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in latex_style_dict.math_spans(text):
        pieces.append(text[cursor:start])
        segment = text[start:end]
        segment = _FUNC_GLUE.sub(lambda match: "\\" + match.group(1) + " ", segment)
        segment = _PARALLEL.sub(lambda match: match.group(1) + "\\parallel ", segment)
        pieces.append(segment)
        cursor = end
    pieces.append(text[cursor:])
    out = "".join(pieces)
    return {"text": out, "changed": out != original,
            "rules": ["symbols"] if out != original else []}
def break_solution_sentences(text: Any) -> dict[str, Any]:
    if not isinstance(text, str) or not text:
        return {"text": "", "changed": False, "rules": []}
    protected = [False] * len(text)
    for start, end, _unclosed in latex_style_dict.math_spans(text):
        for index in range(max(0, start), min(len(text), end)):
            protected[index] = True
    pieces: list[str] = []
    brace_depth = 0
    index = 0
    while index < len(text):
        char = text[index]
        if protected[index]:
            pieces.append(char)
            index += 1
            continue
        escaped = index > 0 and text[index - 1] == "\\"
        if char == "{" and not escaped:
            brace_depth += 1
        elif char == "}" and not escaped and brace_depth > 0:
            brace_depth -= 1
        if brace_depth == 0 and char in ("。", "；"):
            pieces.append(char)
            index += 1
            if index < len(text) and text[index] != "\n":
                pieces.append("\n")
                while index < len(text) and text[index] in " \t":
                    index += 1
            continue
        if (brace_depth == 0 and text.startswith("综上", index)
                and pieces and pieces[-1] != "\n"
                and not pieces[-1].endswith((" ", "\t"))):
            pieces.append("\n")
        pieces.append(char)
        index += 1
    out = "".join(pieces)
    out = re.sub(r"[ \t]+\n", "\n", out)
    out = re.sub(r"\n[ \t]+", "\n", out)
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return {"text": out, "changed": out != text,
            "rules": ["solution_break"] if out != text else []}
_STRAY_CLOSE_DOLLAR = re.compile(r"(?<!\$)\$[ \t　]*(?<!\$)\$(?=[;；,，.。、])")
_STRAY_LETTER_LIST_DOLLAR = re.compile(
    r"\$([A-Z](?:[ \t]*[,，、][ \t]*[A-Z])*)([ \t]*[,，、][ \t]*)\$([A-Z])\$")
_LINE_MISSING_OPEN = re.compile(r"^([ \t]*)([^一-鿿$\n]+)\$")
_CIRCLED_LABEL = "①-⑳"
_LABEL_MISSING_OPEN = re.compile(
    r"([;；,，、])[ \t]*(?:"
    r"([" + _CIRCLED_LABEL + r"])([^一-鿿$\n]*[^\s一-鿿$\n][^一-鿿$\n]*)\$"
    r"|([A-H])\$(?![A-Za-z0-9\\]))")
_MATHISH_PREFIX = re.compile(r"[=<>≤≥≠+\-−*/^_\\]")
def _line_has_complete_math(line: str) -> bool:
    """行内已有完整 ``$...$`` 数学段（段内无汉字、定界成对）时不缺左定界符。"""
    index = 0
    length = len(line)
    while index < length:
        if line[index] == "\\":
            index += 2
            continue
        if line[index] != "$":
            index += 1
            continue
        if index + 1 < length and line[index + 1] == "$":
            end = line.find("$$", index + 2)
            if end < 0 or re.search(r"[一-鿿]", line[index + 2:end]):
                return False
            index = end + 2
            continue
        cursor = index + 1
        while cursor < length:
            if line[cursor] == "\\":
                cursor += 2
                continue
            if line[cursor] == "$":
                break
            cursor += 1
        if cursor >= length or re.search(r"[一-鿿]", line[index + 1:cursor]):
            return False
        return True
    return False
def repair_stray_dollars(text: Any) -> str:
    if not isinstance(text, str) or "$" not in text:
        return text if isinstance(text, str) else ""
    out = _STRAY_LETTER_LIST_DOLLAR.sub(
        lambda m: "$" + m.group(1) + m.group(2) + m.group(3) + "$", text)
    out = _STRAY_CLOSE_DOLLAR.sub("$", out)
    lines: list[str] = []
    in_table = False
    for line in out.split("\n"):
        # 表格行（HTML/Markdown/tabular）里的 $ 属于单元格公式，整行开头不是缺左定界符；
        # 如 <table><tr><td>$\frac{1}{3}$... 曾被误补成 "$<table>..."，把整段解析的花括号/
        # 定界符门禁带崩（B-234 第 18 题）。
        opens = bool(_TABLE_OPEN.search(line))
        closes = bool(_TABLE_CLOSE.search(line))
        table_line = in_table or opens or _is_table_line(line)
        if opens and not closes:
            in_table = True
        elif closes:
            in_table = False
        if table_line:
            lines.append(line)
            continue
        match = _LINE_MISSING_OPEN.match(line)
        if match:
            prefix = match.group(2)
            circled = re.match(r"^[ \t]*([①-⑳])(.*)$", prefix)
            circled_tail = circled.group(2).strip() if circled else ""
            if (not re.search(r"[一-鿿]", prefix)
                    and (_MATHISH_PREFIX.search(prefix)
                         or (circled is not None and circled_tail))
                    and not (circled is None and _line_has_complete_math(line))):
                lead = match.group(1)
                if circled is not None and circled_tail:
                    label_end = len(circled.group(1))
                    line = lead + line[len(lead):len(lead) + label_end] + " $" \
                        + line[len(lead) + label_end:].lstrip()
                else:
                    line = lead + "$" + line[len(lead):]
        lines.append(line)
    out = "\n".join(lines)
    def reopen_label(match: re.Match[str]) -> str:
        line_start = out.rfind("\n", 0, match.start()) + 1
        if out.count("$", line_start, match.start()) % 2 == 1:
            return match.group(0)
        if match.group(2) is not None:
            content = match.group(3).strip()
            return "%s %s $%s$" % (match.group(1), match.group(2), content)
        return "%s $%s$" % (match.group(1), match.group(4))
    out = _LABEL_MISSING_OPEN.sub(reopen_label, out)
    return question_markup.repair_unmatched_dollars(out)
def normalize_question_notation(text: Any) -> dict[str, Any]:
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": []}
    updated, rules = question_markup.normalize_markup(text)
    updated, _script_changed, script_rules = script_norm.normalize(updated)
    for name in script_rules:
        if name not in rules:
            rules.append(name)
    return {"text": updated, "changed": updated != text, "rules": rules}
def standardize_math_symbols(text: Any) -> str:
    if not isinstance(text, str) or not text:
        return text if isinstance(text, str) else ""
    return latex_style_dict.clean_for_write(text)["text"]
def clean_recognized_text(text: Any, kind: Any = "", label: str = "") -> dict[str, Any]:
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": [], "warnings": []}
    original = text
    rules: list[str] = []
    warnings: list[str] = []
    section = strip_section_heads(text)
    if section["changed"]:
        rules.append("section_head")
        text = section["text"]
    promoted = cfrac_norm.promote(text)
    if promoted != text:
        rules.append("cfrac")
        text = promoted
    dollars = repair_stray_dollars(text)
    if dollars != text:
        rules.append("dollar_delimiter")
        text = dollars
    families = notation_norm.normalize(text)
    if families != text:
        rules.append("notation")
        text = families
    symbols = normalize_math_symbols(text)
    text = symbols["text"]
    rules.extend(symbols["rules"])
    merged = merge_wrapped_lines(text, label)
    text = merged["text"]
    warnings.extend(merged["warnings"])
    if merged["changed"]:
        rules.append("line_wrap")
    if "解析" in str(label):
        broken = break_solution_sentences(text)
        text = broken["text"]
        rules.extend(broken["rules"])
    early = normalize_question_notation(text)
    text = early["text"]
    rules.extend(early["rules"])
    slot = clean_answer_slot(text, kind)
    text = slot["text"]
    rules.extend(slot["rules"])
    warnings.extend(slot["warnings"])
    marked = normalize_question_notation(text)
    text = marked["text"]
    rules.extend(marked["rules"])
    periodized = math_markdown.ensure_fillin_period(text)
    if periodized != text:
        text = periodized
        if "fillin_period" not in rules:
            rules.append("fillin_period")
    if "题干" in str(label):
        stripped, score_marker = question_rules.strip_leading_score_marker(text)
        if score_marker:
            text = stripped
            if "score_header" not in rules:
                rules.append("score_header")
    romanized = question_rules.normalize_roman_labels(text)
    if romanized != text:
        text = romanized
        if "roman_subitem" not in rules:
            rules.append("roman_subitem")
    return {"text": text, "changed": text != original,
            "rules": list(dict.fromkeys(rules)),
            "warnings": list(dict.fromkeys(warnings))}
