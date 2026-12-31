"""指数幂分式统一 \\frac 与上划线统一 \\overline 的回归测试。"""
from __future__ import annotations

import unittest

from app.core.content import latex_norm, latex_style_dict, question_text, script_norm


class ExponentFractionTests(unittest.TestCase):
    def test_exponent_slash_and_commands_to_frac(self):
        cases = {
            r"$x^{\,n/10+1}$": r"$x^{\frac{n}{10}+1}$",
            r"$x^{1/2}$": r"$x^{\frac{1}{2}}$",
            r"$x^{\dfrac{1}{2}}$": r"$x^{\frac{1}{2}}$",
            r"$x^{\tfrac{1}{2}}$": r"$x^{\frac{1}{2}}$",
            r"$x^{\,\dfrac{n}{10}+1}$": r"$x^{\frac{n}{10}+1}$",
            r"$x^{-n/10}$": r"$x^{-\frac{n}{10}}$",
            r"$\left(a+b\right)^{n/10+1}$": r"$\left(a+b\right)^{\frac{n}{10}+1}$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(script_norm.normalize(source)[0], expected)
                self.assertEqual(question_text.normalize_latex(source), expected)
                self.assertEqual(latex_style_dict.clean_for_write(source)["text"], expected)
                self.assertEqual(latex_norm.clean(source)["text"], expected)

    def test_non_exponent_fractions_untouched(self):
        for source in (
            r"$n/10$",
            r"$\log_{\frac{1}{2}}x$",
            r"$\frac{1}{2}$",
            r"日期 2024/12 与网址 https://example.com/a/1",
            r"$\text{指数内 x^{1/2} 不处理}$",
        ):
            with self.subTest(source=source):
                out = script_norm.normalize_exponents(source)
                self.assertEqual(out, source)

    def test_nested_exponents_and_idempotent(self):
        source = r"$x^{2^{1/2}}$"
        expected = r"$x^{2^{\frac{1}{2}}}$"
        self.assertEqual(script_norm.normalize_exponents(source), expected)
        self.assertEqual(script_norm.normalize_exponents(expected), expected)
        source2 = r"${(x^{n/10+1})}^{1/2}$"
        expected2 = r"${(x^{\frac{n}{10}+1})}^{\frac{1}{2}}$"
        self.assertEqual(script_norm.normalize_exponents(source2), expected2)
        self.assertEqual(script_norm.normalize_exponents(expected2), expected2)

    def test_normalize_latex_outer_fraction_still_supported(self):
        # 指数外按现有字典走 \dfrac，指数内固定 \frac
        out = question_text.normalize_latex(r"$(\frac{1}{2})^{n/10+1}$")
        self.assertEqual(out, r"$(\dfrac{1}{2})^{\frac{n}{10}+1}$")


class OverlineTests(unittest.TestCase):
    def test_bar_forms_to_overline(self):
        cases = {
            r"$\bar{A}$": r"$\overline{A}$",
            r"$\bar A$": r"$\overline{A}$",
            r"$\bar{AB}$": r"$\overline{AB}$",
            r"$\bar{\alpha}$": r"$\overline{\alpha}$",
            r"$\bar\alpha$": r"$\overline{\alpha}$",
            r"事件 $\bar A$ 与 $\bar{B}$": r"事件 $\overline{A}$ 与 $\overline{B}$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(script_norm.normalize_overline(source), expected)
                self.assertEqual(question_text.normalize_latex(source), expected)
                self.assertEqual(latex_style_dict.clean_for_write(source)["text"], expected)
                self.assertEqual(latex_norm.clean(source)["text"], expected)

    def test_existing_overline_idempotent(self):
        for source in (r"$\overline{A}$", r"$\overline{AB}$"):
            with self.subTest(source=source):
                self.assertEqual(script_norm.normalize_overline(source), source)
                self.assertEqual(question_text.normalize_latex(source), source)
                self.assertEqual(latex_style_dict.clean_for_write(source)["text"], source)
                self.assertEqual(latex_norm.clean(source)["text"], source)

    def test_plain_text_and_protected_untouched(self):
        for source in (
            "bar 是普通英文单词，bar{A} 不是命令",
            r"$\barbar{A}$ 是别的命令",
            r"$\text{\bar{A}}$",
            r"$\bar$",
        ):
            with self.subTest(source=source):
                self.assertEqual(script_norm.normalize_overline(source), source)

    def test_nested_bar_and_combined(self):
        self.assertEqual(
            script_norm.normalize(r"$\bar{\bar{A}}$")[0],
            r"$\overline{\overline{A}}$")
        source = r"$P(\bar A)+x^{\,n/10+1}$"
        expected = r"$P(\overline{A})+x^{\frac{n}{10}+1}$"
        self.assertEqual(question_text.normalize_latex(source), expected)
        self.assertEqual(latex_norm.clean(source)["text"], expected)
        self.assertEqual(question_text.normalize_latex(expected), expected)

    def test_other_normalization_entries(self):
        source = r"$P(\bar A)+x^{\,n/10+1}$"
        expected = r"$P(\overline{A})+x^{\frac{n}{10}+1}$"
        self.assertEqual(
            question_text.normalize_question_notation(source)["text"], expected)
        self.assertEqual(latex_norm.normalize_notation(source), expected)
        self.assertEqual(question_text.standardize_math_symbols(source), expected)

    def test_clean_recognized_text_uses_rules(self):
        out = question_text.clean_recognized_text(
            r"事件 $\bar A$ 的概率为 $(\frac{1}{2})^{n/10+1}$。")
        self.assertIn(r"$\overline{A}$", out["text"])
        self.assertIn(r"^{\frac{n}{10}+1}", out["text"])
        self.assertIn("overline", out["rules"])
        self.assertIn("exponent_frac", out["rules"])


if __name__ == "__main__":
    unittest.main()
