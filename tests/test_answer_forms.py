"""答案四形态与解析收口句（判据 22 / 31）：纯函数，无 IO。

运行：``.venv/Scripts/python.exe -m unittest tests.test_answer_forms``

钉住：

- 速查表 ``1-5 ACDBA`` 与紧凑行 ``1.A2.B3.D`` 按题号取字母；
- 紧凑填空 ``13.充要条件 14.-1`` 按题号切分；
- 摘要行 ``17. (1)…；(2)…`` 只认形状很硬的单行，并标请老师核对；
- ``略``/乱码留空并给待核原因，绝不拿它当答案；
- 解析收口句（故答案为/故选/综上/因此）只在答案空时摘；
- 显式答案与收口句矛盾时以显式答案为准，只标待核；
- 题块开头粘着上一题尾巴时，按本块题号切开，不串答案。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.content import answer_forms  # noqa: E402


class AnswerKeyFormsTest(unittest.TestCase):
    def test_01_range_table_picks_the_letter(self) -> None:
        answer, review, found = answer_forms.extract_key("1-5 ACDBA", "", "3")
        self.assertEqual((answer, review, found), ("D", "", True))

    def test_02_next_range_on_the_same_line_is_cut(self) -> None:
        answer, review, found = answer_forms.extract_key(
            "1-5 ACDBA 6-10 BCADA", "", "3")
        self.assertEqual((answer, review, found), ("D", "", True))

    def test_03_range_table_too_few_letters_is_pending(self) -> None:
        answer, review, found = answer_forms.extract_key("1-5 AC", "", "3")
        self.assertEqual(answer, "")
        self.assertTrue(found)
        self.assertIn("对不上", review)

    def test_04_compact_choice_line(self) -> None:
        answer, review, found = answer_forms.extract_key(
            "1.A2.B3.D4.C5.B", "", "2")
        self.assertEqual((answer, review, found), ("B", "", True))

    def test_05_compact_fill_line(self) -> None:
        answer, review, found = answer_forms.extract_key(
            "13.充要条件 14.-1 15.2", "", "14")
        self.assertEqual((answer, review, found), ("-1", "", True))

    def test_06_summary_line_is_marked_for_review(self) -> None:
        answer, review, found = answer_forms.extract_key(
            "17. (1)由题意得 x=1；(2)由题意得 y=2", "", "17")
        self.assertEqual(answer, "(1)由题意得 x=1；(2)由题意得 y=2")
        self.assertIn("摘要行", review)
        self.assertTrue(found)

    def test_07_special_answer_stays_empty(self) -> None:
        for raw in ("19.略", "20.见解析"):
            answer, review, found = answer_forms.extract_key(
                raw, raw, raw.split(".")[0])
            self.assertEqual(answer, "", raw)
            self.assertIn("略", review)
            self.assertTrue(found)

    def test_08_garbled_answer_stays_empty(self) -> None:
        value, review = answer_forms.answer_value("□", "", "8")
        self.assertEqual(value, "")
        self.assertIn("缺字", review)


class SolutionCloserTest(unittest.TestCase):
    def test_01_因此_答案为(self) -> None:
        self.assertEqual(
            answer_forms.from_solution("由题意得 $y=3$，故答案为 3", "2")[0], "3")

    def test_02_故选(self) -> None:
        self.assertEqual(
            answer_forms.from_solution("由 $x=1$，故选：B.", "3")[0], "B")

    def test_03_综上_colon(self) -> None:
        self.assertEqual(
            answer_forms.from_solution("当 $a>0$ 时 $x=1$；当 $a<0$ 时 $x=2$，综上：x=1 或 x=2",
                                       "4")[0],
            "x=1 或 x=2")

    def test_04_no_closer_stays_empty(self) -> None:
        self.assertEqual(answer_forms.from_solution("把 $x$ 移项即可。", "5")[0], "")

    def test_05_conflicting_closers_stay_empty(self) -> None:
        value, review = answer_forms.from_solution(
            "先得 $x=1$，故答案为 1；又 $x=2$，故答案为 2", "6")
        self.assertEqual(value, "")
        self.assertIn("收口句", review)

    def test_06_explicit_answer_wins_and_flags_conflict(self) -> None:
        value, review = answer_forms.answer_value("A", "故选：B.", "7")
        self.assertEqual(value, "A")
        self.assertIn("不一致", review)

    def test_07_previous_question_tail_is_cut(self) -> None:
        solution = "故选：B. 4.【详解】由题意得 $x=1$，故选：A"
        self.assertEqual(answer_forms.from_solution(solution, "4")[0], "A")


if __name__ == "__main__":
    unittest.main()
