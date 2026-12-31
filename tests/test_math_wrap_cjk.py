"""公式里的中文运行段自动包进 \\text{...}：集合/文字说明不再被当数学分组吞掉。"""
from __future__ import annotations

try:
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import unittest

from app.core.ingest.intake import math_wrap


class MathCjkTextWrapTest(unittest.TestCase):
    def test_cjk_runs_inside_math_are_wrapped(self) -> None:
        source = ("记集合$S=\\left\\{\\left\\{a_{n}\\right\\}\\mid无穷数列\\left\\{a_{n}\\right\\}"
                  "中存在有限项不为零,n\\in N^{*}\\right\\}$")
        wrapped = math_wrap.wrap_text(source)
        self.assertIn("\\mid\\text{无穷数列}\\left\\{a_{n}\\right\\}\\text{中存在有限项不为零},", wrapped)
        self.assertNotIn("无穷数列\\left", wrapped)
        self.assertEqual(math_wrap.wrap_text(wrapped), wrapped, "重复处理必须幂等")

    def test_existing_text_groups_are_kept(self) -> None:
        source = "$S=\\left\\{x\\mid x\\text{为奇数}\\right\\}$"
        self.assertEqual(math_wrap.wrap_text(source), source)
        source2 = "$x\\in \\text{中文} 且 y$"
        wrapped = math_wrap.wrap_text(source2)
        self.assertEqual(wrapped, "$x\\in \\text{中文} \\text{且} y$")
        self.assertEqual(math_wrap.wrap_text(wrapped), wrapped)

    def test_commanded_letters_do_not_swallow_following_cjk(self) -> None:
        source = "$A\\mid中\\in B$"
        self.assertEqual(math_wrap.wrap_text(source), "$A\\mid\\text{中}\\in B$")

    def test_adjacent_inline_formulas_never_leave_double_dollar(self) -> None:
        self.assertEqual(math_wrap.wrap_text("$a$$b$"), "$a$ $b$")
        self.assertEqual(math_wrap.wrap_text("$a$$b$$c$"), "$a$ $b$ $c$")
        self.assertEqual(math_wrap.wrap_math_text("$x$$y$"), "$x$ $y$")
        self.assertNotIn("$$", math_wrap.wrap_text("$a$$b$$c$"))

    def test_stray_dollar_before_tabular_is_dropped(self) -> None:
        source = ("参考值：\n\n$\\begin{tabular}{|c|c|}\n\\hline\n"
                  "$P(\\chi^{2})$ & 0.1 \\\\ \\hline\n\\end{tabular}")
        fixed = math_wrap.wrap_text(source)
        self.assertNotIn("$\\begin{tabular}", fixed)
        self.assertTrue(fixed.startswith("参考值：\n\n\\begin{tabular}"))
        from app.core.ingest.intake import math_format
        self.assertEqual(math_format.math_format_reasons(fixed), [])
        # 真正闭合上一段公式的 $ 紧贴表格时不能误删
        closed = "$x=1$\n\n\\begin{tabular}{|c|c|}\n\\hline\n1 & 2 \\\\ \\hline\n\\end{tabular}"
        self.assertEqual(math_wrap.wrap_text(closed), closed)

    def test_glued_command_before_uppercase_is_split(self) -> None:
        self.assertEqual(math_wrap.wrap_math_text("$a\\inN^{*}$"), "$a\\in N^{*}$")

    def test_limit_operatorname_is_normalized_to_lim(self) -> None:
        source = "$\\operatorname* { l i m } _ { n \\to + \\infty } a _ { n }$"
        fixed = math_wrap.wrap_math_text(source)
        self.assertIn("\\lim", fixed)
        self.assertNotIn("operatorname", fixed)
        self.assertEqual(math_wrap.wrap_math_text("$\\operatorname*{lim}_{x\\to0} f(x)$"),
                         "$\\lim_{x\\to0} f(x)$")
        self.assertEqual(math_wrap.wrap_math_text("$\\operatorname{lim}_{x\\to0} f(x)$"),
                         "$\\lim_{x\\to0} f(x)$")


if __name__ == "__main__":
    unittest.main()
