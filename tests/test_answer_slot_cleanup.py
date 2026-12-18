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

    def test_multi_marker_is_removed(self) -> None:
        out = question_text.clean_answer_slot("下列正确的是（ ）", "多选")
        self.assertEqual(out["text"], "下列正确的是\\paren")
        again = question_text.clean_answer_slot(out["text"], "multiple_choice")
        self.assertEqual(again["text"], out["text"])
        out = question_text.clean_answer_slot("（多选）下列正确的是（ ）", "multiple_choice")
        self.assertEqual(out["text"], "下列正确的是\\paren")
        self.assertNotIn("多选", out["text"])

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


class TrailingSlotDedupeTest(unittest.TestCase):
    r"""原卷手绘空位 ``(\qquad)`` 与补写的 ``\paren`` 是同一个作答位。

    归一化统一落成 ``\paren``：重复写出的收敛成一个，只替换括号本体，
    后面的公式定界符与句读留在原位；括号里有内容（``(1,2)``）属于题面、
    不算作答位、原样保留。
    """

    def test_blank_paren_at_end_normalizes_to_paren(self) -> None:
        cases = [
            (r"则 $m = (\qquad)$", r"则 $m = \paren$"),
            (r"则 $m = (\qquad)$\paren", r"则 $m = \paren$"),
            (r"则 $m = (\qquad)(\qquad)$", r"则 $m = \paren$"),
            (r"则 $m = (\quad)$\paren\paren", r"则 $m = \paren$"),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                out = question_text.clean_answer_slot(source, "single_choice")
                self.assertEqual(out["text"], expected)
                self.assertEqual(out["text"].count("\\paren"), 1)
                again = question_text.clean_answer_slot(out["text"], "single_choice")
                self.assertEqual(again["text"], out["text"])
                self.assertFalse(again["changed"])

    def test_duplicate_with_space_between_is_idempotent(self) -> None:
        out = question_text.clean_answer_slot(
            r"则 $m = (\qquad)$ \paren", "single_choice")
        self.assertEqual(out["text"], r"则 $m = \paren$")
        again = question_text.clean_answer_slot(out["text"], "single_choice")
        self.assertEqual(again["text"], out["text"])
        self.assertFalse(again["changed"])

    def test_punctuation_and_leftright_forms_are_recognized(self) -> None:
        cases = [
            (r"则 $m = (\qquad)$。", r"则 $m = \paren$。"),
            (r"则 $m = （\qquad）", r"则 $m = \paren"),
            (r"则 $m = \left(\qquad\right)$", r"则 $m = \paren$"),
            (r"则 $m = (\hspace{2em})$,", r"则 $m = \paren$,"),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                out = question_text.clean_answer_slot(source, "single_choice")
                self.assertEqual(out["text"], expected)
                self.assertTrue(out["changed"])

    def test_content_paren_is_a_stem_part_not_a_slot(self) -> None:
        for source in (r"则 $m = (1,2)$", r"则 $m = \left(1,2\right)$",
                       r"则 $m = (a+b)$。"):
            with self.subTest(source=source):
                out = question_text.clean_answer_slot(source, "single_choice")
                self.assertEqual(out["text"], source)
                self.assertFalse(out["changed"])

    def test_braces_are_not_answer_slots(self) -> None:
        source = r"则 $m = \{x\mid x>0\}$"
        for kind in ("", "fill_blank", "proof", "solution"):
            with self.subTest(kind=kind):
                self.assertEqual(
                    question_text.clean_answer_slot(source, kind)["text"], source)
        # 选择题仍按原口径补作答位，但不碰花括号里的题面。
        out = question_text.clean_answer_slot(source, "single_choice")
        self.assertEqual(out["text"], source + "\\paren")

    def test_fill_and_solution_keep_old_behavior(self) -> None:
        self.assertEqual(
            question_text.clean_answer_slot("方程的解是 ＿＿＿＿＿", "fill_blank")["text"],
            "方程的解是 \\fillin")
        stem = "求函数的最小值（ ）"
        for kind in ("solution", "proof", ""):
            with self.subTest(kind=kind):
                self.assertEqual(
                    question_text.clean_answer_slot(stem, kind)["text"], stem)


class TrailingImageSlotTest(unittest.TestCase):
    r"""题干末尾带图块：作答位收口到图块之前，图片独占一行排在后面。

    旧链路把图块拼成 ``(\quad)$\n\n$![](path)$\paren``：手绘空括号与 ``\paren``
    各算一个作答位，渲染成「( ) ( )」，图块还被夹在中间。落库口径应当是
    ``$\paren\n\n![](path)``——只留一个作答位，图块块级独占一行。
    """

    SOURCE = (r"则 $m = (\quad)$" + "\n\n"
              + r"$![](/static/pending/pimg_x.jpg)$\paren")
    EXPECTED = r"则 $m = $\paren" + "\n\n![](/static/pending/pimg_x.jpg)"

    def test_choice_slot_collapses_before_image(self) -> None:
        out = question_text.clean_answer_slot(self.SOURCE, "single_choice")
        self.assertEqual(out["text"], self.EXPECTED)
        again = question_text.clean_answer_slot(out["text"], "single_choice")
        self.assertEqual(again["text"], out["text"])
        self.assertFalse(again["changed"])

    def test_inline_tail_image_also_gets_its_own_line(self) -> None:
        """存量数据图块紧贴正文（没有换行）：也要切成块级独占一行。"""
        out = question_text.clean_answer_slot(
            r"则 $m = (\quad)$![](/static/pending/pimg_x.jpg)", "single_choice")
        self.assertEqual(out["text"], self.EXPECTED)

    def test_finalize_choice_document(self) -> None:
        document = {
            "type": "single_choice",
            "stem": self.SOURCE,
            "options": [{"key": "A", "content": "1"}, {"key": "B", "content": "2"}],
        }
        out = question_text.finalize_answer_slots(document)
        self.assertEqual(out["stem"], self.EXPECTED)
        again = question_text.finalize_answer_slots(dict(out))
        self.assertEqual(again["stem"], out["stem"])

    def test_without_image_normalizes_hand_slot(self) -> None:
        """没图块时手绘空括号同样归一成 \\paren，不再原样留着 (\\quad)。"""
        for kind in ("single_choice", "multiple_choice"):
            with self.subTest(kind=kind):
                out = question_text.clean_answer_slot(
                    r"则 $m = (\quad)$", kind)
                self.assertEqual(out["text"], r"则 $m = \paren$")
                document = {"type": kind, "stem": r"则 $m = (\quad)$"}
                self.assertEqual(question_text.finalize_answer_slots(document)["stem"],
                                 r"则 $m = \paren$")

    def test_solution_image_is_not_given_a_slot(self) -> None:
        document = {"type": "solution", "stem": "如图\n\n![](/static/pending/a.png)"}
        self.assertEqual(question_text.finalize_answer_slots(document)["stem"],
                         "如图\n\n![](/static/pending/a.png)")

class SolutionBreakTest(unittest.TestCase):
    def test_period_and_semicolon_break_lines(self) -> None:
        text = "由题意得 $x=1$。代入得 $y=2$；故答案为 $3$。"
        out = question_text.break_solution_sentences(text)
        self.assertEqual(out["text"],
                         "由题意得 $x=1$。\n代入得 $y=2$；\n故答案为 $3$。")

    def test_summary_starts_new_line(self) -> None:
        text = "前两步成立，综上，原式得证。"
        out = question_text.break_solution_sentences(text)
        self.assertEqual(out["text"], "前两步成立，\n综上，原式得证。")

    def test_math_and_latex_groups_are_not_split(self) -> None:
        text = "计算 $a。b$ 与 $\\text{甲。乙}$。完成。"
        out = question_text.break_solution_sentences(text)
        self.assertEqual(out["text"], "计算 $a。b$ 与 $\\text{甲。乙}$。\n完成。")

    def test_idempotent(self) -> None:
        text = "第一句。第二句；综上，结论成立。"
        first = question_text.break_solution_sentences(text)
        second = question_text.break_solution_sentences(first["text"])
        self.assertEqual(second["text"], first["text"])
        self.assertFalse(second["changed"])

    def test_only_solution_label_breaks(self) -> None:
        text = "第一句。第二句。"
        stem = question_text.clean_recognized_text(text, "", "题干")
        solution = question_text.clean_recognized_text(text, "", "解析")
        self.assertEqual(stem["text"], text)
        self.assertEqual(solution["text"], "第一句。\n第二句。")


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

    def test_delta_before_three_uppercase_letters_is_triangle_only(self) -> None:
        # Δ 后接 3 个大写字母（ABC/BCD/POD…）是三角形符号 △ 误写，统一换成 \triangle。
        for letters in ("ABC", "BCD", "POD"):
            out = question_text.normalize_math_symbols("$\\Delta " + letters + "$")
            self.assertEqual(out["text"], "$\\triangle " + letters + "$")
        # 德尔塔正常接关系符号、单个字母或 4 个以上字母时保持原样。
        for unchanged in ("$\\Delta > 0$", "$\\Delta \\leqslant 0$", "$\\Delta x$",
                          "$\\Delta ABCD$", "$\\Delta$"):
            out = question_text.normalize_math_symbols(unchanged)
            self.assertEqual(out["text"], unchanged)
            self.assertFalse(out["changed"])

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
