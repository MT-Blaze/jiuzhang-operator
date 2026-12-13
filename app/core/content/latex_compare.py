"""比对归一入口：先把只圈数字的 ``$`` 拆成裸数字，再交冻结模块同一套比对规则。

台账第 56 条把 ``latex_style_dict`` 记为冻结台账老文件（基线 506 行，行数随功能
调整、只记录不判红），而第 57 条要求比对态与写路同函数同口径拆 ``$``（写路在
``question_parser`` 已拆）。拆包逻辑只能住在该模块之外，所以比对入口住在这里。
"""

from __future__ import annotations

import re
from typing import Any

from app.core.content import dollar_number, latex_style_dict, notation_norm

__all__ = ["normalize_for_compare"]

# 比对态把 \cfrac 整串换成 \dfrac：两者都是 display style 大号分式、字号一致
# （第 58 条）。写库态不换——正文里老师要的正是 \cfrac；这里只为让同一道题的
# 新旧写法（\cfrac 链 / \dfrac 链）撞同一个指纹。
_CFRAC = re.compile(r"\\cfrac(?![A-Za-z])")


def _as_display_fraction(text: str) -> str:
    r"""数学段内的 \cfrac → \dfrac（命令级替换，后面不许紧跟字母）。"""
    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in latex_style_dict.math_spans(text):
        pieces.append(text[cursor:start])
        pieces.append(_CFRAC.sub(r"\\dfrac", text[start:end]))
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def normalize_for_compare(text: Any, aliases: dict | None = None,
                          symbols: dict | None = None) -> dict[str, Any]:
    r"""拆裸数字 ``$``、把 \cfrac 视同 \dfrac 后走冻结模块比对归一。"""
    if not isinstance(text, str):
        return latex_style_dict.normalize_for_compare(text, aliases, symbols)
    unwrapped_text, unwrapped = dollar_number.unwrap_bare_number_dollars(text)
    structured, family_rules = notation_norm.normalize_with_rules(unwrapped_text)
    comparable = _as_display_fraction(structured)
    out = latex_style_dict.normalize_for_compare(comparable, aliases, symbols)
    for name in family_rules:
        if name not in out["rules"]:
            out["rules"].append(name)
    if family_rules:
        out["changed"] = True
    if comparable != structured:
        if "cfrac" not in out["rules"]:
            out["rules"].append("cfrac")
        out["changed"] = True
    if unwrapped:
        if "dollar_number" not in out["rules"]:
            out["rules"].append("dollar_number")
        out["changed"] = True
    return out
