"""扫描卷文字 → Markdown + LaTeX（纯函数，无 IO）。

钉住五条：

- Unicode 数学字母折回 ASCII／LaTeX 命令（``𝐴`` → ``A``、``𝜋`` → ``\\pi``）；
- 公式包进 ``$...$``，中文正文原样；孤零零的数字不冒充公式；
- 集合花括号转义成 ``\\{ \\}``，上下标分组 ``x^{2}`` 原样保留；
- 题块文字能拆出题干、选项、答案与解析，题号只留在来源关系里；
- 抠不出题干就交空，绝不编。

运行：``.venv/Scripts/python.exe -m unittest tests.test_scan_text``
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.content import scan_text  # noqa: E402


class TextToLatexTest(unittest.TestCase):
    def test_01_unicode_math_letters_become_latex(self) -> None:
        """集合题：数学斜体字母折成 LaTeX，集合花括号转义，中文一个字不动。"""
        text = "已知集合 𝐴 = {𝑥 ∣ 𝑥 < 𝜋}，𝐵 = {𝑦 ∣ 𝑦 > 2}"
        self.assertEqual(
            scan_text.text_to_latex(text),
            r"已知集合 $A = \{x \mid x < \pi\}$，$B = \{y \mid y > 2\}$")

    def test_02_control_words_keep_a_word_boundary(self) -> None:
        """``\\forall`` 后面紧跟变量时不许粘成 ``\\forallm``。"""
        out = scan_text.text_to_latex("命题 𝑝 ∶ ∀𝑚 ⩾ 1, 𝑚^{3} > 𝑚")
        self.assertIn(r"\forall m \ge 1", out)
        self.assertIn("m^{3} > m", out)
        self.assertNotIn(r"\forallm", out)

    def test_03_script_groups_survive_set_braces_are_escaped(self) -> None:
        """扫描层补的 ``^{2}`` 原样保留；正文里的 ``{x}`` 当集合括号转义。"""
        out = scan_text.text_to_latex("𝑥^{2} 与 {𝑥}")
        self.assertIn("x^{2}", out)
        self.assertIn(r"\{x\}", out)
        self.assertNotIn(r"\^{", out)

    def test_04_minus_variants_join_one_math_run(self) -> None:
        """U+2212 减号也是公式字符，不该把一段公式拦腰截断。"""
        self.assertEqual(scan_text.text_to_latex("|𝑥 − 𝑦| ⩾ 2"),
                         r"$|x - y| \ge 2$")

    def test_05_lone_number_is_not_a_formula(self) -> None:
        """「共 8 小题」里的 8 是正文数字，不能包成公式。"""
        out = scan_text.text_to_latex("共 8 小题")
        self.assertEqual(out, "共 8 小题")
        self.assertNotIn("$8$", out)

    def test_06_sqrt_takes_letters_and_numbers(self) -> None:
        self.assertEqual(scan_text.text_to_latex("√2 + √𝑎"),
                         r"$\sqrt{2} + \sqrt{a}$")


class ParseScanTextTest(unittest.TestCase):
    def test_01_options_are_split_from_the_stem(self) -> None:
        parsed = scan_text.parse_scan_text(
            "1. 已知集合 A\nA. 甲\nB. 乙\nC. 丙\nD. 丁")
        self.assertEqual(parsed["stem"], "已知集合 A")
        self.assertEqual([item["key"] for item in parsed["options"]],
                         ["A", "B", "C", "D"])
        self.assertEqual(parsed["options"][0]["content"], "甲")

    def test_02_answer_and_solution_are_extracted(self) -> None:
        parsed = scan_text.parse_scan_text(
            "1. 求 x 的值。\n答案：2\n解析：移项即可")
        self.assertEqual(parsed["answer"], "2")
        self.assertEqual(parsed["solution"], "移项即可")
        self.assertEqual(parsed["stem"], "求 x 的值。")

    def test_03_section_heading_at_the_tail_is_cut(self) -> None:
        """题块尾巴常粘着下一大节说明，切题时一并去掉。"""
        parsed = scan_text.parse_scan_text(
            "1. 第一题\n二、多选题：本题共 3 小题")
        self.assertEqual(parsed["stem"], "第一题")

    def test_04_empty_text_stays_empty(self) -> None:
        parsed = scan_text.parse_scan_text("   \n ")
        self.assertEqual(parsed["stem"], "")
        self.assertEqual(parsed["options"], [])
        self.assertEqual(parsed["answer"], "")

    def test_05_existing_answer_bracket_stays_single(self) -> None:
        """原卷题干自带作答括号（全角/半角）时，题干里只能留一个空括号。"""
        for stem in ("下列各数中最大的是（ ）", "下列各数中最大的是()",
                     "下列各数中最大的是（　）"):
            parsed = scan_text.parse_scan_text(stem + "\nA. 1\nB. 2")
            self.assertEqual(parsed["stem"].count("（") + parsed["stem"].count("("), 1,
                             stem)

    def test_06_duplicated_answer_brackets_are_collapsed(self) -> None:
        """旧路径写出的「（ ）（  ）」并成一个，不再多留一截。"""
        parsed = scan_text.parse_scan_text(
            "求函数的最大值（ ）（  ）\nA. 1\nB. 2")
        self.assertEqual(parsed["stem"], "求函数的最大值（ ）")

    def test_07_speed_table_and_compact_answers_are_read(self) -> None:
        """答案区的速查表与紧凑行按本块题号取答案，题干不再冒充答案。"""
        self.assertEqual(scan_text.parse_scan_text("1-5 ACDBA", "3")["answer"], "D")
        self.assertEqual(
            scan_text.parse_scan_text("13.充要条件 14.-1 15.2", "14")["answer"],
            "$-1$")

    def test_08_summary_answer_is_kept_with_review(self) -> None:
        parsed = scan_text.parse_scan_text(
            "17. (1)由题意得 x=1；(2)由题意得 y=2", "17")
        self.assertIn("(1)", parsed["answer"])
        self.assertIn("摘要行", parsed["answer_review"])

    def test_09_special_answer_stays_empty_with_review(self) -> None:
        parsed = scan_text.parse_scan_text("19.略", "19")
        self.assertEqual(parsed["answer"], "")
        self.assertIn("略", parsed["answer_review"])

    def test_10_solution_closer_fills_an_empty_answer(self) -> None:
        parsed = scan_text.parse_scan_text(
            "2. 求 $y$ 的值\n【详解】移项得 $y=3$，故答案为 3", "2")
        self.assertEqual(parsed["answer"], "3")
        self.assertEqual(parsed["answer_review"], "")

    def test_11_explicit_answer_wins_over_conflicting_closer(self) -> None:
        parsed = scan_text.parse_scan_text(
            "5. 判断\n【答案】A\n【详解】由题意得，故选：B.", "5")
        self.assertEqual(parsed["answer"], "A")
        self.assertIn("不一致", parsed["answer_review"])

    def test_12_stripped_label_still_finds_its_compact_answer(self) -> None:
        """剥题号把答案页首行「12. 1」拆断后，仍按原卷原文取回第 12 题答案。"""
        parsed = scan_text.parse_scan_text("12. 1\n13. 3\n14. 3", "12")
        self.assertEqual(parsed["answer"], "1")
        # 题干行「12. 已知函数…」不是答案：认不出就留空，也不谎报答案区。
        stem = scan_text.parse_scan_text("12. 已知函数 $f(x)=x$", "12")
        self.assertEqual(stem["answer"], "")
        self.assertEqual(stem["answer_review"], "")


if __name__ == "__main__":
    unittest.main()
