"""军令 #52：识别回填清洗单源（作答位 / 折行 / 记号）的行为锁。"""

from __future__ import annotations

import unittest

from app.core.content import question_text


class AnswerSlotTest(unittest.TestCase):
    def test_single_choice_fullwidth_and_halfwidth(self) -> None:
        for stem in ("已知 $x=1$，则 $y=$（  ）",
                     "已知 $x=1$，则 $y=$（ ）",
                     "已知 $x=1$，则 $y=$(  )",
                     "已知 $x=1$，则 $y=$\t( )"):
            out = question_text.clean_answer_slot(stem, "single_choice")
            self.assertEqual(out["text"].count("\\paren"), 1, stem)
            self.assertNotIn("（  ）", out["text"])
            self.assertTrue(out["text"].endswith("\\paren"), out["text"])

    def test_choice_keeps_existing_paren_and_drops_extras(self) -> None:
        out = question_text.clean_answer_slot("故选\\paren（  ）", "单选")
        self.assertEqual(out["text"], "故选\\paren")

    def test_multi_appends_marker_once(self) -> None:
        out = question_text.clean_answer_slot("下列正确的是（ ）", "多选")
        self.assertEqual(out["text"], "下列正确的是（多选）\\paren")
        again = question_text.clean_answer_slot(out["text"], "multiple_choice")
        self.assertEqual(again["text"], out["text"])

    def test_fill_blank_slots(self) -> None:
        out = question_text.clean_answer_slot("方程的解是 ＿＿＿＿＿", "fill_blank")
        self.assertEqual(out["text"], "方程的解是 \\fillin")
        # 整个数学段只有一个空位：剥掉 $ 定界符，绝不产出 $\fillin$
        out = question_text.clean_answer_slot("答案是 $\\underline{\\quad}$", "填空")
        self.assertEqual(out["text"], "答案是 \\fillin")
        out = question_text.clean_answer_slot("解为（ ）", "fill_blank")
        self.assertEqual(out["text"], "解为\\fillin")

    def test_more_blank_forms_share_one_recognizer(self) -> None:
        cases = [
            ("甲 \\blank 乙", "甲 \\fillin 乙"),
            ("甲 \\underline{\\hspace{2em}} 乙", "甲 \\fillin 乙"),
            ("甲 \\underline{\\phantom{xx}} 乙", "甲 \\fillin 乙"),
            ("甲 \\underline{\\qquad} 乙", "甲 \\fillin 乙"),
            ("甲 __ 乙", "甲 \\fillin 乙"),
            ("甲 \\_\\_\\_\\_ 乙", "甲 \\fillin 乙"),
            ("甲 _ 乙", "甲 \\fillin 乙"),
            ("甲 \\left(\\right) 乙", "甲 \\fillin 乙"),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(
                    question_text.clean_answer_slot(source, "fill_blank")["text"],
                    expected)

    def test_embedded_math_blank_splits_the_math_span(self) -> None:
        out = question_text.clean_answer_slot("$x=\\fillin+1$", "fill_blank")
        self.assertEqual(out["text"], "$x=$\\fillin$+1$")

    def test_subscripts_are_not_blanks(self) -> None:
        for source in ("$z _ { 1 }$", "$R_+$", "$R_{+}$", "已知 a_b 是变量"):
            with self.subTest(source=source):
                out = question_text.clean_answer_slot(source, "fill_blank")
                self.assertEqual(out["text"], source)
                self.assertFalse(out["changed"])

    def test_fillin_parameters_are_consumed_with_warning(self) -> None:
        out = question_text.clean_answer_slot("填 \\fillin*[提示] 处", "fill_blank")
        self.assertEqual(out["text"], "填 \\fillin 处")
        self.assertEqual(len(out["warnings"]), 2, out["warnings"])

    def test_solution_and_proof_untouched(self) -> None:
        stem = "求函数的最小值（ ）"
        for kind in ("solution", "proof", ""):
            out = question_text.clean_answer_slot(stem, kind)
            self.assertEqual(out["text"], stem)
            self.assertFalse(out["changed"])


class MergeWrappedLinesTest(unittest.TestCase):
    def test_joins_wrapped_lines(self) -> None:
        text = "已知函数 $f(x)=x^2+2x$\n在区间 $[-1,1]$ 上的最大值。"
        out = question_text.merge_wrapped_lines(text, "题干")
        self.assertEqual(out["text"], "已知函数 $f(x)=x^2+2x$在区间 $[-1,1]$ 上的最大值。")
        self.assertEqual(out["warnings"], [])

    def test_keeps_paragraphs_numbered_and_items(self) -> None:
        text = "第一段。\n\n（1）求导；\n（2）求最值。"
        out = question_text.merge_wrapped_lines(text, "解析")
        self.assertEqual(out["text"], text)

    def test_terminal_punctuation_blocks_merge(self) -> None:
        text = "第一句。\n第二句"
        self.assertEqual(question_text.merge_wrapped_lines(text)["text"], text)

    def test_numeric_fragment_kept_with_warning(self) -> None:
        text = "已知 $\\frac{1}{2}$ 的倒数\n3\n是常数。"
        out = question_text.merge_wrapped_lines(text, "题干")
        self.assertIn("\n3\n", out["text"])
        self.assertEqual(len(out["warnings"]), 1)
        self.assertIn("碎片", out["warnings"][0])


class NormalizeMathSymbolsTest(unittest.TestCase):
    def test_delta_word_becomes_triangle(self) -> None:
        out = question_text.normalize_math_symbols("在 $\\Delta ABC$ 中，$AB=AC$。")
        self.assertEqual(out["text"], "在 $\\triangle ABC$ 中，$AB=AC$。")

    def test_function_variable_gap(self) -> None:
        out = question_text.normalize_math_symbols("$\\cosC+\\sinA$ 的值")
        self.assertEqual(out["text"], "$\\cos C+\\sin A$ 的值")

    def test_hyperbolic_functions_untouched(self) -> None:
        text = "$\\cosh x+\\sinh y+\\tanh z$"
        out = question_text.normalize_math_symbols(text)
        self.assertEqual(out["text"], text)
        self.assertFalse(out["changed"])

    def test_outside_math_ignored(self) -> None:
        text = "cosC 是正文里的英文，不是公式"
        self.assertEqual(question_text.normalize_math_symbols(text)["text"], text)


class CleanRecognizedTextTest(unittest.TestCase):
    def test_pipeline_and_idempotence(self) -> None:
        text = "已知 $\\Delta ABC$ 中 $\\cosC=\\frac{1}{2}$，\n则 $A=$（  ）"
        first = question_text.clean_recognized_text(text, "single_choice", "题干")
        self.assertEqual(
            first["text"],
            "已知 $\\triangle ABC$ 中 $\\cos C=\\frac{1}{2}$，则 $A=$\\paren")
        self.assertTrue(first["changed"])
        second = question_text.clean_recognized_text(first["text"], "single_choice", "题干")
        self.assertFalse(second["changed"])
        self.assertEqual(second["text"], first["text"])

    def test_non_string_returns_empty(self) -> None:
        out = question_text.clean_recognized_text(None, "single_choice")
        self.assertEqual(out["text"], "")
        self.assertFalse(out["changed"])


if __name__ == "__main__":
    unittest.main()
