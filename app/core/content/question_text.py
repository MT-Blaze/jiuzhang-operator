"""录题文本的归一与清洗半边（纯逻辑，无 IO、无网络、无数据库）。

从 ``question_parser`` 拆出：定界符归一、脏 LaTeX 收敛与 exam-zh 源码清洗。
拆包只为压行数，口径一字不改——对外仍经 ``question_parser`` 重导出，
调用方与写作字典（``app/core/content/latex_style_dict.py``，全仓唯一一份）都不受影响。
"""

from __future__ import annotations

import re
from typing import Any

from app.core.content import dollar_number, latex_norm, latex_style_dict

# 等价记号的写法字典住在 app/core/content/latex_style_dict.py——全仓唯一一份（军令 #32 · S1）。
# 这里不再重复规则表：编辑器【清洗当前题 LaTeX】与查重比对共用同一张表。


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
    # 定界符换成 $ 之后才交给写法字典：上标补括号、\dfrac 显式参数、减号统一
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

    写法字典（等价记号、上标补括号、``\\dfrac`` 显式参数、减号统一）不在本文件，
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
    ``\\dfrac`` 显式参数 / 减号统一全部取自 ``app/core/content/latex_style_dict.clean_for_write``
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


# ---------------------------------------------------------------- 识别回填清洗（军令 #52）
#
# 识别/文字直取的最终出口共用这一份规则：作答位一律落成 exam-zh 命令、折行按句读合并、
# \Delta ABC 与 \cosC 这类漏网记号就地收敛。插件经 jzo_plugin_sdk.content.question_text
# 门面取到同一实现，不许在插件侧再抄一份正则表。

PAREN = "\\paren"
FILLIN = "\\fillin"
# 空格位：`\left(\right)`、全角/半角空括号（含空白）。
_EMPTY_SLOT = re.compile(r"\\left\s*\(\s*\\right\s*\)|[（(][ \t\u3000]*[）)]")
_PAREN_TOKEN = re.compile(r"\\paren\*?(?:\[[^\]]*\])?")
_EMPTY_UNDERLINE = re.compile(
    r"\\underline\s*\{\s*(?:\\q?quad|\\;|\\,|\\:|\\ )*\s*\}")
_UNDERSCORE_RUN = re.compile(r"_{2,}|(?<![A-Za-z0-9\\])_(?![A-Za-z0-9])")
_FULLWIDTH_UNDERSCORE_RUN = re.compile(r"[＿]{2,}")
_MULTI_MARK = "（多选）"

# 折行合并：句末标点收尾就不并；新编号/新环境/新选项/（多选）/【】开头也不并。
_TERMINAL = re.compile(r"[。；：！？…;:!?]\s*$")
_BLOCK_HEAD = re.compile(
    r"^\s*(?:\\begin\{|\\end\{|\\item(?![A-Za-z])|[（(]\s*\d{1,3}\s*[）)]"
    r"|\d{1,3}\s*[.．、]|[①②③④⑤⑥⑦⑧⑨⑩]|[（(]\s*多选\s*[）)]|【)")
_NUMERIC_FRAGMENT = re.compile(r"^\d{1,4}(?:\.\d{1,4})?$")

# 记号：函数名后紧跟大写变量补空格；\cosh/\sinh/\tanh 是整词命令，不在此列。
_FUNC_GLUE = re.compile(
    r"\\(arcsin|arccos|arctan|cot|sec|csc|sin|cos|tan|log|ln|lg)(?=[A-Z])")
_DELTA_WORD = re.compile(r"\\Delta\s*(?=[A-Z]{2})")
# 斜杠双写是「平行」的键盘口语（MinerU 常见），数学段内落成 \parallel；URL 的 :// 不碰。
_PARALLEL = re.compile(r"(^|[^:/])//")

_KINDS = {
    "choice": "single_choice", "单选": "single_choice", "single": "single_choice",
    "multiple": "multiple_choice", "多选": "multiple_choice",
    "fill": "fill_blank", "blank": "fill_blank", "填空": "fill_blank",
    "proof": "proof", "证明": "proof", "解答": "solution",
}


def _kind_of(kind: Any) -> str:
    text = str(kind or "").strip().lower()
    return _KINDS.get(text, text)


def _choice_slot(text: str, multi: bool) -> str:
    r"""选择题：空括号删净 → 末尾补一个 ``\paren``；已有 ``\paren`` 留一个、多余删。"""
    text = _EMPTY_SLOT.sub("", text).rstrip()
    kept = [False]

    def keep_first(match: re.Match[str]) -> str:
        if kept[0]:
            return ""
        kept[0] = True
        return match.group(0)

    text = _PAREN_TOKEN.sub(keep_first, text)
    if multi and _MULTI_MARK not in text and "(多选)" not in text:
        text += _MULTI_MARK
    if not kept[0]:
        text += PAREN
    return text


def _blank_slot(text: str) -> str:
    r"""填空题：空括号/空 underline/连续下划线 → ``\fillin``，有几个空就补几个。"""
    replace = lambda _match: FILLIN  # noqa: E731 - re.sub 的替换串会吃掉 \f
    text = _EMPTY_SLOT.sub(replace, text)
    text = _EMPTY_UNDERLINE.sub(replace, text)
    text = _UNDERSCORE_RUN.sub(replace, text)
    return _FULLWIDTH_UNDERSCORE_RUN.sub(replace, text)


def clean_answer_slot(text: Any, kind: Any) -> dict[str, Any]:
    r"""按题型统一作答位：选择题 ``\paren``、填空题 ``\fillin``、解答/证明不追加。

    返回 ``{text, changed, rules}``；重复调用结果不变（幂等）。
    """
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": []}
    kind = _kind_of(kind)
    if kind in ("single_choice", "multiple_choice"):
        out = _choice_slot(text, kind == "multiple_choice")
    elif kind == "fill_blank":
        out = _blank_slot(text)
    else:
        out = text
    return {"text": out, "changed": out != text,
            "rules": ["answer_slot"] if out != text else []}


def _is_fragment(line: str) -> bool:
    core = line.strip()
    return bool(_NUMERIC_FRAGMENT.match(core)) and sum(ch.isdigit() for ch in core) <= 4


def _join_lines(prev: str, cur: str) -> str:
    if prev and cur and prev[-1].isascii() and prev[-1].isalnum() \
            and cur[0].isascii() and cur[0].isalnum():
        return prev + " " + cur
    return prev + cur


def merge_wrapped_lines(text: Any, label: str = "") -> dict[str, Any]:
    """折行合并：上一行未以句末标点收尾、下一行也不是新编号/新结构时并回去。

    空行分段原样保留；纯短数字行视为被拆开的分数碎片，不并入上一行，进警告清单。
    返回 ``{text, changed, warnings}``。
    """
    if not isinstance(text, str):
        return {"text": "", "changed": False, "warnings": []}
    out: list[str] = []
    warnings: list[str] = []
    prev_blank = True
    barrier = False
    for order, raw in enumerate(text.split("\n"), start=1):
        line = raw.rstrip()
        if not line.strip():
            if out and out[-1] != "":
                out.append("")
            prev_blank = True
            barrier = False
            continue
        cur = line.strip()
        fragment = _is_fragment(cur)
        if prev_blank or not out or out[-1] == "":
            out.append(cur)
        elif barrier or _BLOCK_HEAD.match(line) or _TERMINAL.search(out[-1]):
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
        prev_blank = False
        barrier = fragment
    merged = "\n".join(out)
    merged = re.sub(r"\n{3,}", "\n\n", merged).strip()
    return {"text": merged, "changed": merged != text, "warnings": warnings}


def normalize_math_symbols(text: Any) -> dict[str, Any]:
    r"""只在数学段内收敛漏网记号：``\Delta ABC`` → ``\triangle ABC``，
    ``\cosC`` → ``\cos C``，``a//b`` → ``a\parallel b``；``\cosh`` 等整词命令保持原样。"""
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": []}
    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in latex_style_dict.math_spans(text):
        pieces.append(text[cursor:start])
        segment = text[start:end]
        segment = _FUNC_GLUE.sub(lambda match: "\\" + match.group(1) + " ", segment)
        segment = _DELTA_WORD.sub("\\\\triangle ", segment)
        segment = re.sub(r"\\triangle[ \t]{2,}", "\\\\triangle ", segment)
        segment = _PARALLEL.sub(lambda match: match.group(1) + "\\parallel ", segment)
        pieces.append(segment)
        cursor = end
    pieces.append(text[cursor:])
    out = "".join(pieces)
    return {"text": out, "changed": out != text,
            "rules": ["symbols"] if out != text else []}


def clean_recognized_text(text: Any, kind: Any = "", label: str = "") -> dict[str, Any]:
    """识别回填的统一出口：记号 → 折行 → 作答位，一次交代改了哪几类。

    返回 ``{text, changed, rules, warnings}``；``kind`` 留空时只做记号与折行。
    """
    if not isinstance(text, str):
        return {"text": "", "changed": False, "rules": [], "warnings": []}
    original = text
    rules: list[str] = []
    warnings: list[str] = []
    symbols = normalize_math_symbols(text)
    text = symbols["text"]
    rules.extend(symbols["rules"])
    merged = merge_wrapped_lines(text, label)
    text = merged["text"]
    warnings.extend(merged["warnings"])
    if merged["changed"]:
        rules.append("line_wrap")
    slot = clean_answer_slot(text, kind)
    text = slot["text"]
    rules.extend(slot["rules"])
    return {"text": text, "changed": text != original,
            "rules": list(dict.fromkeys(rules)), "warnings": warnings}
