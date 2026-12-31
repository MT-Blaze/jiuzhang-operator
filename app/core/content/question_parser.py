from __future__ import annotations
import copy
import re
import unicodedata
from typing import Any
from app.core.content import blank_slots, dollar_number, latex_style_dict, question_rules
from app.core.content.question_images import is_remote_image, strip_derived_fields
from app.core.content.question_text import (
    clean_dirty_latex,
    clean_exam_source,
    normalize_latex, )
__all__ = [
    "normalize_latex",
    "clean_dirty_latex",
    "split_options",
    "extract_answer",
    "count_blanks",
    "sanity_check",
    "parse_question",
    "clean_question", ]
_OPTION_LINE = re.compile(
    r"^\s*(?:[（(]\s*([A-HＡ-Ｈ])\s*[)）]"
    r"|([A-HＡ-Ｈ])\s*(?:[（(](?=\s*[0-9A-Za-z\\])|[.．、:：)）]))\s*(.*)$" )
_OPTION_INLINE = re.compile(
    r"(?:^|[\s；;：:（(）)】\]\}，,、])([A-HＡ-Ｈ])\s*"
    r"(?:[（(](?=\s*[0-9A-Za-z\\])|[.．、:：)）])\s*")
_INLINE_MIN_OPTIONS = 3
_GLUED_MIN_OPTIONS = 4
_FULL_CHOICE_OPTIONS = 4
_OPTION_GAP_MESSAGE = "选项只识别到 3 项（A～C）；若原题是四选一，D 项可能在导入时丢失，请对照原卷补齐"
_OPTION_GAP_NOTE = "只拆出 3 个选项（A～C），原题若是四选一请补上第 4 项"
_LONE_LETTER = re.compile(r"^[A-HＡ-Ｈ]$")
_PAREN_BIND = re.compile(r"[A-HＡ-Ｈ]\s*[（(]")
_PAREN_OPTION_NOTE = "选项标签含括号分隔（如 D(），已按 A～D 拆出选项"
_DISPLAY_LINE = re.compile(r"^\s*(?:\$\$(.+?)\$\$|\\\[(.+?)\\\])\s*$")
_EMPTY_PAREN_TAIL = re.compile(r"[（(]\s*[）)]$")
_TAIL_OPTION_NOTE = ("检测到 4 个尾部 $$ 公式块且题干以空括号收尾，"
                     "已按 A～D 还原为选项；只恢复定界符，未改公式内容")
_GLUED_LABEL = re.compile(
    r"\$\s*(?:\\mathrm|\\text|\\mathbf)?\s*\{?\s*([A-H])\s*\}?\s*\$[.．:：]"
    r"|\$\s*(?:\\mathrm|\\text|\\mathbf)?\s*\{?\s*([A-H])\s*[.．:：]\s*\}?\s*\$"
    r"|\\mathrm\s*\{\s*([A-H])\s*[.．:：]\s*\}")
_GLUED_OPTION_NOTE = ("选项标签混在公式里（如 $A$.、\\mathrm{B.}），"
                      "已按 A～D 拆出并给每项补 $ 定界符；公式内容未改")
_ANSWER_PATTERNS = (
    re.compile(r"【\s*答\s*案\s*】\s*([^\n]*)"),
    re.compile(r"(?:故\s*)?答\s*案\s*[：:]\s*([^\n]*)"),
    re.compile(r"^[ \t]*答\s*[：:]\s*([^\n]*)", re.M), )
_ANSWER_TAIL = re.compile(r"【\s*(?:解析|分析|详解|点睛|点评)\s*】|(?:解析|分析)\s*[：:]")
_SECTION_START = re.compile(r"^\s*(?:【|解析|分析|详解|点睛|点评|答案|答\s*[：:])")
_INLINE_SECTION = re.compile(
    r"(?:^|\s)(?:【[^】]*】|(?:解析|分析|详解|点睛|点评|答案|答)\s*[：:])"
    r"|^[ \t]*(?:#{1,6}[ \t]|[一二三四五六七八九十]+、)", re.M)
_HTML_TAG = re.compile(r"<[A-Za-z/][^>]*>")
_IMAGE_REF = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\{[^}]*\}|!\[[^\]]*\]\([^)]*\)")

_LEFT_RIGHT_CMD_RE = re.compile(r"\\(left|right)(?![A-Za-z])")
def _line_column(text: str, position: int) -> tuple[int, int]:
    position = max(0, min(int(position), len(text)))
    line = text.count("\n", 0, position) + 1
    column = position - text.rfind("\n", 0, position)
    return line, column
def _brace_fault(segment: str) -> tuple[int, str] | None:
    """数学段花括号配平；返回（问题字符下标, unclosed_open/unmatched_close）。"""
    stack: list[int] = []
    index = 0
    while index < len(segment):
        char = segment[index]
        if char == "\\":
            index += 2  # \\{ / \\} 是字面花括号；\\\\ 是行分隔命令，跳过两个字符
            continue
        if char == "{":
            stack.append(index)
        elif char == "}":
            if not stack:
                return index, "unmatched_close"
            stack.pop()
        index += 1
    if stack:
        return stack[-1], "unclosed_open"
    return None
def _left_right_fault(segment: str) -> tuple[int, int, int] | None:
    """\\left/\\right 配平（只看独立命令，\\leftarrow/\\rightarrow 不算）。"""
    stack: list[int] = []
    left_count = right_count = 0
    for match in _LEFT_RIGHT_CMD_RE.finditer(segment):
        if match.group(1) == "left":
            left_count += 1
            stack.append(match.start())
        else:
            right_count += 1
            if stack:
                stack.pop()
            else:
                return match.start(), left_count, right_count
    if stack:
        return stack[-1], left_count, right_count
    return None

def _line_math_state(text: str) -> list[bool]:
    state: list[bool] = []
    inside = False
    i = 0
    n = len(text)
    while i < n:
        if text[i] == "\\" and i + 1 < n:
            state.append(inside)
            state.append(inside)
            i += 2
            continue
        if text.startswith("$$", i):
            state.append(inside)
            state.append(inside)
            i += 2
            inside = not inside
            continue
        if text[i] == "$":
            inside = not inside
        state.append(inside)
        i += 1
    return state
def _math_spans(text: str) -> list[tuple[int, int, bool]]:
    return latex_style_dict.math_spans(text)
def _label(raw: str) -> str:
    return unicodedata.normalize("NFKC", raw).upper()
def _match_label(match: re.Match[str]) -> str:
    return _label(next(value for value in match.groups() if value))
def _label_runs(matches: list[re.Match[str]]) -> list[list[re.Match[str]]]:
    runs: list[list[re.Match[str]]] = []
    current: list[re.Match[str]] = []
    for match in matches:
        label = _match_label(match)
        if label == "A":
            if current:
                runs.append(current)
            current = [match]
        elif current and label == chr(ord("A") + len(current)):
            current.append(match)
        else:
            if current:
                runs.append(current)
            current = []
    if current:
        runs.append(current)
    return runs
def _consecutive(labels: list[str]) -> bool:
    return bool(labels) and labels == [chr(ord("A") + index) for index in range(len(labels))]
def _paren_separator(segment: str) -> bool:
    return bool(_PAREN_BIND.search(segment))
def _has_following_label(rest: str, expected: str) -> bool:
    if not rest or not ("A" <= expected <= "H"):
        return False
    return any(_match_label(match) == expected
               for match in _OPTION_INLINE.finditer(" " + rest))
def _tail_display_options(text: str) -> dict[str, Any] | None:
    lines = text.split("\n")
    blocks: list[str] = []
    index = len(lines) - 1
    while index >= 0 and not lines[index].strip():
        index -= 1
    while index >= 0:
        match = _DISPLAY_LINE.match(lines[index])
        if not match:
            break
        blocks.append(match.group(1) if match.group(1) is not None else match.group(2))
        index -= 1
    if len(blocks) != 4:
        return None
    stem = "\n".join(lines[: index + 1]).strip()
    if not stem or not _EMPTY_PAREN_TAIL.search(stem.split("\n")[-1].strip()):
        return None
    options = [{"label": chr(ord("A") + position), "text": "$" + inner + "$"}
               for position, inner in enumerate(reversed(blocks))]
    return {"stem": stem, "options": options, "split": True, "tail": "",
            "option_note": _TAIL_OPTION_NOTE}
def _glued_options(text: str) -> dict[str, Any] | None:
    run = next((item for item in _label_runs(list(_GLUED_LABEL.finditer(text)))
                if len(item) >= _GLUED_MIN_OPTIONS), [])
    if not run or not text[: run[0].start()].strip():
        return None
    options: list[dict[str, str]] = []
    tail = ""
    last = len(run) - 1
    for index, match in enumerate(run):
        end = run[index + 1].start() if index + 1 < len(run) else len(text)
        body = text[match.end():end].strip(" \t\r\n；;，,、。．").strip("$").strip()
        body = re.sub(r"^(?:\\quad|\\qquad)\s*|(?:\\quad|\\qquad)\s*$", "", body).strip()
        if index == last:
            section = _INLINE_SECTION.search(body)
            if section:
                tail = body[section.start():].strip()
                body = body[:section.start()].strip(" \t\r\n；;，,、。．").strip("$").strip()
        if not body or "$" in body:
            return None
        options.append({"label": _match_label(match), "text": "$" + body + "$"})
    return {"stem": text[: run[0].start()].strip(), "options": options,
            "split": True, "tail": tail, "option_note": _GLUED_OPTION_NOTE}
def _inline_split(text: str, math_state: list[bool]) -> dict[str, Any] | None:
    matches = []
    for match in _OPTION_INLINE.finditer(text):
        start = match.start(1)
        if start < len(math_state) and math_state[start]:
            continue
        matches.append(match)
    runs = _label_runs(matches)
    run = next((item for item in runs if len(item) >= _INLINE_MIN_OPTIONS), [])
    if not run:
        return None
    options = []
    for index, match in enumerate(run):
        end = run[index + 1].start() if index + 1 < len(run) else len(text)
        options.append({"label": _label(match.group(1)),
                        "text": text[match.end():end].strip(" \t\r\n；;，,")})
    tail = ""
    section = _INLINE_SECTION.search(options[-1]["text"])
    if section:
        tail = options[-1]["text"][section.start():].strip()
        options[-1]["text"] = options[-1]["text"][:section.start()].strip(" \t\r\n；;，,")
    lone_letters = any(_LONE_LETTER.match(option["text"].strip("、，,。."))
                       for option in options)
    if not all(option["text"] for option in options) or lone_letters:
        return None
    stem = text[: run[0].start(1)].strip()
    result = {"stem": stem, "options": options, "split": True, "tail": tail}
    notes: list[str] = []
    if any(_paren_separator(text[item.start(1):item.end()]) for item in run):
        notes.append(_PAREN_OPTION_NOTE)
    if len(options) < _FULL_CHOICE_OPTIONS:
        result["option_gap"] = True
        notes.append(_OPTION_GAP_NOTE)
    if notes:
        result["option_note"] = "；".join(notes)
    return result
def split_options(text: str) -> dict[str, Any]:
    if not isinstance(text, str) or not text.strip():
        return {"stem": "", "options": [], "split": False, "tail": ""}
    math_state = _line_math_state(text)
    lines = text.split("\n")
    offset = 0
    line_starts: list[int] = []
    for line in lines:
        line_starts.append(offset)
        offset += len(line) + 1
    first = -1
    for index, line in enumerate(lines):
        match = _OPTION_LINE.match(line)
        if not match:
            continue
        start = line_starts[index] + match.start(1) if match.group(1) else line_starts[index] + match.start(2)
        if start < len(math_state) and math_state[start]:
            continue
        if _label(match.group(1) or match.group(2)) == "A":
            first = index
            break
    if first >= 0:
        options: list[dict[str, str]] = []
        labels: list[str] = []
        paren = False
        swallowed = False
        tail_start = len(lines)
        for index in range(first, len(lines)):
            match = _OPTION_LINE.match(lines[index])
            if not match:
                if options and lines[index].strip() and not _SECTION_START.match(lines[index]):
                    options[-1]["text"] = (options[-1]["text"] + "\n" + lines[index].strip()).strip()
                elif options and _SECTION_START.match(lines[index]):
                    tail_start = index
                    break
                continue
            label = _label(match.group(1) or match.group(2))
            expected = chr(ord("A") + len(labels))
            if label != expected:
                tail_start = index
                break
            if _has_following_label(match.group(3), chr(ord(label) + 1)):
                swallowed = True
                tail_start = index  # 行内兜不住时，本行起留在 tail，绝不丢字
                break
            labels.append(label)
            paren = paren or _paren_separator(lines[index][match.start():match.start(3)])
            options.append({"label": label, "text": match.group(3).strip()})
        if swallowed:
            inline = _inline_split(text, math_state)
            if inline is not None:
                return inline
        if len(options) >= 2 and options[0]["text"]:
            stem = "\n".join(lines[:first]).strip()
            tail = "\n".join(lines[tail_start:]).strip()
            result = {"stem": stem, "options": options, "split": True, "tail": tail}
            if paren:
                result["option_note"] = _PAREN_OPTION_NOTE
            return result
    inline = _inline_split(text, math_state)
    if inline is not None:
        return inline
    glued = _glued_options(text)
    if glued is not None:
        return glued
    fallback = _tail_display_options(text)
    if fallback is not None:
        return fallback
    return {"stem": text.strip(), "options": [], "split": False, "tail": ""}
def extract_answer(text: str) -> dict[str, Any]:
    if not isinstance(text, str) or not text.strip():
        return {"answer": "", "body": "", "matched": False}
    for pattern in _ANSWER_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        raw = match.group(1)
        value = _ANSWER_TAIL.split(raw, maxsplit=1)[0]
        value = value.strip().strip("；;，,。")
        if not value:
            continue
        body = (text[: match.start()] + text[match.end():]).strip()
        body = re.sub(r"\n{3,}", "\n\n", body).strip()
        return {"answer": value, "body": body, "matched": True}
    return {"answer": "", "body": text.strip(), "matched": False}
def count_blanks(stem: str) -> int:
    if not isinstance(stem, str):
        return 0
    return blank_slots.count_blanks(stem)
def _issue(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}
def sanity_check(
    stem: str, options: list[dict[str, Any]] | None = None, answer: str = ""
) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    text = stem if isinstance(stem, str) else ""
    if not text.strip():
        issues.append(_issue("empty_stem", "题干为空"))
        return issues
    if _HTML_TAG.search(text):
        issues.append(_issue("stray_html", "题干含 HTML 标签：题目只接受 Markdown + LaTeX"))
    spans = _math_spans(text)
    if any(unclosed for _start, _end, unclosed in spans):
        issues.append(_issue("unbalanced_math", "数学定界符 $ / $$ 未配对"))
    for start, end, unclosed in spans:
        if unclosed:
            continue
        segment = text[start:end]
        brace_fault = _brace_fault(segment)
        if brace_fault is not None:
            position, kind = brace_fault
            line, column = _line_column(text, start + position)
            detail = "缺少右花括号" if kind == "unclosed_open" else "多出右花括号"
            issues.append(_issue(
                "unbalanced_braces",
                f"公式内花括号不配对（第 {line} 行第 {column} 列{detail}）：{segment[:40]}"))
        lr_fault = _left_right_fault(segment)
        if lr_fault is not None:
            position, left_count, right_count = lr_fault
            line, column = _line_column(text, start + position)
            issues.append(_issue(
                "unbalanced_left_right",
                f"公式内 \\left 与 \\right 数量不一致（第 {line} 行第 {column} 列附近；"
                f"\\left {left_count} 个 / \\right {right_count} 个）：{segment[:40]}"))
        for name in re.findall(r"\\begin\{([^}]+)\}", segment):
            if f"\\end{{{name}}}" not in segment:
                issues.append(_issue("unmatched_environment", f"环境 {name} 没有对应的 \\end"))
    for reference in _IMAGE_REF.findall(text):
        if is_remote_image(reference):
            issues.append(_issue("remote_asset", f"图片引用必须走 asset:// 或底座托管路径：{reference[:60]}"))
            break
    if options:
        labels = [str(option.get("label", "")) for option in options]
        if len(set(labels)) != len(labels) or not _consecutive(labels):
            issues.append(_issue("option_labels", "选项标号必须从 A 起连续且不重复"))
        if any(not str(option.get("text", "")).strip() for option in options):
            issues.append(_issue("empty_option", "存在空选项"))
    if answer and _HTML_TAG.search(answer):
        issues.append(_issue("stray_html_answer", "答案含 HTML 标签"))
    return issues
def _without_bare_number_dollars(text: str) -> str:
    return dollar_number.unwrap_bare_number_dollars(text)[0]
def clean_question(document: Any) -> tuple[Any, list[dict[str, str]]]:
    if not isinstance(document, dict):
        return document, [_issue("invalid_document", "题目必须是 JSON 对象")]
    cleaned = copy.deepcopy(document)
    strip_derived_fields(cleaned.get("images"))
    # 新写入/导入收口：罗马小问题头、题头分值、单选项配图改判（幂等）。
    question_rules.apply_document_rules(cleaned)
    for field in ("stem", "solution"):
        if isinstance(cleaned.get(field), str):
            cleaned[field] = _without_bare_number_dollars(normalize_latex(cleaned[field]))
    solutions = cleaned.get("solutions")
    if isinstance(solutions, list):
        for item in solutions:
            if isinstance(item, dict) and isinstance(item.get("content"), str):
                item["content"] = _without_bare_number_dollars(
                    normalize_latex(item["content"]))
    option_rows: list[dict[str, str]] = []
    options = cleaned.get("options")
    if isinstance(options, list):
        for option in options:
            if not isinstance(option, dict):
                continue
            if isinstance(option.get("content"), str):
                option["content"] = _without_bare_number_dollars(normalize_latex(option["content"]))
            option_rows.append({
                "label": str(option.get("key") or ""),
                "text": str(option.get("content") or ""), })
    answer = cleaned.get("answer")
    answer_text = ""
    if isinstance(answer, dict):
        for field in ("content", "final"):
            if isinstance(answer.get(field), str):
                answer[field] = _without_bare_number_dollars(normalize_latex(answer[field]))
        if answer.get("kind") == "choice":
            keys = answer.get("choice_keys")
            if isinstance(keys, list):
                answer_text = ",".join(str(item) for item in keys)
        else:
            answer_text = str(answer.get("content") or answer.get("final") or "")
    issues = sanity_check(cleaned.get("stem", ""), option_rows, answer_text)
    solution = cleaned.get("solution")
    if isinstance(solution, str) and solution.strip():
        for issue in sanity_check(solution):
            issues.append({
                "code": "solution_" + issue["code"],
                "message": issue["message"].replace("题干", "解析", 1), })
    if isinstance(solutions, list):
        for index, item in enumerate(solutions):
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            if isinstance(content, str) and content.strip():
                for issue in sanity_check(content):
                    issues.append({
                        "code": "solution_" + issue["code"],
                        "message": "solutions[%d]：" % index
                        + issue["message"].replace("题干", "解析", 1), })
    return cleaned, issues
def parse_question(text: str) -> dict[str, Any]:
    normalized = normalize_latex(text)
    split = split_options(normalized)
    head = extract_answer(split["stem"])
    tail = extract_answer(split["tail"]) if split.get("tail") else {"answer": ""}
    answer = head["answer"] or tail["answer"]
    stem = head["body"].strip()
    issues = sanity_check(stem, split["options"], answer)
    if split.get("option_gap"):
        issues.append(_issue("option_labels", _OPTION_GAP_MESSAGE))
    return {
        "stem": stem,
        "options": split["options"],
        "answer": answer,
        "blanks": count_blanks(stem),
        "issues": issues,
        "option_note": split.get("option_note", ""), }
