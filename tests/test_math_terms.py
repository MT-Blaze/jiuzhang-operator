"""``math_terms`` 纯函数契约：并列项拆分与裸坐标识别。

钉住边界：只拆顶层、只拆简单项；括号内逗号、英文短语、长单词并列都不动。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.content import math_terms  # noqa: E402


class SplitParallelTest(unittest.TestCase):
    def test_point_lists_split(self) -> None:
        self.assertEqual(math_terms.split_parallel("A, C, C_1, A_1"),
                         ["A", "C", "C_1", "A_1"])
        self.assertEqual(math_terms.split_parallel("C_1, M, O"),
                         ["C_1", "M", "O"])
        self.assertEqual(math_terms.split_parallel("x, y"), ["x", "y"])

    def test_internal_commas_never_split(self) -> None:
        for text in ("f(x,y)", "(1,2)", "\\{1,2\\}", "[0,1]"):
            with self.subTest(text=text):
                self.assertIsNone(math_terms.split_parallel(text))

    def test_prose_is_not_split(self) -> None:
        for text in ("Hello, World", "AB, CD", "A, B两种"):
            with self.subTest(text=text):
                self.assertIsNone(math_terms.split_parallel(text))


class BareCoordinateTest(unittest.TestCase):
    def test_numeric_coordinates(self) -> None:
        for text in ("(1,2)", "(-1,3/2)", "(0,0)", "(1,2,3)"):
            with self.subTest(text=text):
                self.assertTrue(math_terms.is_bare_coordinate(text))

    def test_fullwidth_source_is_recognized_and_folded(self) -> None:
        """全角/混排源按同一口径识别，规范输出始终是半角 ``(1,2)``。"""
        for text, expected in (
                ("（1，2）", "(1,2)"),
                ("(1，2)", "(1,2)"),
                ("（1,2）", "(1,2)"),
                ("（-1，3/2）", "(-1,3/2)")):
            with self.subTest(text=text):
                self.assertEqual(math_terms.normalize_coordinate(text), expected)

    def test_non_coordinates(self) -> None:
        for text in ("(1)", "f(x,y)", "(x,y)", "[1,2]", "(1,2", "（1）",
                     "（其中，1）"):
            with self.subTest(text=text):
                self.assertFalse(math_terms.is_bare_coordinate(text))
                self.assertIsNone(math_terms.normalize_coordinate(text))

    def test_wrap_coordinates_keeps_inner_commas(self) -> None:
        self.assertEqual(math_terms.wrap_coordinates("点(1,2)处"),
                         "点$(1,2)$处")
        self.assertEqual(math_terms.wrap_coordinates("a(0,0) 与 b(-1,3/2)"),
                         "a$(0,0)$ 与 b$(-1,3/2)$")
        self.assertEqual(math_terms.wrap_coordinates("点（1，2）处"),
                         "点$(1,2)$处")


class SentenceTailTest(unittest.TestCase):
    def test_trailing_punctuation_leaves_math(self) -> None:
        self.assertEqual(math_terms.split_sentence_tail("x=1,"), ("x=1", "，"))
        self.assertEqual(math_terms.split_sentence_tail("x=1."), ("x=1", "。"))
        self.assertEqual(math_terms.split_sentence_tail("x=1,."), ("x=1", "，。"))

    def test_internal_punctuation_is_not_a_tail(self) -> None:
        for text in ("(1,2)", "f(x,y)", "1.5", "x=1"):
            with self.subTest(text=text):
                self.assertEqual(math_terms.split_sentence_tail(text), (text, ""))


class SdkFacadeTest(unittest.TestCase):
    def test_sdk_facade_exposes_same_functions(self) -> None:
        from jzo_plugin_sdk.content import math_terms as facade

        self.assertIs(facade.split_parallel, math_terms.split_parallel)
        self.assertIs(facade.is_bare_coordinate, math_terms.is_bare_coordinate)
        self.assertIs(facade.normalize_superscripts,
                      math_terms.normalize_superscripts)
        self.assertIs(facade.is_set_literal, math_terms.is_set_literal)
        self.assertIs(facade.normalize_set_literal,
                      math_terms.normalize_set_literal)
        self.assertIs(facade.set_literal_spans, math_terms.set_literal_spans)
        self.assertIs(facade.normalize_set_braces,
                      math_terms.normalize_set_braces)
        self.assertIs(facade.normalize_math_content,
                      math_terms.normalize_math_content)


class SuperscriptTest(unittest.TestCase):
    def test_unicode_superscripts_fold_to_latex(self) -> None:
        self.assertEqual(math_terms.normalize_superscripts("2⁵=32"), "2^{5}=32")
        self.assertEqual(math_terms.normalize_superscripts("2ⁿ-1"), "2^{n}-1")
        self.assertEqual(math_terms.normalize_superscripts("x²"), "x^{2}")
        self.assertEqual(math_terms.normalize_superscripts(r"\text{cm²}"),
                         r"\text{cm²}")
        self.assertEqual(math_terms.normalize_superscripts("普通中文"),
                         "普通中文")

    def test_superscript_idempotent(self) -> None:
        once = math_terms.normalize_superscripts("2⁵+2ⁿ-1")
        self.assertEqual(math_terms.normalize_superscripts(once), once)


class SetLiteralTest(unittest.TestCase):
    def test_set_literals_normalize_to_escaped_braces(self) -> None:
        for source, expected in (
            ("{1,2,3}", r"\{1,2,3\}"),
            ("{1}", r"\{1\}"),
            ("{3}", r"\{3\}"),
            ("{-1,0,2,3}", r"\{-1,0,2,3\}"),
            ("{x|4<x<5}", r"\{x|4<x<5\}"),
            ("{a,b}", r"\{a,b\}"),
            ("{1,2^{n}}", r"\{1,2^{n}\}"),
        ):
            with self.subTest(source=source):
                self.assertTrue(math_terms.is_set_literal(source))
                self.assertEqual(math_terms.normalize_set_literal(source),
                                 expected)

    def test_non_sets_are_not_recognized(self) -> None:
        for source in ("{Hello,World}", "{cm}", "{甲,乙}", "{}", "{1,2",
                       "{1，2}", "{x^}{y}"):
            with self.subTest(source=source):
                self.assertFalse(math_terms.is_set_literal(source))
                self.assertIsNone(math_terms.normalize_set_literal(source))

    def test_bare_set_spans_skip_latex_structures(self) -> None:
        text = "集合{1,2,3}的非空子集有{1}，且T={1,2}。"
        spans = math_terms.set_literal_spans(text)
        self.assertEqual([text[start:end] for start, end in spans],
                         ["{1,2,3}", "{1}", "{1,2}"])
        for source in (r"\frac{1}{2}", "x^{2}", r"\text{集合{1,2}}",
                       r"\{1,2\}"):
            with self.subTest(source=source):
                self.assertEqual(math_terms.set_literal_spans(source), [])

    def test_normalize_set_braces_protects_latex(self) -> None:
        cases = (
            ("T={1,2,3}", r"T=\{1,2,3\}"),
            ("M_n={a_k|a_k=5-2k,k=1,2,…,n}={3,1,-1,-3,…,5-2n}",
             r"M_n=\{a_k|a_k=5-2k,k=1,2,…,n\}=\{3,1,-1,-3,…,5-2n\}"),
            (r"\frac{1}{2}", r"\frac{1}{2}"),
            ("x^{2}+x_{n}", "x^{2}+x_{n}"),
            (r"\text{集合{1,2}}", r"\text{集合{1,2}}"),
            (r"\{1,2\}", r"\{1,2\}"),
            (r"\left\{1,2\right\}", r"\left\{1,2\right\}"),
        )
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(math_terms.normalize_set_braces(source),
                                 expected)

    def test_normalize_math_content_combines_scripts_and_sets(self) -> None:
        self.assertEqual(math_terms.normalize_math_content("T={1,2ⁿ}"),
                         r"T=\{1,2^{n}\}")
        once = math_terms.normalize_math_content("T={1,2ⁿ}")
        self.assertEqual(math_terms.normalize_math_content(once), once)


if __name__ == "__main__":
    unittest.main()
