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

from app.core.content import dollar_number, latex_norm, latex_style_dict
from app.core.content.question_images import is_remote_image, strip_derived_fields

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
    r"^\s*(?:[（(]\s*([A-HＡ-Ｈ])\s*[)）]|([A-HＡ-Ｈ])\s*[.．、:：)）])\s*(.*)$"
)
# 行内选项：边界含空白与右括号（「（ ）A.」这种紧贴写法），`A=`/`A =` 不算标记。
_OPTION_INLINE = re.compile(
    r"(?:^|[\s；;：:（(）)】\]\}，,、])([A-HＡ-Ｈ])\s*[.．、:：)）]\s*")
# 行内选项至少凑齐 A–D 四连号才拆；只写两三个的当正文，不硬拆。
_INLINE_MIN_OPTIONS = 4
_LONE_LETTER = re.compile(r"^[A-HＡ-Ｈ]$")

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
_BLANK = re.compile(r"_{2,}|＿{2,}|\\underline\{\s*\}")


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


def normalize_latex(text: str) -> str:
    """定界符与等价记号归一；不动正文里的中文与人名，也不改写公式内容本身。

    记号归一的规则表在 ``app/core/content/latex_style_dict.SYMBOL_ALIASES``，本函数的
    输出口径保持不变——查重指纹（``app/core/bank/engine/dedupe.py``）直接复用它。
    """
    if not isinstance(text, str):
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u200b", "").replace("\ufeff", "")

    # 反斜杠定界符：\( \) → $ ；\[ \] → $$。`\\[1ex]` 这类换行间距不能被误伤。
    text = re.sub(r"(?<!\\)\\\(", "$", text)
    text = re.sub(r"(?<!\\)\\\)", "$", text)
    text = re.sub(r"(?<!\\)\\\[", "$$", text)
    text = re.sub(r"(?<!\\)\\\]", "$$", text)

    text = latex_style_dict.rewrite_alias_spans(text)

    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


_DELIMITER_HEADS = frozenset("([")
_CHOICES_BLOCK = re.compile(r"\\begin\{choices\}([\s\S]*?)\\end\{choices\}")
_LIST_ENV = re.compile(r"[ \t]*\\(?:begin|end)\{(?:enumerate|itemize)\}[ \t]*\n?")
_CHOICES_ITEM = re.compile(r"\\item(?![A-Za-z])\s*")
_LIST_ITEM = re.compile(r"\\item(?![A-Za-z])\s*")
_FILLIN = re.compile(r"\\fillin(?![A-Za-z])")
_DISPLAYSTYLE = re.compile(r"\\displaystyle\s*")
_TEXT_MACROS = re.compile(r"\\(textbf|textit|emph)\{([^{}]*)\}")
_MACRO_MARK = {"textbf": "**", "textit": "*", "emph": "*"}
_WHITESPACE_DIRT = re.compile(r"[ \t]+\n|\n{3,}|\r|\u200b|\ufeff")
MAX_CLEAN_OPTIONS = 8


def _math_delimiters(text: str) -> bool:
    """有没有真正的 ``\\(`` / ``\\[`` 定界符；``\\\\[1ex]`` 里的反斜杠不算。"""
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
    if _FILLIN.search(text):
        text = _FILLIN.sub("＿＿＿＿", text)
        rules.append("fillin")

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
    # 定界符换成 $ 之后才交给写法字典：上标补括号、\frac 显式参数、减号统一
    # 都只在数学段内按命令切词改写（app/core/content/latex_style_dict，全仓唯一一份字典）。
    written = latex_norm.clean(normalized)
    if written["changed"]:
        rules.extend(written["rules"])
        return written["text"]
    return normalized


def clean_dirty_latex(text: Any) -> dict[str, Any]:
    """把一段脏文本收敛成契约口径的 Markdown + LaTeX，并交代改了哪几类。

    清洗范围是 paper-gen 渲染链已经认得的写法：``\\(...\\)`` / ``\\[...\\]``
    定界符、等价记号、``\\displaystyle``、``\\fillin``、``\\textbf``/``\\textit``/
    ``\\emph`` 文本宏、列表环境，以及 ``\\begin{choices}`` 里的选项块。表格环境
    属于排版层，留给渲染端处理，清洗不猜列结构。

    写法字典（等价记号、上标补括号、``\\frac`` 显式参数、减号统一）不在本文件，
    统一取自 ``app/core/content/latex_style_dict.clean_for_write``——编辑器的
    【清洗当前题 LaTeX】与查重比对因此共用同一张表（军令 #32 · S1，判据 1.6）。
    返回体保持 ``{text, changed, rules, options}`` 四键不变；没认出的命令名清单
    由写法字典自己的返回值携带，本函数不往外扩键。
    """
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": [], "options": []}

    rules: list[str] = []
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

    cleaned = _clean_fragment(body, rules)
    options = [
        {"key": chr(ord("A") + index), "content": _clean_fragment(item, rules)}
        for index, item in enumerate(raw_options[:MAX_CLEAN_OPTIONS])
    ]
    return {
        "text": cleaned,
        "changed": cleaned != text,
        "rules": list(dict.fromkeys(rules)),
        "options": options,
    }


def clean_exam_source(text: Any) -> dict[str, Any]:
    """exam-zh 源码专用清洗（军令 #32 · 1.6）：只归一写法，**绝不碰环境骨架**。

    录题画布中栏存的是 exam-zh 源码（``question`` / ``choices`` / ``problem`` /
    ``solution`` 环境、``\\fillin``、``\\item``），那是《格式宪法》的载体，不是契约正文。
    所以这一路**不复用** ``clean_dirty_latex``——那一条会把 ``\\begin{choices}`` 拆成
    选项数组、把 ``\\fillin`` 换成下划线、把 ``\\textbf{}`` 折成 Markdown，
    拿它洗源码等于把骨架拆了。

    规则表仍然只有一处：定界符归一在 ``normalize_latex``，等价记号 / 上标补括号 /
    ``\\frac`` 显式参数 / 减号统一全部取自 ``app/core/content/latex_style_dict.clean_for_write``
    ——与查重比对（``bank_dedupe``）、与【清洗当前题 LaTeX】用的是同一张字典（判据 1.6）。
    插件侧因此可以把自己那份正则规则表整份删掉。

    返回 ``{text, changed, rules, unknown}``：``changed`` 是「洗前洗后逐字不等」，
    ``rules`` 只作话术用途，``unknown`` 是写法字典没认出的命令名（原样保留）。
    """
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": [], "unknown": []}
    rules: list[str] = []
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
    return {
        "text": cleaned,
        "changed": cleaned != text,
        "rules": rules,
        "unknown": written["unknown"],
    }


def _label(raw: str) -> str:
    return unicodedata.normalize("NFKC", raw).upper()


def _consecutive(labels: list[str]) -> bool:
    return bool(labels) and labels == [chr(ord("A") + index) for index in range(len(labels))]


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
            labels.append(label)
            options.append({"label": label, "text": match.group(3).strip()})
        if len(options) >= 2 and options[0]["text"]:
            stem = "\n".join(lines[:first]).strip()
            tail = "\n".join(lines[tail_start:]).strip()
            return {"stem": stem, "options": options, "split": True, "tail": tail}

    matches = []
    for match in _OPTION_INLINE.finditer(text):
        start = match.start(1)
        if start < len(math_state) and math_state[start]:
            continue
        matches.append(match)
    runs: list[list[re.Match[str]]] = []
    current: list[re.Match[str]] = []
    for match in matches:
        label = _label(match.group(1))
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
    run = next((item for item in runs if len(item) >= _INLINE_MIN_OPTIONS), [])
    if run:
        options = []
        for index, match in enumerate(run):
            end = run[index + 1].start() if index + 1 < len(run) else len(text)
            options.append({"label": _label(match.group(1)),
                            "text": text[match.end():end].strip(" \t；;，,")})
        tail = ""
        section = _INLINE_SECTION.search(options[-1]["text"])
        if section:
            tail = options[-1]["text"][section.start():].strip()
            options[-1]["text"] = options[-1]["text"][:section.start()].strip(" \t\r\n；;，,")
        # 题干里的「集合 A、B、C、D」这类字母枚举不是选项：内容只剩单个字母就不拆。
        lone_letters = any(_LONE_LETTER.match(option["text"].strip("、，,。."))
                           for option in options)
        if all(option["text"] for option in options) and not lone_letters:
            stem = text[: run[0].start(1)].strip()
            return {"stem": stem, "options": options, "split": True, "tail": tail}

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
    """数填空题的空：连续下划线或 `\\underline{}` 都算一个空。"""
    if not isinstance(stem, str):
        return 0
    return len(_BLANK.findall(stem))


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
    return {
        "stem": stem,
        "options": split["options"],
        "answer": answer,
        "blanks": count_blanks(stem),
        "issues": issues,
    }
