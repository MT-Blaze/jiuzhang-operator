"""导出前 LaTeX 预检/自愈层统一出口。

源自 JudgePeach/math-question-bank，AGPL-3.0-only，已修改。
参考文件：``mathbank/latex_preflight.py``（拆分到 core/rules 两个 <500 行文件）。
"""

from __future__ import annotations

from .latex_preflight_core import MAX_NOTE_SAMPLES
from .latex_preflight_rules import (
    math_region_flags,
    repair_complement_glyphs,
    repair_latex_before_compile,
    wrap_bare_math_variables,
)

__all__ = [
    "MAX_NOTE_SAMPLES",
    "math_region_flags",
    "repair_complement_glyphs",
    "repair_latex_before_compile",
    "wrap_bare_math_variables",
]
