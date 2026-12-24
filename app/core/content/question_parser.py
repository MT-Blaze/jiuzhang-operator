"""录题文本的纯逻辑清洗与解析（无 IO、无网络、无数据库）。

老师从旧题库、试卷 PDF、OCR 里粘进来的题干通常带四类脏数据：
LaTeX 定界符不统一（``\\(`` / ``\\[`` / 半角混排）、选项挤在题干里、
填空答案混在解析段里，以及肉眼看不出的公式括号失衡。这里把
「清洗 → 拆分 → 提取 → 体检」拆成互不依赖的纯函数，宿主与插件可复用同一口径。

口径来自 ``app/core/question_contract.py`` 与 PLUGIN_SPEC（Markdown + LaTeX，
行内 ``$...$``、独立 ``$$...$$``），实现独立完成，不引用旧题库源码。
"""

from __future__ import annotations

import copy
import re
import unicodedata
from typing import Any

from app.core.content import blank_slots, dollar_number, latex_style_dict
from app.core.content.question_images import is_remote_image, strip_derived_fields
# 归一/清洗半边已拆到 question_text.py；此处重导出，保持既有 import 路径与属性访问不变。
from app.core.content.question_text import (
    clean_dirty_latex,
    clean_exam_source,
    normalize_latex,
)

__all__ = [
    "normalize_latex",
    "clean_dirty_latex",
    "split_options",
    "extract_answer",
    "count_blanks",
    "sanity_check",
    "parse_question",
    "clean_question",
]

# 等价记号的写法字典住在 app/core/content/latex_style_dict.py——全仓唯一一份（军令 #32 · S1）。
# 这里不再重复规则表：编辑器【清洗当前题 LaTeX】与查重比对共用同一张表。

_OPTION_LINE = re.compile(
    r"^\s*(?:[（(]\s*([A-HＡ-Ｈ])\s*[)）]"
    r"|([A-HＡ-Ｈ])\s*(?:[（(](?=\s*[0-9A-Za-z\\])|[.．、:：)）]))\s*(.*)$"
)
# 行内选项：边界含空白与右括号（「（ ）A.」这种紧贴写法），`A=`/`A =` 不算标记。
# 括号当分隔符仅在后面跟着数字/字母/反斜杠时才算（`D( 6'` 认，数学里的 `A(1)` 不无条件当标签）。
_OPTION_INLINE = re.compile(
    r"(?:^|[\s；;：:（(）)】\]\}，,、])([A-HＡ-Ｈ])\s*"
    r"(?:[（(](?=\s*[0-9A-Za-z\\])|[.．、:：)）])\s*")
# 行内选项至少凑齐 A、B、C 三连号才拆：原卷丢了 D 项的残卷也要拆出来，
# 让老师在界面上看见「少了一项」，不能退回纯文本再被整题降级成解答题。
_INLINE_MIN_OPTIONS = 3
# 标签卷进公式（$A$. …）的兜底仍要 A–D 四连号：三个这种写法更像正文里的定义。
_GLUED_MIN_OPTIONS = 4
# 四选一的完整选项数：只拆到 3 项时记一条体检说明，仍照常拆、不降级。
_FULL_CHOICE_OPTIONS = 4
_OPTION_GAP_MESSAGE = "选项只识别到 3 项（A～C）；若原题是四选一，D 项可能在导入时丢失，请对照原卷补齐"
_OPTION_GAP_NOTE = "只拆出 3 个选项（A～C），原题若是四选一请补上第 4 项"
_LONE_LETTER = re.compile(r"^[A-HＡ-Ｈ]$")
# 标签后紧跟括号（`D(`/`D（`）：拆出来了就给调用方一条说明，不静默。
_PAREN_BIND = re.compile(r"[A-HＡ-Ｈ]\s*[（(]")
_PAREN_OPTION_NOTE = "选项标签含括号分隔（如 D(），已按 A～D 拆出选项"
# Q11 严格兜底：末尾单行 display 块（`$$…$$` 或 `\[…\]`）＋空括号收尾题干。
_DISPLAY_LINE = re.compile(r"^\s*(?:\$\$(.+?)\$\$|\\\[(.+?)\\\])\s*$")
_EMPTY_PAREN_TAIL = re.compile(r"[（(]\s*[）)]$")
_TAIL_OPTION_NOTE = ("检测到 4 个尾部 $$ 公式块且题干以空括号收尾，"
                     "已按 A～D 还原为选项；只恢复定界符，未改公式内容")
# MinerU 会把选项标签卷进公式：`$A$.`、`\mathrm{B.}`；普通拆分失手时按标号兜底。
# 分隔符必须紧贴标签（句点/冒号），裸 `$A$` 是题干变量，不能当选项（几何题常见）。
_GLUED_LABEL = re.compile(
    r"\$\s*(?:\\mathrm|\\text|\\mathbf)?\s*\{?\s*([A-H])\s*\}?\s*\$[.．:：]"
    r"|\$\s*(?:\\mathrm|\\text|\\mathbf)?\s*\{?\s*([A-H])\s*[.．:：]\s*\}?\s*\$"
    r"|\\mathrm\s*\{\s*([A-H])\s*[.．:：]\s*\}")
_GLUED_OPTION_NOTE = ("选项标签混在公式里（如 $A$.、\\mathrm{B.}），"
                      "已按 A～D 拆出并给每项补 $ 定界符；公式内容未改")

_ANSWER_PATTERNS = (
    re.compile(r"【\s*答\s*案\s*】\s*([^\n]*)"),
    re.compile(r"(?:故\s*)?答\s*案\s*[：:]\s*([^\n]*)"),
    re.compile(r"^[ \t]*答\s*[：:]\s*([^\n]*)", re.M),
)
_ANSWER_TAIL = re.compile(r"【\s*(?:解析|分析|详解|点睛|点评)\s*】|(?:解析|分析)\s*[：:]")
_SECTION_START = re.compile(r"^\s*(?:【|解析|分析|详解|点睛|点评|答案|答\s*[：:])")
_INLINE_SECTION = re.compile(
    r"(?:^|\s)(?:【[^】]*】|(?:解析|分析|详解|点睛|点评|答案|答)\s*[：:])"
    r"|^[ \t]*(?:#{1,6}[ \t]|[一二三四五六七八九十]+、)", re.M)
_HTML_TAG = re.compile(r"<[A-Za-z/][^>]*>")
_IMAGE_REF = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\{[^}]*\}|!\[[^\]]*\]\([^)]*\)")


def _line_math_state(text: str) -> list[bool]:
    """逐字符记录「是否处于数学环境」，用于不把公式里的 A. 当选项标记。"""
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
    """返回 (起, 止, 是否为未闭合段)；未闭合段会一直延到文末。

    切段口径由写法字典模块统一持有，清洗与比对两条链共用同一把尺子的边界。
    """
    return latex_style_dict.math_spans(text)


def _label(raw: str) -> str:
    return unicodedata.normalize("NFKC", raw).upper()


def _match_label(match: re.Match[str]) -> str:
    return _label(next(value for value in match.groups() if value))


def _label_runs(matches: list[re.Match[str]]) -> list[list[re.Match[str]]]:
    """按 A、B、C… 连续标号切段；新的 A 重新起段，断号即收段。"""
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
    """标签后紧跟括号当分隔符（`D(`/`D（`）；`(A)` 这种包标签的括号不算。"""
    return bool(_PAREN_BIND.search(segment))


def _has_following_label(rest: str, expected: str) -> bool:
    """本行标签之后是否还夹着「下一项」标签（如 ``C. 3 D. 4``）。

    只在标签前有分隔边界、且标号恰为下一项时判 True：选项段被空格拼回同一行时，
    行式拆分每行只认一个行首标签，会把 ``D. …`` 整段吞进 C 的文字。
    """
    if not rest or not ("A" <= expected <= "H"):
        return False
    return any(_match_label(match) == expected
               for match in _OPTION_INLINE.finditer(" " + rest))


def _tail_display_options(text: str) -> dict[str, Any] | None:
    """Q11 严格兜底：末尾恰好 4 个单行 display 块、题干以空括号收尾，才按 A～D 还原。

    只恢复定界符（``$$x$$`` → ``$x$``），不改公式内容；不满足一律不还原、不猜。
    """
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
    """标签被卷进公式（``$A$. … \\mathrm{B.} …``）时的兜底拆法：认 A～D 连续标号，
    公式片段各自补回 ``$…$`` 并收敛边缘 ``\\quad``/游离 ``$``；内容空或题干空不拆。
    最后一个选项后的【答案】/解析等段落按 ``_INLINE_SECTION`` 切进 ``tail``。"""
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
    """行内多标签拆分（A、B、C 连续 ≥3 个才认）；拆不出合法序列返回 None。"""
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
    # 题干里的「集合 A、B、C、D」这类字母枚举不是选项：内容只剩单个字母就不拆。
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
        # 三连号就认，但缺的那一项要留痕：拆出来的选项照常给，不静默降级。
        result["option_gap"] = True
        notes.append(_OPTION_GAP_NOTE)
    if notes:
        result["option_note"] = "；".join(notes)
    return result


def split_options(text: str) -> dict[str, Any]:
    """把「A. … B. …」这类选项从题干里剥出来；剥不出合法序列就原样返回。"""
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
                # 选项文字可能折行；但「解析/答案/【…】」是下一段，不能被吞进最后一个选项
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
            # 同一行还夹着下一项的标签（``C. … D. …``）：本行不能整段当 C 的文字，
            # 交给行内拆分按标签重切，别把 D 吞进 C。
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
    """抓「【答案】/答案：/答：」后面的填空答案，并把该标签从正文里摘掉。"""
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
    """数填空题的空：唯一识别器在 ``blank_slots``，与作答位清洗同源。"""
    if not isinstance(stem, str):
        return 0
    return blank_slots.count_blanks(stem)


def _issue(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def sanity_check(
    stem: str, options: list[dict[str, Any]] | None = None, answer: str = ""
) -> list[dict[str, str]]:
    """录题体检：只报告，不改写。每条带稳定 code，UI 可按 code 归类。"""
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
        opened = segment.count("{") - segment.count("\\{")
        closed = segment.count("}") - segment.count("\\}")
        if opened != closed:
            issues.append(_issue("unbalanced_braces", f"公式内花括号不配对：{segment[:40]}"))
        if segment.count("\\left") != segment.count("\\right"):
            issues.append(_issue("unbalanced_left_right", f"公式内 \\left 与 \\right 数量不一致：{segment[:40]}"))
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
    """保存前清洗：归一文本口径并体检，返回 ``(副本, 问题列表)``。

    只动文本（定界符与等价记号），不补字段、不猜答案、不改结构；入参不被修改，
    调用方校验失败时可以直接丢弃副本。解析里的问题 code 带 ``solution_`` 前缀，
    让 UI 能区分是题干坏了还是解析坏了。
    """
    if not isinstance(document, dict):
        return document, [_issue("invalid_document", "题目必须是 JSON 对象")]
    cleaned = copy.deepcopy(document)
    strip_derived_fields(cleaned.get("images"))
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
                "text": str(option.get("content") or ""),
            })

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
                "message": issue["message"].replace("题干", "解析", 1),
            })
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
                        + issue["message"].replace("题干", "解析", 1),
                    })
    return cleaned, issues


def parse_question(text: str) -> dict[str, Any]:
    """一条流水线：归一 → 拆选项 → 提答案 → 体检。行为等价于手工按顺序调用。"""
    normalized = normalize_latex(text)
    split = split_options(normalized)
    head = extract_answer(split["stem"])
    # 选项后面还挂着「【答案】/解析」：答案在尾段里，题干不能被它污染
    tail = extract_answer(split["tail"]) if split.get("tail") else {"answer": ""}
    answer = head["answer"] or tail["answer"]
    stem = head["body"].strip()
    issues = sanity_check(stem, split["options"], answer)
    if split.get("option_gap"):
        # 复用既有 option_labels：标号看起来不完整，让界面按同一套 code 归类。
        issues.append(_issue("option_labels", _OPTION_GAP_MESSAGE))
    return {
        "stem": stem,
        "options": split["options"],
        "answer": answer,
        "blanks": count_blanks(stem),
        "issues": issues,
        "option_note": split.get("option_note", ""),
    }
