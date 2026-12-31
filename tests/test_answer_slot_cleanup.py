"""军令 #52：识别回填清洗单源（作答位 / 折行 / 记号）的行为锁。"""

from __future__ import annotations

import json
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
                # 落库收口把作答位拆出公式：\paren 不在 $...$ 里。
                self.assertEqual(question_text.finalize_answer_slots(document)["stem"],
                                 r"则 $m =$ \paren")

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

    def test_markdown_table_rows_are_not_merged(self) -> None:
        text = "附：\n\n| $\\alpha$ | 0.10 |\n| --- | --- |\n| $x_\\alpha$ | 2.706 |\n\n后文。"
        self.assertEqual(question_text.merge_wrapped_lines(text, "题干")["text"], text)
        self.assertEqual(question_text.clean_recognized_text(text, "", "题干")["text"], text)

    def test_tabular_and_html_table_lines_are_not_merged(self) -> None:
        tabular = "\\begin{tabular}{|c|c|}\n\\hline\na & b \\\\ \\hline\n\\end{tabular}"
        self.assertEqual(question_text.merge_wrapped_lines(tabular)["text"], tabular)
        html = "<table>\n<tr><td>a</td></tr>\n</table>"
        self.assertEqual(question_text.merge_wrapped_lines(html)["text"], html)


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

    def test_triangle_variants_become_standard_triangle(self) -> None:
        # 四种漏网写法（△ / 三角形 / Δ / \Delta）+ 任意三个大写字母，数学段内外都归一。
        cases = {
            "求△ABC 的面积.": "求$\\triangle ABC$ 的面积.",
            "△AEB≌△ADC": "$\\triangle AEB$≌$\\triangle ADC$",
            "三角形ABC的面积": "$\\triangle ABC$的面积",
            "三角形 ADP 中": "$\\triangle ADP$ 中",
            "ΔABC 中": "$\\triangle ABC$ 中",
            "\\Delta ABC 中": "$\\triangle ABC$ 中",
            "$△ABC$ 中": "$\\triangle ABC$ 中",
            "$Rt△ABC$ 中": "$\\mathrm{Rt}\\triangle ABC$ 中",
            "$△SBD$": "$\\triangle SBD$",
            "$三角形ABC$": "$\\triangle ABC$",
            "$ΔABC$": "$\\triangle ABC$",
            "$\\Delta ABC$": "$\\triangle ABC$",
            "$\\DeltaABC$": "$\\triangle ABC$",
            "$\\Delta  ABC$": "$\\triangle ABC$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                out = question_text.normalize_math_symbols(source)
                self.assertEqual(out["text"], expected)
                self.assertEqual(out["text"].count("$") % 2, 0)
                again = question_text.normalize_math_symbols(out["text"])
                self.assertEqual(again["text"], out["text"])
                self.assertFalse(again["changed"])

    def test_triangle_lookalikes_and_text_groups_untouched(self) -> None:
        unchanged = (
            "判别式 Δ=b^{2}-4ac，Δ>0，Δx 不是三角形",
            "$\\Delta > 0$，$\\Delta \\leqslant 0$，$\\Delta x$，$\\Delta ABCD$，$\\Delta$",
            "三角形面积与解三角形，△AB 与 △ABCD 都不动",
            "$\\triangle ABC$ 已是标准写法",
            "在 $\\text{△ABC}$ 与 $\\text{三角形ABC}$ 中，文字组不改",
            "$\\textbf{△ABC}$ 与 \\text{三角形ABC} 也不改",
        )
        for text in unchanged:
            with self.subTest(text=text):
                out = question_text.normalize_math_symbols(text)
                self.assertEqual(out["text"], text)
                self.assertFalse(out["changed"])

    def test_outside_triangle_dollars_stay_paired_and_merge_adjacent(self) -> None:
        cases = {
            "已知 $x$，求△ABC 的面积": "已知 $x$，求$\\triangle ABC$ 的面积",
            "$a$△ABC": "$a\\triangle ABC$",
            "△ABC$x$": "$\\triangle ABCx$",
            "$a$△ABC$b$": "$a$ $\\triangle ABC$ $b$",
            "△ABC与△DEF": "$\\triangle ABC$与$\\triangle DEF$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                out = question_text.normalize_math_symbols(source)
                self.assertEqual(out["text"], expected)
                self.assertNotIn("$$", out["text"])
                self.assertEqual(out["text"].count("$") % 2, 0)
                again = question_text.normalize_math_symbols(out["text"])
                self.assertEqual(again["text"], out["text"])
                self.assertFalse(again["changed"])

    def test_rt_triangle_standard_form_and_vertices(self) -> None:
        cases = {
            "在 Rt△PBE 中": "在 $\\mathrm{Rt}\\triangle PBE$ 中",
            "Rt△ABC": "$\\mathrm{Rt}\\triangle ABC$",
            "$Rt△ABC$ 中": "$\\mathrm{Rt}\\triangle ABC$ 中",
            "Rt△AD'O 中": "$\\mathrm{Rt}\\triangle AD'O$ 中",
            "Rt△A_1B_1C_1 中": "$\\mathrm{Rt}\\triangle A_{1}B_{1}C_{1}$ 中",
            "Rt△A_{1}B_{1}C_{1} 中": "$\\mathrm{Rt}\\triangle A_{1}B_{1}C_{1}$ 中",
            "Rt△O₁O₂E 中": "$\\mathrm{Rt}\\triangle O_{1}O_{2}E$ 中",
            "在 $Rt△AD'O$ 中": "在 $\\mathrm{Rt}\\triangle AD'O$ 中",
            "在 $Rt_{\\triangle}BCF$ 中": "在 $\\mathrm{Rt}\\triangle BCF$ 中",
            "在 $\\mathrm{Rt}_{\\triangle}POE$ 中": "在 $\\mathrm{Rt}\\triangle POE$ 中",
            "在 $Rt_{\\triangle ABC}$ 中": "在 $\\mathrm{Rt}\\triangle ABC$ 中",
            "在 $Rt$\\triangle ADE$ 中": "在 $\\mathrm{Rt}\\triangle ADE$ 中",
            "在 $Rt$ $\\triangle ADE$ 中": "在 $\\mathrm{Rt}\\triangle ADE$ 中",
            "在$Rt\\triangle PBE$中": "在$\\mathrm{Rt}\\triangle PBE$中",
            "在 $Rt\\triangle ABC$ 中": "在 $\\mathrm{Rt}\\triangle ABC$ 中",
            "Rt\\triangle ABC": "$\\mathrm{Rt}\\triangle ABC$",
            "在 $Rt△$ $AA_{1}P$ 中": "在 $\\mathrm{Rt}\\triangle AA_{1}P$ 中",
            "在 $Rt△$ $O_{2}\\,O_{1}\\,D_{1}$ 中":
                "在 $\\mathrm{Rt}\\triangle O_{2}\\,O_{1}\\,D_{1}$ 中",
            "在 $∴ R\\,\\mathrm{t}△O₁O₂E$ 中":
                "在 $∴ \\mathrm{Rt}\\triangle O_{1}O_{2}E$ 中",
            "在 R\\,\\mathrm{t}△O₁O₂E 中":
                "在 $\\mathrm{Rt}\\triangle O_{1}O_{2}E$ 中",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                out = question_text.normalize_math_symbols(source)
                self.assertEqual(out["text"], expected)
                self.assertEqual(out["text"].count("$") % 2, 0)
                self.assertNotIn("$Rt$\\triangle", out["text"])
                again = question_text.normalize_math_symbols(out["text"])
                self.assertEqual(again["text"], out["text"])
                self.assertFalse(again["changed"])

    def test_rt_triangle_two_occurrences_keep_newlines_and_pairs(self) -> None:
        raw = ("在 Rt△ADE 中，设 x=1。\n\n"
               "在 Rt△ABH 中，设 y=2。")
        out = question_text.normalize_math_symbols(raw)
        self.assertEqual(
            out["text"],
            "在 $\\mathrm{Rt}\\triangle ADE$ 中，设 x=1。\n\n"
            "在 $\\mathrm{Rt}\\triangle ABH$ 中，设 y=2。")
        self.assertEqual(out["text"].count("\n"), raw.count("\n"))
        self.assertEqual(out["text"].count("$") % 2, 0)
        self.assertNotIn("$Rt$\\triangle", out["text"])
        again = question_text.normalize_math_symbols(out["text"])
        self.assertEqual(again["text"], out["text"])
        self.assertFalse(again["changed"])
        pbe = "在 Rt△PBE 中，PE=1。\n\n在 Rt△PBE 中，PE=2。"
        cleaned = question_text.clean_recognized_text(pbe, "", "解析")
        self.assertEqual(
            cleaned["text"],
            "在 $\\mathrm{Rt}\\triangle PBE$ 中，PE=1。\n\n"
            "在 $\\mathrm{Rt}\\triangle PBE$ 中，PE=2。")
        self.assertEqual(cleaned["text"].count("\n"), pbe.count("\n"))
        self.assertEqual(cleaned["text"].count("$") % 2, 0)
        self.assertNotIn("$Rt$\\triangle", cleaned["text"])

    def test_rt_triangle_lookalikes_and_area_subscripts_untouched(self) -> None:
        unchanged = (
            "Rt△ABCD 与 Rt△AB 都不是三点写法",
            "判别式 Δ>0，Δx 不是三角形，Rt 不是三角形前缀",
            "$\\Delta = 9 - 4(4a - 1)$",
            "$\\triangle ABCD$ 已是四点",
            "$S_{\\triangle ABC} = 6$ 正常面积下标",
            "$\\text{Rt△ABC}$ 与 $\\text{Rt}_{\\triangle}ABC$ 不改",
            "$\\text{Rt\\triangle ABC}$ 不改",
            "Rt 后面不接三角形时不动，如 Rt 表示其它缩写",
        )
        for text in unchanged:
            with self.subTest(text=text):
                out = question_text.normalize_math_symbols(text)
                self.assertEqual(out["text"], text)
                self.assertFalse(out["changed"])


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

    def test_clean_recognized_text_normalizes_triangle_forms(self) -> None:
        stem = ("在△ABC中，$A=90^\\circ$，$\\Delta AEB$ 为等腰三角形，"
                "正三角形BCD中，求△ACD 的面积.")
        first = question_text.clean_recognized_text(stem, "solution", "题干")
        self.assertIn("symbols", first["rules"])
        self.assertEqual(
            first["text"],
            "在$\\triangle ABC$中，$A=90^\\circ$，$\\triangle AEB$ 为等腰三角形，"
            "正$\\triangle BCD$中，求$\\triangle ACD$ 的面积.")
        self.assertEqual(first["text"].count("$") % 2, 0)
        second = question_text.clean_recognized_text(
            first["text"], "solution", "题干")
        self.assertFalse(second["changed"])
        self.assertEqual(second["text"], first["text"])


class FinalizeTriangleSymbolTest(unittest.TestCase):
    """落库收口与识别出口共用同一份三角形归一，且幂等。"""

    def test_finalize_stem_solution_options(self) -> None:
        document = {
            "type": "solution",
            "stem": "求△ABC 的面积.",
            "solution": "在 $Rt△ABC$ 中，$AB=1$；由 $\\Delta ACD$ 得证。",
            "options": [{"key": "A", "content": "三角形ABC 是锐角三角形"}],
            "answer": {"kind": "solution", "final": "△ABC"},
        }
        question_text.finalize_answer_slots(document)
        self.assertEqual(document["stem"], "求$\\triangle ABC$ 的面积.")
        self.assertEqual(
            document["solution"],
            "在 $\\mathrm{Rt}\\triangle ABC$ 中，$AB=1$；由 $\\triangle ACD$ 得证。")
        self.assertEqual(
            document["options"][0]["content"],
            "$\\triangle ABC$ 是锐角三角形")
        # 答案字段不归本收口管，保持原样。
        self.assertEqual(document["answer"]["final"], "△ABC")
        snapshot = repr(document)
        question_text.finalize_answer_slots(document)
        self.assertEqual(repr(document), snapshot)


class RomanSubLabelTest(unittest.TestCase):
    """小问标号统一：全角括号 + Unicode 罗马数字，公式包裹拆成纯文本。"""

    def test_standard_and_ocr_variants(self) -> None:
        cases = {
            "(I)": "$(\\mathrm{I})$", "(II)": "$(\\mathrm{II})$",
            "(III)": "$(\\mathrm{III})$", "(IV)": "$(\\mathrm{IV})$",
            "(V)": "$(\\mathrm{V})$", "(VI)": "$(\\mathrm{VI})$",
            "(X)": "$(\\mathrm{X})$",
            "（Ⅰ)": "$(\\mathrm{I})$", "(Ⅱ）": "$(\\mathrm{II})$",
            "（Ⅱ）": "$(\\mathrm{II})$",
            "(L)": "$(\\mathrm{I})$", "(IL)": "$(\\mathrm{II})$",
            "(LI)": "$(\\mathrm{II})$", "(LL)": "$(\\mathrm{II})$",
            "(LLL)": "$(\\mathrm{III})$",
            "($I$)": "$(\\mathrm{I})$", "($II$)": "$(\\mathrm{II})$",
            "$(I)$": "$(\\mathrm{I})$", "$(II)$": "$(\\mathrm{II})$",
            "$(III)$": "$(\\mathrm{III})$", "$（Ⅰ）$": "$(\\mathrm{I})$",
            "$(\\mathrm{I})$": "$(\\mathrm{I})$",
            "$(\\text{I})$": "$(\\mathrm{I})$",
            "$\\left(I\\right)$": "$(\\mathrm{I})$",
            "$(II) 6$": "$(\\mathrm{II})$ 6",
            "(i)": "$(i)$", "(ii)": "$(ii)$", "（iii）": "$(iii)$",
            "($i$)": "$(i)$", "$(i)$": "$(i)$", "$(iv)$": "$(iv)$",
            "$(\\mathrm{i})$": "$(i)$", "$(x)$": "$(x)$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                out = question_text.normalize_question_notation(source)
                self.assertEqual(out["text"], expected)
                again = question_text.normalize_question_notation(out["text"])
                self.assertEqual(again["text"], expected)
                self.assertFalse(again["changed"])

    def test_split_labels_out_of_formula_and_keep_other_math(self) -> None:
        cases = {
            "($II$)若 $a = 2$": "$(\\mathrm{II})$若 $a = 2$",
            "$(I)$ $\\dfrac{4}{5}$ $(II)$ $\\dfrac{2\\sqrt{5}-\\sqrt{15}}{10}$":
                "$(\\mathrm{I})$ $\\dfrac{4}{5}$ $(\\mathrm{II})$ $\\dfrac{2\\sqrt{5}-\\sqrt{15}}{10}$",
            "$(I) 5 (II)$ $\\left(k + \\dfrac{1}{12}\\right)$":
                "$(\\mathrm{I})$ 5 $(\\mathrm{II})$ $\\left(k + \\dfrac{1}{12}\\right)$",
            "$(I)x^2+1$": "$(\\mathrm{I})$ $x^2+1$",
            "$(I) \\dfrac{1}{2}$": "$(\\mathrm{I})$ $\\dfrac{1}{2}$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                out = question_text.normalize_question_notation(source)
                self.assertEqual(out["text"], expected)
                self.assertEqual(out["text"].count("$") % 2, 0)
                again = question_text.normalize_question_notation(out["text"])
                self.assertEqual(again["text"], expected)
                self.assertFalse(again["changed"])

    def test_lookalikes_are_not_touched(self) -> None:
        for text in ("(1)", "(2)", "(I+1)", "(1,2)", "(N - V)",
                     "$f(I)$", "$1(I)$", "由（Ⅰ）可知", "由 $(I)$ 可得",
                     "由(i)可知", "$f(x)$", "E(X)", "D （Ⅹ） = 1"):
            with self.subTest(text=text):
                out = question_text.normalize_question_notation(text)
                self.assertEqual(out["text"], text)
                self.assertFalse(out["changed"])


class SlotOutsideMathTest(unittest.TestCase):
    r"""``\fillin`` / ``\paren`` 绝不留在公式里，剩余数学段仍成对包裹。"""

    def test_slot_commands_are_unwrapped(self) -> None:
        cases = {
            "$\\fillin$": "\\fillin",
            "$B = \\fillin$": "$B =$ \\fillin",
            "$\\sin\\dfrac{2023\\pi}{6}=\\paren$":
                "$\\sin\\dfrac{2023\\pi}{6}=$ \\paren",
            "$A \\cap B = \\paren$": "$A \\cap B =$ \\paren",
            "$\\fillin$.$": "\\fillin.",
            "$x=\\fillin+1$": "$x=$ \\fillin $+1$",
            "$\\fillin$ 千米": "\\fillin 千米",
            "\\fillin 已是裸命令": "\\fillin 已是裸命令",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                out = question_text.normalize_question_notation(source)
                self.assertEqual(out["text"], expected)
                spans = question_text.latex_style_dict.math_spans(out["text"])
                for start, end, _unclosed in spans:
                    self.assertNotRegex(out["text"][start:end],
                                        r"\\(?:fillin|paren)")
                again = question_text.normalize_question_notation(out["text"])
                self.assertEqual(again["text"], expected)
                self.assertFalse(again["changed"])

    def test_finalize_covers_stem_options_solution_answer_prompt(self) -> None:
        document = {
            "type": "solution",
            "stem": "在 $\\triangle ABC$ 中，若 $B = \\fillin$，则 $x=\\paren$",
            "solution": "（Ⅰ）由 $(II)$ 得 $y=\\fillin$",
            "options": [{"key": "A", "content": "$A \\cap B = \\paren$"}],
            "answer": {"kind": "text", "content": "$(I)$ $B = \\fillin$",
                       "final": "$x = \\paren$"},
            "prompt": "$p = \\fillin$",
        }
        question_text.finalize_answer_slots(document)
        self.assertEqual(
            document["stem"],
            "在 $\\triangle ABC$ 中，若 $B =$ \\fillin，则 $x=$ \\paren")
        self.assertEqual(document["solution"],
                         "$(\\mathrm{I})$由 $(\\mathrm{II})$ 得 $y=$ \\fillin.")
        self.assertEqual(document["options"][0]["content"],
                         "$A \\cap B =$ \\paren")
        self.assertEqual(document["answer"]["content"],
                         "$(\\mathrm{I})$ $B =$ \\fillin.")
        self.assertEqual(document["answer"]["final"], "$x =$ \\paren")
        self.assertEqual(document["prompt"], "$p =$ \\fillin.")
        snapshot = repr(document)
        question_text.finalize_answer_slots(document)
        self.assertEqual(repr(document), snapshot)

    def test_clean_recognized_text_applies_all_cleanup(self) -> None:
        out = question_text.clean_recognized_text(
            "($II$)若 $B = \\fillin$，且 $x=\\paren$；$\\fillin$.$",
            "fill_blank", "题干")
        self.assertEqual(
            out["text"],
            "$(\\mathrm{II})$若 $B =$ \\fillin，且 $x=$ \\paren；\\fillin.")
        self.assertEqual(out["text"].count("$") % 2, 0)
        again = question_text.clean_recognized_text(out["text"], "fill_blank", "题干")
        self.assertFalse(again["changed"])


class StrayDollarCleanupTest(unittest.TestCase):
    def test_five_reported_shapes(self) -> None:
        cases = {
            "最小值为$\\fillin$.$": "最小值为\\fillin.",
            "高为 $3 \\sqrt{15} \\mathrm{~km}, $B$ 是母线 $S A$ 上一点":
                "高为 $3 \\sqrt{15} \\mathrm{~km}, B$ 是母线 $S A$ 上一点",
            "$M \\subseteq N$,NI$ $P = \\varnothing$":
                "$M \\subseteq N$,NI $P = \\varnothing$",
            "$![](asset://img_sol_16_0)$f(x)$ 是定义域为 $(-∞,+∞)$ 的奇函数":
                "![](asset://img_sol_16_0)$f(x)$ 是定义域为 $(-∞,+∞)$ 的奇函数",
            "取值范围为$\\fillin$.$": "取值范围为\\fillin.",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                out = question_text.normalize_question_notation(source)
                self.assertEqual(out["text"], expected)
                self.assertEqual(out["text"].count("$") % 2, 0)
                again = question_text.normalize_question_notation(out["text"])
                self.assertEqual(again["text"], expected)
                self.assertFalse(again["changed"])


class VectorNotationTest(unittest.TestCase):
    def test_low_risk_vector_forms_are_normalized(self) -> None:
        cases = {
            "$\\vec {\\alpha} = 1$": "$\\vec{\\alpha} = 1$",
            "$\\overrightarrow {D B}$": "$\\overrightarrow{DB}$",
            "$\\left| \\overrightarrow{AB} \\right|$": "$|\\overrightarrow{AB}|$",
            "$\\vec{AB}$": "$\\overrightarrow{AB}$",
            "$\\vec a + \\vec{b}$": "$\\vec{a} + \\vec{b}$",
            "$DG\\bot BC$": "$DG\\perp BC$",
            "$\\left|\\vec{a}\\right|$": "$|\\vec{a}|$",
            "$| \\vec{a}|$": "$|\\vec{a}|$",
            # 单个字母的向量统一 \vec（2026-12-29）
            "$\\overrightarrow{a}=\\overrightarrow{b}$": "$\\vec{a}=\\vec{b}$",
            "$|\\overrightarrow{a}|^{2}$": "$|\\vec{a}|^{2}$",
            "$\\overrightarrow {m}\\perp\\overrightarrow {n}$": "$\\vec{m}\\perp\\vec{n}$",
            "$\\overrightarrow{a}^{2}\\ne\\overrightarrow{b}^{2}$": "$\\vec{a}^{2}\\ne\\vec{b}^{2}$",
            # 零向量/两点向量保留 \overrightarrow
            "$\\overrightarrow{0}$": "$\\overrightarrow{0}$",
            "$\\overrightarrow{AB}=\\vec{a}$": "$\\overrightarrow{AB}=\\vec{a}$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                out = question_text.normalize_question_notation(source)
                self.assertEqual(out["text"], expected)
                again = question_text.normalize_question_notation(out["text"])
                self.assertEqual(again["text"], expected)
                self.assertFalse(again["changed"])

    def test_complex_abs_and_standard_forms_stay(self) -> None:
        for text in ("$\\left|\\vec{a}+\\vec{b}\\right|$",
                     "$\\vec{a}\\times\\vec{b}$",
                     "$\\vec{a}\\parallel\\vec{b}$",
                     "$\\vec{a}\\perp\\vec{b}$",
                     "$\\langle\\vec{a},\\vec{b}\\rangle$",
                     "$\\vec{a}\\cdot\\vec{b}$",
                     "正文里的 \\vec a 与 // 不动"):
            with self.subTest(text=text):
                out = question_text.normalize_question_notation(text)
                self.assertEqual(out["text"], text)
                self.assertFalse(out["changed"])


class CircledNumberTest(unittest.TestCase):
    def test_textcircled_becomes_unicode(self) -> None:
        cases = {
            "$\\textcircled{1}$ 与 $\\textcircled{2}$": "$①$ 与 $②$",
            "① $y = { \\dfrac{ 5 }{ 4 } } x ; \\ \\textcircled { 2 } y = 2 ^ { x }$":
                "① $y = { \\dfrac{ 5 }{ 4 } } x ; \\ ② y = 2 ^ { x }$",
            "\\textcircled 3、\\textcircled{ 4 }": "③、④",
            "$\\textcircled{\\mathrm{1}}$": "$①$",
            "\\textcircled{10}": "⑩",
            "\\textcircled{A}、\\textcircled{b}": "Ⓐ、ⓑ",
            "$\\textcircled{\\cdot}$": "$\\textcircled{\\cdot}$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                out = question_text.normalize_question_notation(source)
                self.assertEqual(out["text"], expected)
                again = question_text.normalize_question_notation(expected)
                self.assertEqual(again["text"], expected)
                self.assertFalse(again["changed"])


class EventComplementTest(unittest.TestCase):
    def test_event_complements_become_overline(self) -> None:
        cases = {
            # B-085 / B-096：P 里的 \bar{B}、双花括号与空格写法
            "已知事件$A$、$B$互斥，则 $P \\Big ( \\bar { { B } } \\Big ) =$":
                "已知事件$A$、$B$互斥，则 $P \\Big ( \\overline{B} \\Big ) =$",
            "已知事件 $A$、$B$ 互斥，则 $P(\\bar{B}) =$":
                "已知事件 $A$、$B$ 互斥，则 $P(\\overline{B}) =$",
            # B-087：复合事件补集（必须整段上划线）
            "$P(M \\cup N)=1-P(\\bar{M \\cup N})=1-P(\\bar{M} \\cap \\bar{N})$":
                "$P(M \\cup N)=1-P(\\overline{M \\cup N})=1-P(\\overline{M} \\cap \\overline{N})$",
            # B-091：选项里的 P(AB)、P(A\bar{B}+\bar{A}B)
            "$P(AB) \\lt P(A\\bar{B} + \\bar{A}B)$":
                "$P(AB) \\lt P(A\\overline{B} + \\overline{A}B)$",
            "$=\\left[1-P\\left(\\bar{AB}\\right)P(\\bar{C})\\right]P(D)$":
                "$=\\left[1-P\\left(\\overline{AB}\\right)P(\\overline{C})\\right]P(D)$",
            # B-096：文字里「对立事件」
            "$A$ 的对立事件 $\\bar{A}=\\left\\{A_{1}\\right\\}$":
                "$A$ 的对立事件 $\\overline{A}=\\left\\{A_{1}\\right\\}$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                out = question_text.normalize_question_notation(source)
                self.assertEqual(out["text"], expected)
                again = question_text.normalize_question_notation(out["text"])
                self.assertEqual(again["text"], expected)
                self.assertFalse(again["changed"])

    def test_non_probability_bar_also_becomes_overline(self) -> None:
        # 2026-12-27 新规：上划线统一 \overline，不再只限概率语境
        cases = {
            "平均数为 $\\bar{x}$ ，方差为 $s^{2}$":
                "平均数为 $\\overline{x}$ ，方差为 $s^{2}$",
            "则 $\\bar{x}_{4} = 36$ ， $\\bar{z} = \\dfrac{4\\bar{x}_{4}}{6}$":
                "则 $\\overline{x}_{4} = 36$ ， $\\overline{z} = \\dfrac{4\\overline{x}_{4}}{6}$",
            "复数 $z$ 的共轭 $\\bar{z}$ ， $\\bar{z_{2}} = c - d\\mathrm{i}$":
                "复数 $z$ 的共轭 $\\overline{z}$ ， $\\overline{z_{2}} = c - d\\mathrm{i}$",
            "复向量 $\\vec{\\alpha} \\cdot \\vec{\\beta} = z_{1}\\bar { z _ { 3 } } + z_{2}\\bar { z _ { 4 } }$":
                "复向量 $\\vec{\\alpha} \\cdot \\vec{\\beta} = z_{1}\\overline{ z _ { 3 } } + z_{2}\\overline{ z _ { 4 } }$",
            "若 $A$、$B$、$C$ 三点共线，则 $\\bar{AB} = k\\bar{BC}$":
                "若 $A$、$B$、$C$ 三点共线，则 $\\overline{AB} = k\\overline{BC}$",
            "已知复数 $z$ ，则 $\\bar{z} = 1 + \\mathrm{i}$":
                "已知复数 $z$ ，则 $\\overline{z} = 1 + \\mathrm{i}$",
        }
        for source, expected in cases.items():
            with self.subTest(text=source):
                out = question_text.normalize_question_notation(source)
                self.assertEqual(out["text"], expected)
                again = question_text.normalize_question_notation(expected)
                self.assertEqual(again["text"], expected)
                self.assertFalse(again["changed"])

    def test_finalize_and_clean_cover_solution_fields(self) -> None:
        sol = "$P(M \\cup N)=1-P(\\bar{M \\cup N})=1-P(\\bar{M} \\cap \\bar{N})$"
        document = {"stem": "已知事件 $M$、$N$", "type": "single_choice",
                    "options": [{"key": "A", "content": "$P(\\bar{M})=1$"}],
                    "solution": sol}
        question_text.finalize_answer_slots(document)
        self.assertIn("\\overline{M \\cup N}", document["solution"])
        self.assertIn("\\overline{M}", document["options"][0]["content"])
        before = json.dumps(document, ensure_ascii=False)
        question_text.finalize_answer_slots(document)
        self.assertEqual(json.dumps(document, ensure_ascii=False), before)


class TextCommandTest(unittest.TestCase):
    def test_textbf_label_becomes_markdown_bold(self) -> None:
        cases = {
            "\\textbf{分析：}利用不等式性质即可判断。\n\n"
            "\\textbf{详解：}由 $a = 1$，故选：D。":
                "**分析：**利用不等式性质即可判断。\n\n"
                "**详解：**由 $a = 1$，故选：D。",
            "\\textbf{分析}：由图可知":
                "**分析**：由图可知",
            "\\textbf{小问 1 详解：}因为 $x = 1$":
                "**小问 1 详解：**因为 $x = 1$",
            # OCR 把 $ 吃进花括号：把定界符挪回加粗标签之后
            "\\textbf{详解：$}A$选项，$a \\gt 0$":
                "**详解：**$A$选项，$a \\gt 0$",
            "\\textbf{分析：$}ABD$ 选项":
                "**分析：**$ABD$ 选项",
            # 数学段内的 \textbf 是加粗符号，保持不动；正文里的照改
            "若 $\\gamma \\textbf { I } \\alpha = m$，则 \\textbf{分析：}正确":
                "若 $\\gamma \\textbf { I } \\alpha = m$，则 **分析：**正确",
            "\\textit{提示：}见 $\\textbf{a}$":
                "提示：见 $\\textbf{a}$",
            # 花括号内夹公式、或 OCR 丢右花括号
            "\\textbf{详解：①$k-5=0$时，$k=5$，原不等式可化为$5\\gt0$，成立；":
                "**详解：**①$k-5=0$时，$k=5$，原不等式可化为$5\\gt0$，成立；",
            "\\textbf{分析：$AB$选项正确。}":
                "**分析：$AB$选项正确。**",
            # 数学段外的 \text{文本} 退成纯文本；数学段内保持给 MathJax
            "正文 \\text{文本} 结尾": "正文 文本 结尾",
            "$\\text{文本}$ 与 \\text{甲}": "$\\text{文本}$ 与 甲",
        }
        for source, expected in cases.items():
            with self.subTest(text=source):
                out = question_text.normalize_question_notation(source)
                self.assertEqual(out["text"], expected)
                again = question_text.normalize_question_notation(expected)
                self.assertEqual(again["text"], expected)
                self.assertFalse(again["changed"])

    def test_clean_recognized_and_finalize_cover_textbf(self) -> None:
        source = "\\textbf{分析：}由题意可得。\n\n\\textbf{点睛：}本题考查集合。"
        cleaned = question_text.clean_recognized_text(source, "", "解析")["text"]
        self.assertNotIn("\\textbf", cleaned)
        self.assertTrue(cleaned.startswith("**分析：**"))
        document = {"stem": "已知 $x=1$", "type": "solution", "solution": source}
        question_text.finalize_answer_slots(document)
        self.assertNotIn("\\textbf", document["solution"])
        self.assertIn("**点睛：**", document["solution"])


if __name__ == "__main__":
    unittest.main()
