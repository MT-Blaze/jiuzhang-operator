"""入库前 LaTeX 归一化唯一入口。

源自 JudgePeach/math-question-bank，AGPL-3.0-only，已修改。
参考文件：``mathbank/latex_normalize.py::normalize_for_storage``（仅收敛入口与顺序，
底层规则沿用九章既有 ``notation_norm`` / ``latex_style_dict`` / ``script_norm`` /
``cfrac_norm`` 与共享 ``math_markdown``）。固定顺序：
1. 字面换行/多转义控制词/页标还原清除；
2. 结构层 ``notation_norm``（分段函数、数集、补集、定界符拆合）；
3. 宏展开 ``normalize_fillin_macro`` 并统一补 ``\\fillin.`` 半角句点（先宏后字符层）；
4. 分式/指数/上划线口径（``cfrac_norm`` → 别名与 ``script_norm``，只收敛一次）；
5. 解析侧压空行（``is_answer=True``）。

该链幂等：对已入库源码再过一遍必须字节不变；写库边界与识别后处理都只走这一条。
"""

from __future__ import annotations

import re

from app.core.content import (
    cfrac_norm, latex_norm, latex_style_dict, math_markdown, notation_norm,
    question_markup, question_rules,
)

__all__ = ["normalize_for_storage", "normalize_stem_for_storage"]


def _clean_raw(value: str) -> str:
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u200b", "").replace("\ufeff", "")
    return text


def normalize_for_storage(value: str, question_type: str = "",
                          is_answer: bool = False) -> str:
    """题干/选项/答案解析/二次保存共用的唯一规范化链（幂等）。"""
    if not isinstance(value, str) or not value:
        return value if isinstance(value, str) else ""
    text = _clean_raw(value)
    text = math_markdown.restore_literal_newlines(text)
    text = math_markdown.restore_doubled_control_words(text)
    text = math_markdown.strip_page_markers(text)
    # 先结构归一，再宏展开，再字符层（分式/指数/上划线）。
    text = notation_norm.normalize(text)
    text = question_markup.normalize_text_commands(text)
    text = question_markup.normalize_circled_numbers(text)
    text = math_markdown.normalize_fillin_macro(text, punctuation=False)
    text = math_markdown.ensure_fillin_period(text)
    text = cfrac_norm.promote(text)
    # 字符层：alias/符号/上下标花括号/指数分式/overline 一次收齐（clean_for_write 内部
    # 先别名再 script_norm，顺序固定）。这里走只读映射，不调用 latex_norm.clean——
    # 回填链不许把整卷当字典库写来源（record_unknown 会写库）。
    try:
        aliases, glyphs = latex_norm._current_maps()
    except Exception:  # noqa: BLE001 - 字典库读坏了退回静态表，不拖垮入库
        aliases = dict(latex_style_dict.SYMBOL_ALIASES)
        glyphs = dict(latex_style_dict.SYMBOL_GLYPHS)
    text = latex_style_dict.clean_for_write(text, aliases, glyphs)["text"]
    text = question_rules.normalize_roman_labels(text)
    if is_answer:
        text = math_markdown.compact_solution_markdown(text)
    else:
        text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


_LEADING_NO_RE = re.compile(r"^\s*(\d{1,3})\s*[.．、]\s*")


def normalize_stem_for_storage(value: str,
                               question_type: str = "") -> tuple[str, str]:
    """题干流程：完整链后剥题头分值括号与开头题号，返回 ``(题号, 入库题干)``。"""
    text = normalize_for_storage(value, question_type, is_answer=False)
    text, marker = question_rules.strip_leading_score_marker(text)
    if marker:
        text = question_rules.normalize_roman_labels(text)
    match = _LEADING_NO_RE.match(text)
    if not match:
        return "", text
    rest = text[match.end():].strip()
    rest, marker = question_rules.strip_leading_score_marker(rest)
    if marker:
        rest = question_rules.normalize_roman_labels(rest)
    return match.group(1), rest
