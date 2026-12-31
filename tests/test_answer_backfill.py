"""答案区解析与落地（2.27.10 起；本地扫描兜底已取消）：速查表/逐题块解析、只填空、拆题尾。

扫描路答案页的本地规则回填兜底已取消，答案页一律走 AI 整页识别；本文件保留仍被
MinerU 整卷路与文字/Word 拆题路使用的解析、落地与拆题测试。
全用纯函数与假 items：不连云端、不碰真实 ``data/``。
运行：``.venv/Scripts/python.exe -m unittest tests.test_answer_backfill``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import unittest

from app.core.content import question_parser
from app.core.ingest.intake import solutions
from app.core.ingest.intake import text as intake_text
from app.core.ingest.recognize import mineru_whole


class QuickTableTest(unittest.TestCase):
    """速查表：范围式、单题式、填空式、括号备注、噪声与止读边界。"""

    def test_range_form_expands_letters(self) -> None:
        entries = solutions.parse("1-4BBDA5-8 DCCA(8 题 AB 均给分)", detailed=False)
        self.assertEqual([entries[no].answer for no in range(1, 9)],
                         list("BBDADCCA"))

    def test_single_form_reads_three_choices(self) -> None:
        entries = solutions.parse("9 ABC 10 ABD 11 AD", detailed=False)
        self.assertEqual(entries[9].answer, "ABC")
        self.assertEqual(entries[10].answer, "ABD")
        self.assertEqual(entries[11].answer, "AD")

    def test_fill_form_reads_text_answers(self) -> None:
        entries = solutions.parse("12、1 13、3√2", detailed=False)
        self.assertEqual(entries[12].answer, "1")
        self.assertEqual(entries[13].answer, "3√2")

    def test_empty_fill_marks_missing_number(self) -> None:
        entries = solutions.parse("14、", detailed=False)
        self.assertIn(14, entries)
        self.assertEqual(entries[14].answer, "")

    def test_parenthetical_note_is_not_an_answer(self) -> None:
        self.assertEqual(solutions.parse("(8 题 AB 均给分)", detailed=False), {})

    def test_144_noise_is_not_swallowed(self) -> None:
        self.assertEqual(solutions.parse("144", detailed=False), {})

    def test_full_width_range_is_read(self) -> None:
        entries = solutions.parse("１－４　ＢＢＤＡ", detailed=False)
        self.assertEqual([entries[no].answer for no in range(1, 5)], list("BBDA"))

    def test_stops_at_analysis_marker(self) -> None:
        entries = solutions.parse("1-4 BBDA\n【分析】15、x\n9 ABC", detailed=False)
        self.assertEqual([entries[no].answer for no in range(1, 5)], list("BBDA"))
        self.assertNotIn(15, entries)
        self.assertNotIn(9, entries)

    def test_stops_at_solution_section(self) -> None:
        text = "12、1 13、3√2\n14、\n四、解答题\n15、b"
        entries = solutions.parse(text, detailed=False)
        self.assertEqual(entries[13].answer, "3√2")
        self.assertIn(14, entries)
        self.assertEqual(entries[14].answer, "")
        self.assertNotIn(15, entries)

    def test_number_answer_table_pair(self) -> None:
        text = "题号 1 2 3 4 5 6 7 8 12\n\n答案 B B B D D D A D"
        entries = solutions.parse(text, detailed=False)
        self.assertEqual([entries[no].answer for no in range(1, 9)],
                         list("BBB DDD AD".replace(" ", "")))
        self.assertEqual(entries[12].answer, "")


class DetailedBlockTest(unittest.TestCase):
    """逐题块：四标记切分、无标记留空、重复块头、多选前缀、快照让位【答案】。"""

    def test_four_markers_are_split_and_stripped(self) -> None:
        text = ("1．（5 分）题干\n【答案】A\n【分析】分析内容\n"
                "【解答】解答内容\n【点评】点评内容")
        entry = solutions.parse(text)[1]
        self.assertEqual(entry.answer, "A")
        self.assertIn("分析内容", entry.solution)
        self.assertIn("解答内容", entry.solution)
        self.assertIn("点评内容", entry.solution)
        for marker in ("【答案】", "【分析】", "【解答】", "【点评】"):
            self.assertNotIn(marker, entry.solution)

    def test_block_without_markers_has_no_solution(self) -> None:
        entry = solutions.parse("1．只有题干")[1]
        # 速查表先扫：单行「1．文字」按填空答案收（answer_only），不会冒充解析。
        self.assertEqual(entry.answer, "只有题干")
        self.assertEqual(entry.solution, "")

    def test_fraction_fragment_stays_inside_its_question(self) -> None:
        text = ("1．题干甲\n【分析】第一段\n6、\n【解答】第二段\n"
                "2．题干乙\n【分析】第三段")
        entries = solutions.parse(text)
        self.assertIn("第一段", entries[1].solution)
        self.assertIn("第二段", entries[1].solution)
        self.assertEqual(entries[2].solution, "第三段")

    def test_multiselect_prefix_is_a_block_head(self) -> None:
        entry = solutions.parse("（多选）9．（5 分）题干\n【答案】BCD\n【分析】x")[9]
        self.assertEqual(entry.answer, "BCD")

    def test_numbered_answer_head_blocks_are_parsed(self) -> None:
        """B-225：学科网/PDF 答案页「【N 题答案】」+ 下一行【答案】须按题号归位。"""
        text = (
            "【1 题答案】\n【答案】B\n"
            "【2 题答案】\n【答案】C\n"
            "二、多选题\n"
            "【3 题答案】\n【答案】AB\n"
            "【4 题答案】\n【解析】因为 x=1\n【答案】D\n"
            "四、解答题\n"
            "【5 题答案】\n【答案】（1）过程一\n（2）过程二. 【6 题答案】\n"
            "【答案】证明见解析\n")
        entries = solutions.parse(text)
        self.assertEqual(entries[1].answer, "B")
        self.assertEqual(entries[2].answer, "C")
        self.assertEqual(entries[3].answer, "AB")
        self.assertEqual(entries[4].answer, "D")
        self.assertIn("因为 x=1", entries[4].solution)
        self.assertIn("过程一", entries[5].answer)
        self.assertIn("过程二", entries[5].answer)
        self.assertEqual(entries[6].answer, "证明见解析")

    def test_block_answer_beats_quick_table_with_conflict(self) -> None:
        conflicts: list[str] = []
        text = "1-4 ABBA\n1．（5 分）题干\n【答案】C\n【分析】x"
        entries = solutions.parse(text, conflicts=conflicts)
        self.assertEqual(entries[1].answer, "C")
        self.assertTrue(any("不一致" in note for note in conflicts))

    def test_analysis_section_restarts_numbering_from_one(self) -> None:
        """B-005 答案册：速查表之后「【解析】」从 1 重排逐题详解，须盖过速查表块。"""
        text = ("1. A\n2. B\n22. 解：略\n【解析】\n"
                "1. 【分析】第一题分析\n【解答】过程一\n"
                "2. 【分析】第二题分析\n【解答】过程二\n")
        entries = solutions.parse(text)
        self.assertEqual(entries[1].answer, "A")
        self.assertIn("过程一", entries[1].solution)
        self.assertIn("过程二", entries[2].solution)
        self.assertNotIn("第一题分析", entries[22].solution)

    def test_analysis_block_without_markers_is_a_solution(self) -> None:
        text = ("1. A\n22. 解：略\n【解析】\n"
                "1. 【分析】第一题\n2. 本题考查第二题，分两种情况.\n(1)过程\n")
        entries = solutions.parse(text)
        self.assertIn("本题考查第二题", entries[2].solution)
        self.assertEqual(entries[2].kind, "solution")

    def test_section_heading_is_not_a_new_question(self) -> None:
        text = ("1．题干甲\n【分析】第一段\n二．多选题：本题共 3 小题\n"
                "2．题干乙\n【答案】B")
        entries = solutions.parse(text)
        self.assertIn(1, entries)
        self.assertEqual(entries[2].answer, "B")

    def test_decimal_line_is_not_a_block_head(self) -> None:
        """B-009：解析里的「1.25×1013」「0.1」不是题号，不许凭空多出 0/1 题。"""
        text = "0.1\n1.25×1013\n1. 题干\n【答案】A\n【分析】x"
        entries = solutions.parse(text)
        self.assertNotIn(0, entries)
        self.assertEqual(entries[1].answer, "A")
        self.assertEqual(entries[1].solution, "x")

    def test_missing_head_is_claimed_by_first_marker(self) -> None:
        """B-009 第 1 题：题号被 OCR 吞掉，首个【答案】按上一号 +1 认领无主题干。"""
        text = ("一、单项选择题（本题共8小题）\n"
                "的定义域和值域相同的是（)\n【答案】D\n【解析】第一题解析\n"
                "2. 题干乙\n【答案】A\n【解析】第二题解析")
        entries = solutions.parse(text)
        self.assertEqual(entries[1].answer, "D")
        self.assertIn("第一题解析", entries[1].solution)
        self.assertEqual(entries[2].answer, "A")
        self.assertNotIn(0, entries)


class ChineseBetweenDisplaysTest(unittest.TestCase):
    """公式之间的中文必须原样保留（B-007 第 6 题）：只守解析链路不吞字。

    该题 MinerU 原文本身缺了「当且仅当 … 时取等号」，本用例喂的是**补全后**
    的同形文本，确认 ``solutions.parse`` → ``apply_entry`` → ``math_wrap``
    这一路不会把夹在两个公式之间的中文洗掉，也不会把句中的 ``$a = b$``
    改写成单独的 ``$$a = b$$`` 行间块。
    """

    def test_chinese_between_two_display_blocks_is_kept(self) -> None:
        body = (
            "6. 已知 $a, b$ 均为正实数，若 $M = a^{3} + b^{3}, N = a^{2}b + ab^{2}$ ，则（）\n"
            "A. $M < N$ B. $M \\leq N$ C. $M > N$ D. $M \\geq N$\n\n"
            "【解析】\n\n"
            "【分析】根据给定条件，作差比较大小.\n\n"
            "【详解】由 a, b 均为正实数， $M = a^{3} + b^{3}, N = a^{2}b + ab^{2}$ ,\n\n"
            "得 $M - N = a^3 +b^3 -a^2 b - ab^2 = a^2 (a - b) - b^2 (a - b)"
            " = (a - b)(a^2 -b^2)$\n\n"
            "$$\n= (a - b) ^ {2} (a + b) \\geq 0\n$$\n\n"
            "当且仅当 $a = b$ 时取等号，\n\n"
            "所以 $M \\geq N$\n\n故选：D\n"
        )
        entry = solutions.parse(body, detailed=True)[6]
        self.assertIn("当且仅当", entry.solution)
        self.assertIn("时取等号", entry.solution)

        document = {"stem": "题干", "type": "single_choice",
                    "options": [{"key": key, "content": key} for key in "ABCD"]}
        warnings: list[str] = []
        intake_text.apply_entry(document, entry, warnings)
        solution = document["solution"]
        self.assertIn("当且仅当", solution)
        self.assertIn("时取等号", solution)
        self.assertIn("$a = b$", solution)
        self.assertNotIn("$$a = b$$", solution)
        # 块级 $$ 统一收敛为行内 $，不再外露双美元定界符。
        self.assertNotIn("$$", solution)
        self.assertIn("(a - b) ^ {2} (a + b)", solution)


class ApplyEntryTest(unittest.TestCase):
    """apply_entry：只填空、冲突不覆盖、解答题不写答案、解析不覆盖。"""

    @staticmethod
    def _choice(*keys: str) -> dict:
        return {"stem": "题干", "type": "single_choice",
                "options": [{"key": key, "content": key.lower()} for key in keys]}

    def test_single_choice_with_two_letters_is_not_silently_retyped(self) -> None:
        document = self._choice("A", "B", "C", "D")
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(1, "AC"), warnings)
        self.assertEqual(document["type"], "single_choice")
        self.assertNotIn("answer", document)
        self.assertTrue(any("单选题答案必须恰好 1 个" in note for note in warnings))
        self.assertTrue(any("未写入" in note for note in warnings))

    def test_multiple_choice_with_one_letter_is_rejected(self) -> None:
        document = dict(self._choice("A", "B", "C", "D"), type="multiple_choice")
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(1, "B"), warnings)
        self.assertEqual(document["type"], "multiple_choice")
        self.assertNotIn("answer", document)
        self.assertTrue(any("2–8 个" in note for note in warnings))

    def test_multiple_choice_with_two_letters_is_accepted(self) -> None:
        document = dict(self._choice("A", "B", "C", "D"), type="multiple_choice")
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(1, "AC"), warnings)
        self.assertEqual(document["answer"]["final"], "AC")
        self.assertEqual(warnings, [])

    def test_single_choice_with_one_letter_is_accepted(self) -> None:
        document = self._choice("A", "B", "C", "D")
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(1, "B"), warnings)
        self.assertEqual(document["answer"]["final"], "B")
        self.assertEqual(warnings, [])

    def test_existing_answer_is_not_overwritten(self) -> None:
        document = self._choice("A", "B")
        document["answer"] = {"kind": "choice", "choice_keys": ["A"], "final": "A"}
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(1, "B"), warnings)
        self.assertEqual(document["answer"]["final"], "A")
        self.assertTrue(any("不一致" in note for note in warnings))

    def test_fill_blank_answer_is_written_as_text(self) -> None:
        document = {"stem": "题干", "type": "fill_blank"}
        intake_text.apply_entry(document, solutions.AnswerEntry(12, "3√2"), [])
        self.assertEqual(document["answer"], {"kind": "text", "content": "3√2",
                                             "final": "3√2"})

    def test_retyped_fill_blank_restem_cleans_the_slot(self) -> None:
        document = {"stem": "方程 $x^2=4$ 的解是 \\_\\_\\_\\_.", "type": "solution"}
        intake_text.apply_entry(document, solutions.AnswerEntry(
            3, "x=2", kind="fill", from_section=True), [])
        self.assertEqual(document["type"], "fill_blank")
        self.assertEqual(document["stem"], "方程 $x^2=4$ 的解是 \\fillin.")
        self.assertEqual(question_parser.count_blanks(document["stem"]), 1)

    def test_retyped_fill_blank_without_slot_warns(self) -> None:
        document = {"stem": "题干没有空位", "type": "solution"}
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(
            4, "2", kind="fill", from_section=True), warnings)
        self.assertEqual(document["type"], "fill_blank")
        self.assertTrue(any("没有可识别的空位" in note for note in warnings), warnings)

    def test_speed_table_fill_does_not_retype_solution(self) -> None:
        """速查表没有分节信息，不能把解答题改判成填空题。"""
        document = {"stem": "解答题", "type": "solution"}
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(4, "x", kind="fill"),
                                warnings)
        self.assertEqual(document["type"], "solution")
        self.assertNotIn("answer", document)
        self.assertTrue(any("解答题" in note and "未回填" in note for note in warnings),
                        warnings)

    def test_detailed_solution_answer_is_written(self) -> None:
        """详细解析卷的解答题：短答案写 text，解析另落 solution。"""
        body = ("四、解答题：本大题共 6 小题\n"
                "4．【答案】(1) x=2；(2) 证明见解析\n【解析】由题设可得结论。")
        entry = solutions.parse(body, detailed=True)[4]
        self.assertEqual(entry.kind, "solution")
        self.assertTrue(entry.from_section)
        document = {"stem": "解答题", "type": "solution"}
        intake_text.apply_entry(document, entry, [])
        self.assertEqual(document["answer"], {"kind": "text",
                                             "content": "(1) $x=2$；(2) 证明见解析",
                                             "final": "(1) $x=2$；(2) 证明见解析"})
        self.assertIn("由题设可得结论", document["solution"])

    def test_solution_answer_is_not_written(self) -> None:
        document = {"stem": "解答题", "type": "solution"}
        intake_text.apply_entry(document, solutions.AnswerEntry(15, "x=2"), [])
        self.assertNotIn("answer", document)

    def test_unmatched_letter_leaves_answer_empty(self) -> None:
        document = self._choice("A", "B")
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(1, "Z"), warnings)
        self.assertNotIn("answer", document)
        self.assertTrue(any("对不上选项" in note for note in warnings))

    def test_solution_only_fills_when_empty(self) -> None:
        document = {"stem": "题干", "type": "solution", "solution": "旧解析"}
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(1, "", "新解析"), warnings)
        self.assertEqual(document["solution"], "旧解析")
        self.assertTrue(any("解析" in note and "不一致" in note for note in warnings))
        empty = {"stem": "题干", "type": "solution"}
        intake_text.apply_entry(empty, solutions.AnswerEntry(2, "", "新解析"), [])
        self.assertEqual(empty["solution"], "新解析")


class BuildDocumentsTest(unittest.TestCase):
    """build_documents：题面与附录劈开、只生成题面份数、exam-zh 分支不动。"""

    QUESTION_TEXT = ("1. 第一题\nA. 1\nB. 2\n"
                     "2. 第二题\nA. 3\nB. 4\n"
                     "3. 第三题填 ____ 的值\n")

    def test_three_questions_with_appendix_stay_three(self) -> None:
        text = self.QUESTION_TEXT + "参考答案与试题解析\n1-2 AB\n3、7\n"
        documents, _warnings = intake_text.build_documents(text)
        self.assertEqual(len(documents), 3)
        self.assertEqual([doc["source"]["question_no"] for doc in documents],
                         ["1", "2", "3"])
        self.assertEqual(documents[0]["answer"]["final"], "A")
        self.assertEqual(documents[1]["answer"]["final"], "B")
        self.assertEqual(documents[2]["answer"]["content"], "7")

    def test_multiselect_prefix_keeps_numbering(self) -> None:
        text = ("1. 甲\nA. 1\nB. 2\n（多选）2. 乙\nA. 3\nB. 4\n"
                "3. 丙\nA. 5\nB. 6\n")
        documents, _warnings = intake_text.build_documents(text)
        self.assertEqual([doc["source"]["question_no"] for doc in documents],
                         ["1", "2", "3"])

    def test_exam_zh_branch_still_builds(self) -> None:
        text = ("\\begin{question}已知 $x$\n\\begin{choices}\\item 1\\item 2"
                "\\end{choices}\\end{question}\n"
                "\\begin{solution}分析内容\\end{solution}")
        documents, _warnings = intake_text.build_documents(text)
        self.assertEqual(len(documents), 1)
        self.assertIn("已知", documents[0]["stem"])

    def test_answer_number_absent_from_body_warns(self) -> None:
        text = self.QUESTION_TEXT + "参考答案与试题解析\n1-3 ABC\n4、9\n"
        _documents, warnings = intake_text.build_documents(text)
        self.assertTrue(any("第 4 题" in note and "没有对应题目" in note
                            for note in warnings))


class HtmlTableSolutionTest(unittest.TestCase):
    """B-232 第 18 题回归：HTML 表格解析先转 tabular 再过清洗/门禁，不能丢解析。"""

    def test_html_table_solution_is_kept_as_tabular(self) -> None:
        document = {"type": "solution", "stem": "题干", "answer": None, "solution": ""}
        table = ("<table><tr><td>X</td><td>0</td><td>1</td></tr>"
                 "<tr><td>P</td><td> $\\frac{1}{2}$ </td><td> $\\frac{1}{2}$ </td></tr></table>")
        entry = solutions.AnswerEntry(
            18, "见解析", "所以分布列为：\n\n" + table + "\n\n所以 $E(X)=1$。", "solution", True)
        warnings: list[str] = []
        intake_text.apply_entry(document, entry, warnings)
        solution = str(document.get("solution") or "")
        self.assertIn("\\begin{tabular}", solution, warnings)
        self.assertIn("\\end{tabular}", solution)
        self.assertNotIn("<table", solution)
        self.assertFalse(any("未回填" in note for note in warnings), warnings)

class SplitWithTailTest(unittest.TestCase):
    """split_with_tail：tail 完整，blocks 与旧 split_markdown 逐字节一致。"""

    def test_tail_is_complete_and_blocks_unchanged(self) -> None:
        markdown = "1. 甲\n2. 乙\n## 参考答案\n1-2 AB\n3、7\n"
        blocks, tail = mineru_whole.split_with_tail(markdown)
        self.assertEqual(blocks, mineru_whole.split_markdown(markdown))
        self.assertEqual([number for number, _body in blocks], [1, 2])
        self.assertTrue(tail.startswith("## 参考答案"))
        self.assertIn("1-2 AB", tail)
        self.assertIn("3、7", tail)


if __name__ == "__main__":
    unittest.main()
