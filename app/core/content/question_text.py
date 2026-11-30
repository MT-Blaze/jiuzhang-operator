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
