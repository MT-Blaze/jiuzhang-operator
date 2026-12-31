"""拆题回填精准性：来源完整性复核 + 被拒题号定向重试（假模型，不出网）。"""
from __future__ import annotations

try:
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from app.core.ingest.recognize import ai_backfill, source_integrity
from app.core.ingest.recognize.ai_backfill_validate import validate_record

CATALOG = {
    "modules": [{"code": "set_logic", "name": "集合与常用逻辑用语"}],
    "knowledge_points": [],
    "difficulties": [],
    "question_types": [],
}
PAPER = """一、选择题
1. 已知集合 A={1,2}，则（  ）
A. 1
B. 2
C. 3
D. 4
2. 下列说法正确的是（  ）
A. 甲
B. 乙
C. 丙
D. 丁
"""


STEMS = {1: "已知集合 A={1,2}，则（ ）", 2: "下列说法正确的是（ ）"}


def _record(no: int, options: list[str]) -> dict:
    return {
        "question_no": no, "type": "single_choice", "stem": STEMS[no],
        "options": [{"key": chr(65 + i), "content": text} for i, text in enumerate(options)],
        "answer": "A", "answer_keys": ["A"], "solution": "", "difficulty": "L1",
        "module_code": "set_logic",
    }


class IntegrityTest(unittest.TestCase):
    def test_option_and_subpart_gaps_are_hard_problems(self) -> None:
        block = "1. 已知函数（ ）\nA．1\nB．2\nC．3\nD．4"
        problems, _ = source_integrity.review(
            {"type": "single_choice", "stem": "已知函数（ ）",
             "options": [{"key": "A", "content": "1"}, {"key": "B", "content": "2"}]},
            1, block)
        self.assertTrue(any("选项不完整" in item for item in problems))
        problems2, _ = source_integrity.review(
            {"type": "solution", "stem": "已知函数求值", "options": []},
            1, "1. 已知函数(1)求值(2)求导")
        self.assertTrue(any("漏小问" in item for item in problems2))

    def test_ported_mathbank_witness_logic(self) -> None:
        source = "已知函数\nA. 1\nB. 2\nC. 3\nD. 4"
        output = "已知函数\nA. 1\nB. 2\nC. 3"
        self.assertEqual(source_integrity.structural_gap(source, output), "options")
        self.assertIsNone(source_integrity.structural_gap(source, source))
        original = "已知函数 f(x) 的取值如下\\begin{choices}\\item 1\\item 2\\item 3\\item 4\\end{choices}"
        current = "已知函数 f(x) 的取值如下\\begin{choices}\\item 1\\item 2\\item 4\\end{choices}"
        self.assertTrue(source_integrity._omitted_unit(original, current))
        self.assertFalse(source_integrity._omitted_unit(original, "已知函数 f(x) 的取值如下\\begin{choices}\\item 9\\item 2\\item 4\\end{choices}"))

    def test_fingerprint_tolerates_missing_options(self) -> None:
        from app.core.ingest.intake import source_evidence

        document = {"type": "solution", "stem": "证明题题干", "answer": "见解析",
                    "solution": "由题意得证。",
                    "extensions": {"org.jiuzhang.editor": {"source_evidence": {"source_page": 2}}}}
        parts = source_evidence.fingerprint_parts(document)
        self.assertIn("options", parts)
        digest = source_evidence.content_fingerprint(document)
        self.assertEqual(len(digest), 64)
        source_evidence.stamp_document(document)
        self.assertFalse(document["extensions"]["org.jiuzhang.editor"]["source_evidence"]["stale"])

    def test_ported_answer_permutation_cycle(self) -> None:
        from app.core.ingest.recognize.source_integrity import FieldEvidence

        fields = {}
        for i, (num, ans) in enumerate(((1, "第一题的长答案文本甲乙丙丁"), (2, "第二题的长答案文本戊己庚辛"))):
            fields[(i, "content")] = FieldEvidence(num, i * 100, i * 100 + 10, "题干")
            fields[(i, "answer_markdown")] = FieldEvidence(num, i * 100 + 50, i * 100 + 80, ans)
        questions = [
            {"question_no": 1, "type": "solution", "stem": "题干", "options": [],
             "answer": "第二题的长答案文本戊己庚辛", "solution": ""},
            {"question_no": 2, "type": "solution", "stem": "题干", "options": [],
             "answer": "第一题的长答案文本甲乙丙丁", "solution": ""},
        ]
        moved = source_integrity._answer_permutation(fields, questions)
        self.assertEqual(moved, {0: 1, 1: 0})
        questions[1]["answer"] = "另一段完全不同且很长的答案"
        self.assertEqual(source_integrity._answer_permutation(fields, questions), {})

    def test_leading_number_is_stripped(self) -> None:
        record = _record(1, ["1", "2"])
        record["stem"] = "1. 已知集合 A={1,2}，则（  ）"
        normalized, problems, notes = validate_record(record, 1, "single_choice", catalog=CATALOG)
        self.assertEqual(problems, [])
        self.assertTrue(normalized["stem"].startswith("已知集合"))
        self.assertTrue(any("题号前缀" in item for item in notes))

    def test_slice_section_never_swallows_previous_question(self) -> None:
        from app.core.ingest.recognize import ai_backfill_chunk as chunk
        lines = ["## 一、选择题", "1. 第一题题干 $x^2$。", "2. 第二题题干。", "",
                 "3. 如图，等边三角形边长为 4。", "", "4. 下一题题干。"]
        block = chunk.slice_section(lines, [3])
        self.assertTrue(block.startswith("3."), block)
        self.assertNotIn("2.", block)
        self.assertNotIn("一、选择题", block)

    def test_slice_section_stops_at_out_of_order_head(self) -> None:
        from app.core.ingest.recognize import ai_backfill_chunk as chunk
        lines = ["## 一、选择题",
                 "1. 第一题。", "2. 第二题。", "3. 第三题。", "4. 第四题。", "5. 第五题。",
                 "6. 某校羽毛球队组队方法数为", "A. 24 B. 288 C. 576 D. 1152", "",
                 "9. 已知双曲线焦点为", "A. 甲 B. 乙 C. 丙 D. 丁", "",
                 "8. 错位跑到后面的另一题"]
        block = chunk.slice_section(lines, [9])
        self.assertIn("9. 已知双曲线", block)
        self.assertIn("A. 甲", block)
        self.assertNotIn("8. 错位", block)

    def test_mixed_line_and_inline_option_keys(self) -> None:
        block = ("9. 已知抛物线与直线相交\n"
                 "A. 准线方程为 $x=-1$\n"
                 "B. $|AB|=\\frac{8}{3}$ C. 倾斜角为 $\\frac{\\pi}{3}$ D. $|MF|=|OF|$")
        self.assertEqual(source_integrity.source_option_keys(block), ["A", "B", "C", "D"])

    def test_inline_options_are_split_for_prompt(self) -> None:
        from app.core.ingest.recognize import ai_backfill_chunk as chunk
        text = "6. 已知 $\\cos\\alpha=1$，则 $\\tan\\alpha=$ A. $1$ B. $2$ C. $3$ D. $4$"
        split = chunk.split_inline_options(text)
        lines = split.split("\n")
        self.assertEqual(lines[0], "6. 已知 $\\cos\\alpha=1$，则 $\\tan\\alpha=$")
        self.assertEqual([line[:2] for line in lines[1:]], ["A.", "B.", "C.", "D."])

    def test_restore_inline_choice_question_from_source(self) -> None:
        from app.core.ingest.recognize import ai_backfill_chunk as chunk
        from app.core.ingest.recognize.ai_backfill_validate import _validate_with_source, _norm_match_text
        source = ("6. 已知 $\\cos\\alpha=1$，则 $\\tan\\alpha=$ "
                  "A. $1$ B. $2$ C. $3$ D. $4$")
        block = chunk.split_inline_options(source)
        record = source_integrity.restore_whole_question(block, 6, "single_choice")
        self.assertIsNotNone(record)
        self.assertEqual([row["key"] for row in record["options"]], ["A", "B", "C", "D"])
        normalized, problems, _notes = _validate_with_source(
            record, 6, "single_choice", _norm_match_text(source), source)
        self.assertEqual(problems, [])
        self.assertEqual(source_integrity.review(normalized, 6, block)[0], [])

    def test_leqslant_alias_matches_plain_le(self) -> None:
        from app.core.ingest.recognize.ai_backfill_validate import _norm_match_text
        source = "已知函数 $f(x)$ 在 $(0 \\leqslant x \\leqslant \\pi)$ 上的极值点。"
        output = "已知函数 $f(x)$ 在 $(0\\le x\\le\\pi)$ 上的极值点。"
        self.assertIn(_norm_match_text(output), _norm_match_text(source))

    def test_save_back_retries_when_db_locked(self) -> None:
        import sqlite3
        from app.core.ingest.recognize import shared
        from app.core.pending import service
        attempts: list[int] = []

        def flaky(*_args, **_kwargs):
            attempts.append(1)
            if len(attempts) < 3:
                raise sqlite3.OperationalError("database is locked")

        with mock.patch.object(service, "save_draft", side_effect=flaky), \
                mock.patch.object(shared.time, "sleep", return_value=None):
            ok = shared.save_back({"page_no": 1}, {"stem": "题干"}, "B-001", "test")
        self.assertTrue(ok)
        self.assertEqual(len(attempts), 3)

    def test_save_back_survives_long_lock_burst_beyond_three_tries(self) -> None:
        """B-234 复发：23 份卷同时回填时锁窗口超过旧 3 次重试；现在最多 8 次指数退避。"""
        import sqlite3
        from app.core.ingest.recognize import shared
        from app.core.pending import service
        attempts: list[int] = []

        def flaky(*_args, **_kwargs):
            attempts.append(1)
            if len(attempts) < 6:
                raise sqlite3.OperationalError("database is locked")

        with mock.patch.object(service, "save_draft", side_effect=flaky), \
                mock.patch.object(shared.time, "sleep", return_value=None):
            ok = shared.save_back({"page_no": 1}, {"stem": "题干"}, "B-001", "test")
        self.assertTrue(ok)
        self.assertEqual(len(attempts), 6)

    def test_restore_whole_question_skips_section_heading(self) -> None:
        block = "## 四、解答题：本题共5小题\n\n## 15. (13 分)\n\n截至 2 月 10 日的数据如下。"
        record = source_integrity.restore_whole_question(block, 15, "solution")
        self.assertIsNotNone(record)
        self.assertIn("截至 2 月 10 日的数据如下", record["stem"])

    def test_degree_symbol_and_option_label_match_source(self) -> None:
        from app.core.ingest.recognize.ai_backfill_validate import _validate_with_source, _norm_match_text
        source = ("6. 已知 $\\cos(10^{\\circ}-\\alpha)$，则 $\\tan\\alpha=$ "
                  "A. $\\frac{\\sqrt{3}}{3}$ B. $2$ C. $3$ D. $4$")
        record = {
            "question_no": 6, "type": "single_choice",
            "stem": "已知 $\\cos(10°-\\alpha)$，则 $\\tan\\alpha=$",
            "options": [{"key": "A", "content": "A. $\\frac{\\sqrt{3}}{3}$"},
                        {"key": "B", "content": "$2$"},
                        {"key": "C", "content": "$3$"},
                        {"key": "D", "content": "$4$"}],
            "answer": "A", "answer_keys": ["A"], "solution": "",
            "difficulty": "L3", "module_code": "",
        }
        normalized, problems, _notes = _validate_with_source(
            record, 6, "single_choice", _norm_match_text(source), source)
        self.assertEqual(problems, [])
        self.assertEqual(normalized["options"][0]["content"], "$\\frac{\\sqrt{3}}{3}$")

    def test_pdf_augment_extends_top_through_contiguous_blocks(self) -> None:
        from app.core.ingest.recognize import pdf_question_text as pdf_text
        markdown = "一、选择题\n\n1. 第一题题干\n\n17．(15分) 十七题题干\n\n参考答案\n"
        parsed = [(1, "1. 第一题题干", "single_choice"),
                  (17, "17．(15分) 十七题题干", "solution")]
        blocks = {
            17: {"text": "17．(15分) 十七题题干", "page_no": 4, "kind": "solution"},
            18: {"text": "18．(17分) 十八题题干", "page_no": 4, "kind": "solution"},
            19: {"text": "19．(17分) 十九题题干", "page_no": 4, "kind": "solution"},
        }
        new_md, recovered = pdf_text.augment_markdown_from_pdf(
            markdown, parsed, [1, 17], blocks)
        inserted = [row["question_no"] for row in recovered if row["action"] == "insert"]
        self.assertEqual(inserted, [18, 19])
        self.assertIn("18．(17分) 十八题题干", new_md)
        self.assertIn("19．(17分) 十九题题干", new_md)


class TargetedRetryTest(unittest.IsolatedAsyncioTestCase):
    async def _run_extract(self, first_rows):
        calls: list[str] = []

        async def fake_call(binding, system, user, spot, semaphore):
            calls.append(user)
            if "复核提示" in user:
                body = {"questions": [_record(1, ["1", "2", "3", "4"]), _record(2, ["甲", "乙", "丙", "丁"])]}
            else:
                body = {"questions": first_rows}
            return {"content": json.dumps(body, ensure_ascii=False),
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                    "finish_reason": "stop"}

        binding = SimpleNamespace(is_configured=True, api_key="k", base_url="http://x",
                                  model="m", name="测试")
        with mock.patch.object(ai_backfill, "_resolve_binding", return_value=binding), \
                mock.patch.object(ai_backfill, "_call_model", new=fake_call), \
                mock.patch.object(ai_backfill, "_extract_knowledge",
                                  new=mock.AsyncMock(return_value={
                                      "calls": [], "warnings": [], "filled": 0, "errors": []})):
            result = await ai_backfill.extract(
                PAPER, expected_numbers=[1, 2], catalog=CATALOG, mode_override="ai")
        return result, calls

    async def test_missing_option_restored_by_ordered_witness(self) -> None:
        bad = _record(1, ["1", "2", "3"])
        bad["stem"] = "1. " + bad["stem"]
        result, calls = await self._run_extract([bad, _record(2, ["甲", "乙", "丙", "丁"])])
        self.assertEqual(sorted(result["records"]), [1, 2])
        self.assertEqual(result["rejected"], {})
        self.assertEqual(len(result["records"][1]["options"]), 4)
        self.assertFalse(result["records"][1]["stem"].startswith("1."))
        self.assertEqual(len(calls), 1, "有序见证唯一时直接按原文补回，不再多调模型")
        self.assertTrue(any("按原文补回整段漏掉的选项" in item for item in result["warnings"]))
        summary = result["source_integrity"]
        self.assertEqual(summary.get("matched"), 2)
        self.assertEqual(summary.get("inventory_stems"), 2)
        self.assertEqual(result["source_integrity_gaps"], [])
        document, _, _ = ai_backfill.build_base(result["records"][1], 2, "single_choice", source_page=3)
        evidence = document["extensions"]["org.jiuzhang.editor"]["source_evidence"]
        self.assertEqual(evidence["source_page"], 3)
        self.assertEqual(evidence["source_start"], result["records"][1]["source_start"])
        from app.core.ingest.intake import source_evidence

        evidence.pop("content_sha256", None)
        evidence.pop("field_sha256", None)
        source_evidence.stamp_document(document)
        self.assertFalse(evidence["stale"])
        self.assertIn("field_sha256", evidence)
        original_stem = document["stem"]
        document["stem"] = original_stem + "（教师改写）"
        source_evidence.inspect_document(document)
        self.assertTrue(evidence["stale"])
        self.assertEqual(evidence["stale_fields"], ["stem"])
        document["stem"] = original_stem
        source_evidence.inspect_document(document)
        self.assertFalse(evidence["stale"])
        self.assertNotIn("stale_fields", evidence)

    async def test_rejected_question_is_retried_with_reason(self) -> None:
        bad = _record(1, ["1", "2", "3", "4"])
        bad["options"].append({"key": "E", "content": "4"})
        result, calls = await self._run_extract([bad, _record(2, ["甲", "乙", "丙", "丁"])])
        self.assertEqual(sorted(result["records"]), [1, 2])
        self.assertEqual(result["rejected"], {})
        self.assertEqual(len(result["records"][1]["options"]), 4)
        self.assertTrue(any("复核提示" in text for text in calls))
        self.assertTrue(any("多出原文没有的标号" in text for text in calls))

    async def test_empty_stem_is_restored_from_source(self) -> None:
        empty = _record(2, ["甲", "乙", "丙", "丁"])
        empty["stem"] = ""
        result, calls = await self._run_extract([_record(1, ["1", "2", "3", "4"]), empty])
        self.assertEqual(sorted(result["records"]), [1, 2])
        self.assertEqual(result["rejected"], {})
        self.assertEqual(result["restored_from_source"], [2])
        self.assertIn("下列说法正确的是", result["records"][2]["stem"])
        self.assertEqual(len(calls), 1)

    async def test_missing_whole_question_restored_from_source(self) -> None:
        paper3 = """一、选择题
1. 已知集合 A={1,2}，则（ ）
A. 1
B. 2
C. 3
D. 4
2. 下列说法正确的是（ ）
A. 甲
B. 乙
C. 丙
D. 丁
3. 若 $x=3$，则 $2x$ 等于（ ）
A. 4
B. 6
C. 8
D. 10
参考答案
3. B
"""
        calls: list[str] = []

        async def fake_call(binding, system, user, spot, semaphore):
            calls.append(user)
            body = {"questions": [_record(1, ["1", "2", "3", "4"]),
                                  _record(2, ["甲", "乙", "丙", "丁"])]}
            return {"content": json.dumps(body, ensure_ascii=False),
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                    "finish_reason": "stop"}

        binding = SimpleNamespace(is_configured=True, api_key="k", base_url="http://x",
                                  model="m", name="测试")
        with mock.patch.object(ai_backfill, "_resolve_binding", return_value=binding), \
                mock.patch.object(ai_backfill, "_call_model", new=fake_call), \
                mock.patch.object(ai_backfill, "_extract_knowledge",
                                  new=mock.AsyncMock(return_value={
                                      "calls": [], "warnings": [], "filled": 0, "errors": []})):
            result = await ai_backfill.extract(
                paper3, expected_numbers=[1, 2, 3], catalog=CATALOG, mode_override="ai")
        self.assertEqual(sorted(result["records"]), [1, 2, 3])
        self.assertEqual(result["restored_from_source"], [3])
        self.assertTrue(calls)
        self.assertFalse(any("复核提示" in text for text in calls),
                         "整题按原文补回后不再进入定向重试")
        q3 = result["records"][3]
        self.assertEqual(q3["answer"], "B")
        self.assertEqual([row["key"] for row in q3["options"]], ["A", "B", "C", "D"])
        self.assertTrue(q3.get("source_whole_restored"))
        self.assertTrue(any("整题自动补回" in item for item in result["warnings"]))
        doc, _, _ = ai_backfill.build_base(q3, 3, "single_choice", source_page=2)
        evidence = doc["extensions"]["org.jiuzhang.editor"]["source_evidence"]
        self.assertEqual(evidence.get("restored"), "whole_question")

    async def test_ported_answer_permutation_cycle(self) -> None:
        from app.core.ingest.recognize.source_integrity import FieldEvidence

        fields = {}
        for i, (num, ans) in enumerate(((1, "第一题的长答案文本甲乙丙丁"), (2, "第二题的长答案文本戊己庚辛"))):
            fields[(i, "content")] = FieldEvidence(num, i * 100, i * 100 + 10, "题干")
            fields[(i, "answer_markdown")] = FieldEvidence(num, i * 100 + 50, i * 100 + 80, ans)
        questions = [
            {"question_no": 1, "type": "solution", "stem": "题干", "options": [],
             "answer": "第二题的长答案文本戊己庚辛", "solution": ""},
            {"question_no": 2, "type": "solution", "stem": "题干", "options": [],
             "answer": "第一题的长答案文本甲乙丙丁", "solution": ""},
        ]
        moved = source_integrity._answer_permutation(fields, questions)
        self.assertEqual(moved, {0: 1, 1: 0})
        questions[1]["answer"] = "另一段完全不同且很长的答案"
        self.assertEqual(source_integrity._answer_permutation(fields, questions), {})


if __name__ == "__main__":
    unittest.main()
