"""答案区整本回填（2.27.10）：速查表/逐题块解析、只填空、扫描路回填。

全用纯函数与假 items：不连云端、不碰真实 ``data/``；池子读写一律 mock。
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
from unittest import mock

from app.core.content import question_parser
from app.core.ingest import answer_backfill
from app.core.ingest import route as ingest_route
from app.core.ingest.intake import solutions
from app.core.ingest.intake import text as intake_text
from app.core.ingest.recognize import mineru_whole
from app.core.pending import service as pending_service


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
        self.assertEqual(entry.answer, "")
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

    def test_block_answer_beats_quick_table_with_conflict(self) -> None:
        conflicts: list[str] = []
        text = "1-4 ABBA\n1．（5 分）题干\n【答案】C\n【分析】x"
        entries = solutions.parse(text, conflicts=conflicts)
        self.assertEqual(entries[1].answer, "C")
        self.assertTrue(any("不一致" in note for note in conflicts))

    def test_section_heading_is_not_a_new_question(self) -> None:
        text = ("1．题干甲\n【分析】第一段\n二．多选题：本题共 3 小题\n"
                "2．题干乙\n【答案】B")
        entries = solutions.parse(text)
        self.assertIn(1, entries)
        self.assertEqual(entries[2].answer, "B")


class ApplyEntryTest(unittest.TestCase):
    """apply_entry：只填空、冲突不覆盖、解答题不写答案、解析不覆盖。"""

    @staticmethod
    def _choice(*keys: str) -> dict:
        return {"stem": "题干", "type": "single_choice",
                "options": [{"key": key, "content": key.lower()} for key in keys]}

    def test_fills_empty_choice_and_marks_multiple(self) -> None:
        document = self._choice("A", "B", "C", "D")
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(1, "AC"), warnings)
        self.assertEqual(document["type"], "multiple_choice")
        self.assertEqual(document["answer"]["choice_keys"], ["A", "C"])
        self.assertEqual(document["answer"]["final"], "AC")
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
        intake_text.apply_entry(document, solutions.AnswerEntry(3, "x=2", kind="fill"), [])
        self.assertEqual(document["type"], "fill_blank")
        self.assertEqual(document["stem"], "方程 $x^2=4$ 的解是 \\fillin.")
        self.assertEqual(question_parser.count_blanks(document["stem"]), 1)

    def test_retyped_fill_blank_without_slot_warns(self) -> None:
        document = {"stem": "题干没有空位", "type": "solution"}
        warnings: list[str] = []
        intake_text.apply_entry(document, solutions.AnswerEntry(4, "2", kind="fill"), warnings)
        self.assertEqual(document["type"], "fill_blank")
        self.assertTrue(any("没有可识别的空位" in note for note in warnings), warnings)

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


def _item(number: int, doc_type: str = "single_choice", page_no: int = 1,
          pending_id: str | None = None) -> dict:
    document = {"stem": "题干 %d" % number, "type": doc_type,
                "source": {"question_no": str(number)}}
    if doc_type == "single_choice":
        document["options"] = [{"key": key, "content": key.lower()}
                               for key in ("A", "B", "C", "D")]
    return {"id": pending_id or "p%d" % number, "page_no": page_no,
            "origin": "ingest.auto_split", "question": document}


class ScanBackfillTest(unittest.TestCase):
    """扫描切图路：选择/填空回填，解答题只提示，无答案不写，不碰真实库。"""

    def _run(self, items: list[dict], layout: dict | None) -> tuple[dict, list[dict]]:
        route: dict = {}
        saved: list[dict] = []

        def fake_save(batch, *, batch_id=None, origin="", **_kwargs):
            saved.append({"batch": batch, "origin": origin})
            return {"saved_ids": [entry["pending_id"] for entry in batch]}

        with mock.patch.object(answer_backfill.service, "list_batch_questions",
                               return_value={"items": items}), \
                mock.patch.object(answer_backfill.service, "save_draft",
                                  side_effect=fake_save):
            answer_backfill.backfill("B-001", items, layout, route)
        return route, saved

    def test_choice_and_fill_backfilled_solution_question_warned(self) -> None:
        items = [_item(1), _item(2), _item(3, "fill_blank"), _item(4, "solution")]
        layout = {"lines_by_page": {1: ["1. 题干"], 2: ["1-2 AD", "3、5", "4、x"]}}
        route, saved = self._run(items, layout)
        self.assertEqual(items[0]["question"]["answer"]["final"], "A")
        self.assertEqual(items[1]["question"]["answer"]["final"], "D")
        self.assertEqual(items[2]["question"]["answer"]["content"], "5")
        self.assertNotIn("answer", items[3]["question"])
        self.assertEqual([entry["pending_id"] for entry in saved[0]["batch"]],
                         ["p1", "p2", "p3"])
        self.assertEqual(saved[0]["origin"], "ingest.auto_split")
        reasons = [entry["reason"] for entry in route["failures"]]
        self.assertTrue(any("补 3 题" in reason for reason in reasons))
        self.assertTrue(any("解答题" in reason for reason in reasons))
        self.assertTrue(all(entry["step"] == answer_backfill.BACKFILL_STEP
                            and entry["severity"] == "warn"
                            for entry in route["failures"]))

    def test_missing_answer_is_warned_not_written(self) -> None:
        items = [_item(5)]
        layout = {"lines_by_page": {1: ["1-4 ABBA"], 2: ["1-4 ABBA"]}}
        items[0]["page_no"] = 1
        route, saved = self._run(items, layout)
        self.assertNotIn("answer", items[0]["question"])
        self.assertEqual(saved, [])
        self.assertTrue(any("未覆盖第 5 题" in entry["reason"]
                            for entry in route["failures"]))

    def test_no_answer_page_is_noop(self) -> None:
        items = [_item(1)]
        layout = {"lines_by_page": {1: ["1-4 ABBA"]}}
        route, saved = self._run(items, layout)
        self.assertEqual(saved, [])
        self.assertEqual(route.get("failures") or [], [])

    def test_unreadable_quick_table_warns_but_writes_nothing(self) -> None:
        items = [_item(1)]
        layout = {"lines_by_page": {1: ["题干"], 2: ["144"]}}
        route, saved = self._run(items, layout)
        self.assertEqual(saved, [])
        self.assertTrue(any("未认出速查表" in entry["reason"]
                            for entry in route["failures"]))

    def test_layout_none_is_noop(self) -> None:
        route: dict = {}
        answer_backfill.backfill("B-001", [_item(1)], None, route)
        self.assertEqual(route, {})


class FillScanBatchGateTest(unittest.IsolatedAsyncioTestCase):
    """2.27.11：PDF 一律扫描路，版面有答案区就必回填一次。"""

    async def test_scan_fill_backfills_once(self) -> None:
        items = [_item(1)]
        layout = {"lines_by_page": {1: ["1-4 ABBA"]}}
        filled = {"note": "识别完成", "done": True}
        backfill_mock = mock.MagicMock()
        with mock.patch.object(pending_service, "list_batch_questions",
                               return_value={"items": items}), \
                mock.patch.object(ingest_route.recognize_router, "fill_batch",
                                  mock.AsyncMock(return_value=filled)), \
                mock.patch.object(answer_backfill, "backfill", backfill_mock):
            await ingest_route.fill_scan_batch("B-001", layout=layout)
        self.assertEqual(len(backfill_mock.call_args_list), 1)
        self.assertEqual(backfill_mock.call_args_list[0].args,
                         ("B-001", items, layout, filled))


if __name__ == "__main__":
    unittest.main()
