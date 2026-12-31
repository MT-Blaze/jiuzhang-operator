"""LaTeX 自检共用规则（正体算子 / 非法比较宏）。

源自 JudgePeach/math-question-bank，AGPL-3.0-only，已修改。
参考文件：``mathbank/latex_normalize.py`` 中 ``KNOWN_FUNCTION_NAMES`` /
``FUNCTION_STYLE_RE`` / ``find_superscript_function_names`` /
``ILLEGAL_MATH_MACROS`` / ``find_illegal_math_macros``。
改动范围：只保留 output_fidelity 与入库预检直接需要的只读判据，不引入数据库、
教材大纲或写库逻辑；正则与白名单与参考项目逐字一致。
"""

from __future__ import annotations

import re

KNOWN_FUNCTION_NAMES = frozenset({
    "ln", "lg", "log", "exp",
    "sin", "cos", "tan", "arcsin", "arccos", "arctan",
})
FUNCTION_STYLE_RE = re.compile(
    r"\\(?P<macro>mathrm|mathit|mathbf|operatorname)[ \t]*\{[ \t]*"
    r"(?P<body>(?:[A-Za-z][ \t]*){2,6})[ \t]*\}"
)
_MATH_SEGMENT_RE = re.compile(
    r"\$\$.*?\$\$|\$[^$]*\$|\\\(.*?\\\)|\\\[.*?\\\]", re.S,
)
_SCRIPT_TAIL_RE = re.compile(r"[ \t\r\n]*[\^_]")
_SUPER_TAIL_RE = re.compile(r"[ \t\r\n]*\^")


def function_style_word(match: "re.Match[str]") -> str:
    return re.sub(r"[ \t]+", "", match.group("body")).lower()


def find_superscript_function_names(text: str) -> list:
    """返回数学片段里紧跟角标 ``^`` 的算子写法（如 ``\\mathrm{cos}^2 x``）。"""
    if not text or "\\" not in text:
        return []
    found: list = []
    for segment_match in _MATH_SEGMENT_RE.finditer(text):
        segment = segment_match.group(0)
        for match in FUNCTION_STYLE_RE.finditer(segment):
            word = function_style_word(match)
            if word in KNOWN_FUNCTION_NAMES and _SUPER_TAIL_RE.match(segment, match.end()):
                found.append(word)
    return found


ILLEGAL_MATH_MACROS = {
    "lesseqqgtr": "leqslant",
    "gtrseqqless": "geqslant",
}
_ILLEGAL_MACRO_RE = re.compile(
    r"\\(?:" + "|".join(ILLEGAL_MATH_MACROS) + r")(?![A-Za-z])"
)


def find_illegal_math_macros(text: str) -> list:
    """返回题面里出现过的非法比较宏名（不含反斜杠）。"""
    if not text or "\\" not in text:
        return []
    return sorted({match.group(0)[1:] for match in _ILLEGAL_MACRO_RE.finditer(text)})


__all__ = [
    "FUNCTION_STYLE_RE", "ILLEGAL_MATH_MACROS", "KNOWN_FUNCTION_NAMES",
    "find_illegal_math_macros", "find_superscript_function_names",
    "function_style_word",
]
