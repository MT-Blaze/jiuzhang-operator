"""阶段 2 回归：答案层统一 / 门禁收敛 / 金样本回填（纯离线，读 tests/fixtures）。

运行：``.venv/Scripts/python.exe -m unittest tests.test_stage2_answer_pipeline``
"""

from __future__ import annotations

try:
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:
    import sys as _sys
    import pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import json
import re
import unittest
from pathlib import Path

from app.core.content import question_parser, question_text
from app.core.ingest import answer_join
from app.core.ingest.intake import (answer_apply, answer_quality, math_format, solutions)
from app.core.ingest.reference import answer_layer, parsing_structures
from app.core.ingest.recognize import vision_contract, whole_parse
from jzo_plugin_sdk.content import fraction_style

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "answer_pipeline_golden.json"


def _golden() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]


class SharedAnswerLayerTest(unittest.TestCase):
    def test_vision_entry_uses_merged_markdown_fraction_and_multiline_split(self) -> None:
        record = {
            "number": 1, "type": "detailed_answer",
            "answer": "(1) $\\frac{1}{2}$\n(2) 4",
            "solution": ("由 $\\frac{1}{2}$ 与 $2^{\\frac{1}{2}}$ 得结论。\n\n"
                         "\\textbf{点评：}本题考查基础运算。"),
        }
        entry = vision_contract.entry_of(record)
        self.assertIsNotNone(entry)
        self.assertIn("(1)", entry.answer)
        self.assertIn("(2) 4", entry.answer)
        self.assertNotIn("【答案】", entry.answer)
        self.assertIn(r"\dfrac{1}{2}", entry.answer)
        self.assertIn(r"\dfrac{1}{2}", entry.solution)
        self.assertIn(r"2^{\frac{1}{2}}", entry.solution)
        self.assertIn(r"\textbf{点评：}", entry.solution)
        self.assertNotIn("【解析】", entry.solution)

    def test_shared_split_keeps_repeated_answer_labels_stripped(self) -> None:
        merged = answer_layer.normalize_answer_markdown(
            "【答案】(1) $\\frac12$\n【答案】(2) $\\frac13$\n【解析】通分。")
        answer, solution = answer_layer.split_answer_fields(merged, "detailed_answer")
        self.assertIn("(1)", answer)
        self.assertIn("(2)", answer)
        self.assertNotIn("【答案】", answer)
        self.assertEqual(solution, "通分。")

    def test_vision_answer_layer_self_check_and_fraction_style(self) -> None:
        questions = [{
            "content": "已知 $x=1$，求值。",
            "answer_markdown": answer_layer.compose_answer_markdown(
                "见解析",
                "由 $\\frac{1}{2}$ 与 $\\overrightarrow{QM}\\cdot\\overrightarrow{QN}$，"
                "向量 $\\vec{}$ 残缺。"),
        }]
        report = answer_layer.apply_answer_layer(
            questions, questions[0]["content"] + "\n" + questions[0]["answer_markdown"])
        self.assertGreaterEqual(report["structure_count"], 1)
        self.assertTrue(any("向量算子残缺" in reason
                            for reason in questions[0]["_fidelity_review"]))
        self.assertFalse(any("定界符不配对" in reason
                             for reason in questions[0]["_fidelity_review"]))
        self.assertIn(r"\dfrac{1}{2}", questions[0]["answer_markdown"])


class GateConvergenceTest(unittest.TestCase):
    def test_vector_and_escaped_commands_do_not_trigger_false_brace_rejection(self) -> None:
        text = (r"由 $\overrightarrow{QM}\cdot\overrightarrow{QN}$ 与 "
                r"$\leftarrow$ / $\rightarrow$，以及 $\left\{x\mid x>1\right\}$ 与 "
                r"$\frac{16m^{2}}{m^{2}+3}$ 得结论。")
        issues = question_parser.sanity_check(text)
        self.assertEqual(issues, [])
        reasons = math_format.math_format_reasons(text)
        self.assertNotIn("公式花括号不配对", reasons)
        self.assertNotIn("公式 \\left/\\right 不配对", reasons)
        verdict = answer_quality.check_solution(text, {"type": "solution", "stem": "题干"}, 18)
        self.assertTrue(verdict.ok, verdict.reasons)

    def test_genuinely_unbalanced_braces_still_reject_with_location(self) -> None:
        text = "第一行\n$x=\\frac{1}{2$ 尾"
        issues = question_parser.sanity_check(text)
        self.assertEqual([item["code"] for item in issues], ["unbalanced_braces"])
        self.assertIn("第 2 行第 12 列缺少右花括号", issues[0]["message"])
        cleaned, clean_issues = question_parser.clean_question(
            {"stem": text, "type": "solution", "solution": "略"})
        self.assertIn("unbalanced_braces", [item["code"] for item in clean_issues])
        verdict = answer_quality.check_solution(r"由 $x=\frac{1}{2$ 得", {"type": "solution", "stem": "x"}, 1)
        self.assertFalse(verdict.ok)
        self.assertIn("公式花括号不配对", verdict.reasons)

    def test_stray_dollar_repair_does_not_wrap_html_table_line(self) -> None:
        text = ("分布列为：\n\n<table><tr><td>P</td><td>$\\frac{1}{2}$</td></tr></table>\n\n"
                "所以 $E(X)=1$。")
        repaired = question_text.repair_stray_dollars(text)
        self.assertNotIn("$<table>", repaired)
        self.assertIn("<table>", repaired)
        self.assertEqual(repaired, text)

    def test_table_rows_are_not_treated_as_merged_question_heads(self) -> None:
        from app.core.ingest.intake import ownership
        html = ("<table><tr><td>1</td><td>甲</td><td>乙</td></tr>"
                "<tr><td>2</td><td>丙</td><td>丁</td></tr></table>")
        self.assertEqual(ownership.merged_problem(html, 8, strict=True), "")


class GoldenFixtureRegressionTest(unittest.TestCase):
    """金样本来自只读 data/backups 与 data/pending.db（2026-12-27 摘录）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.cases = _golden()

    def _apply_fixture(self, answer_markdown: str, number: int, kind: str = "solution"):
        normalized = fraction_style.normalize_fraction_style(
            answer_layer.normalize_answer_markdown(answer_markdown))
        answer, solution = answer_layer.split_answer_fields(normalized, kind)
        document = {"stem": "题干", "type": kind, "answer": None, "solution": ""}
        warnings: list[str] = []
        answer_apply.apply_entry(
            document, solutions.AnswerEntry(number, answer, solution, kind, True), warnings)
        return document, warnings, answer, solution, normalized

    def test_fixture_covers_all_known_batches_and_issue_types(self) -> None:
        for batch in ("B-222", "B-225", "B-231", "B-232", "B-234", "B-237", "B-239", "B-242"):
            self.assertIn(batch, self.cases)
        self.assertIn("【8题答案】", self.cases["B-225"]["n_ti_answer_head_excerpt"])
        self.assertIn("<table", self.cases["B-234"]["textbf_and_html_table_solution"]["answer_markdown"])
        self.assertIn("\\textbf{点评：}", self.cases["B-234"]["textbf_and_html_table_solution"]["answer_markdown"])
        self.assertIn("\\overrightarrow{QM}", self.cases["B-237"]["vector_overline_solution"]["answer_markdown"])
        self.assertIn("images/", self.cases["B-222"]["answer_without_head_relative_image"]["answer_markdown"])
        self.assertIn("配图疑似缺失", self.cases["B-225"]["relative_image_warning"])

    def test_b225_multiline_answers_are_not_truncated_to_first_line(self) -> None:
        for key in ("multiline_answer_single",):
            item = self.cases["B-225"][key]
            answer, solution = answer_layer.split_answer_fields(
                answer_layer.finalize_answer_markdown(item["answer_markdown"]),
                "solution")
            self.assertIn("(1)", answer)
            self.assertIn("(2) 4", answer)
            self.assertEqual(solution, "")
        for item in self.cases["B-225"]["multiline_answer_subparts"]:
            answer, _solution = whole_parse._split_answer_fields(item["answer_markdown"], "solution")
            self.assertIn("(1)", answer)
            self.assertIn("(2)", answer)

    def test_b225_n_ti_answer_heads_restore_answers(self) -> None:
        excerpt = self.cases["B-225"]["n_ti_answer_head_excerpt"]
        entries = solutions.parse(excerpt, detailed=True, conflicts=[], max_no=19)
        self.assertEqual(entries[9].answer, "AB")
        self.assertEqual(entries[10].answer, "ABC")
        self.assertEqual(entries[11].answer, "ACD")
        self.assertEqual(entries[12].answer, "-80")
        self.assertEqual(entries[15].answer, "(1) $\\frac{1}{2}$\n(2) 4")
        self.assertIn("(2)", entries[17].answer)
        self.assertIn("(3)", entries[19].answer)

    def test_b222_relative_images_are_stripped_from_answer_text(self) -> None:
        item = self.cases["B-222"]["answer_without_head_relative_image"]
        answer, solution = answer_layer.split_answer_fields(item["answer_markdown"], "solution")
        self.assertEqual(answer, "")
        cleaned = answer_join.strip_relative_images(solution)
        self.assertNotIn("images/", cleaned)
        self.assertIn("(1)证明", cleaned)

    def test_b232_html_table_solution_passes_apply_gate(self) -> None:
        item = self.cases["B-232"]["html_table_solution"]
        document, warnings, _answer, solution, _normalized = self._apply_fixture(
            item["answer_markdown"], int(item["question_no"]))
        self.assertFalse(any("可疑" in note or "未回填" in note for note in warnings), warnings)
        self.assertIn(r"\begin{tabular}", document["solution"])
        self.assertNotIn("<table", document["solution"])
        _cleaned, issues = question_parser.clean_question(
            {"stem": "题干", "type": "solution", "solution": document["solution"]})
        self.assertEqual(issues, [])

    def test_b234_textbf_and_html_table_solutions_pass_apply_gate(self) -> None:
        for key in ("textbf_and_html_table_solution", "textbf_and_relative_image_solution"):
            item = self.cases["B-234"][key]
            document, warnings, _answer, _solution, _norm = self._apply_fixture(
                item["answer_markdown"], int(item["question_no"]))
            self.assertFalse(any("可疑" in note or "未回填" in note for note in warnings),
                             (key, warnings))
            self.assertIn(r"\textbf{点评：}", document["solution"])
            self.assertNotIn("$<table>", document["solution"])
            _cleaned, issues = question_parser.clean_question(
                {"stem": "题干", "type": "solution", "solution": document["solution"]})
            self.assertEqual(issues, [], key)

    def test_b237_vector_overline_solution_keeps_braces_balanced(self) -> None:
        item = self.cases["B-237"]["vector_overline_solution"]
        document, warnings, _answer, _solution, _norm = self._apply_fixture(
            item["answer_markdown"], int(item["question_no"]))
        self.assertFalse(any("可疑" in note or "未回填" in note for note in warnings), warnings)
        solution = document["solution"]
        self.assertIn(r"\overrightarrow{QM}", solution)
        self.assertNotIn(r"\mathrm{m^{2}}{", solution)
        self.assertIn(r"16m^{2}", solution)
        _cleaned, issues = question_parser.clean_question(
            {"stem": "题干", "type": "solution", "solution": solution})
        self.assertEqual([item["code"] for item in issues], [])

    def test_b237_html_table_fixture_passes_gate(self) -> None:
        item = self.cases["B-237"]["html_table_solution"]
        document, warnings, _answer, _solution, _norm = self._apply_fixture(
            item["answer_markdown"], int(item["question_no"]))
        self.assertFalse(any("可疑" in note or "未回填" in note for note in warnings), warnings)
        self.assertIn(r"\begin{tabular}", document["solution"])
        self.assertIn(r"\overline{A}", document["solution"])

    def test_b239_duplicate_numbering_and_multiline_answer_stay_intact(self) -> None:
        data = self.cases["B-239"]
        source = data["question_pass_excerpt"] + "\n\n" + data["answer_pass_excerpt"]
        self.assertTrue(parsing_structures._source_numbering_repeats(source))
        question = {"paper_question_no": "17", "question_type": "detailed_answer",
                    "content": "某学校校庆时统计连续5天进入学校参加活动的校友数",
                    "answer_markdown": "[EXTRACTED_ORIGINAL]【答案】(1) $\\hat{y}=0.7x+1.6$\n\n(2) 见解析\n\n【解析】由表格计算得结论。"}
        kept = parsing_structures.truncate_ai_solutions([question], source, False)
        self.assertIn("【解析】由表格计算得结论", kept[0]["answer_markdown"])
        excerpt = data["multiline_answer_excerpt"]
        start = excerpt.find("【答案】")
        self.assertGreaterEqual(start, 0)
        answer, solution = answer_layer.split_answer_fields(excerpt[start:], "solution")
        self.assertIn("(1)", answer)
        self.assertIn("(2)", answer)
        self.assertIn("【小问 1 详解】", solution)

    def test_b242_answers_and_manifest_solution_lengths(self) -> None:
        entries = solutions.parse(self.cases["B-242"]["markdown_answer_excerpt"],
                                  detailed=True, conflicts=[], max_no=19)
        self.assertEqual(entries[1].answer, "B")
        self.assertEqual(entries[2].answer, "C")
        for item in self.cases["B-242"]["repair_manifest_questions"]:
            verdict = answer_quality.check_answer(
                str(item["answer"] or ""), {"stem": "题干", "type": item["type"]}, item["no"])
            self.assertTrue(verdict.ok, (item["no"], verdict.reasons))
            self.assertGreater(int(item.get("solution_len") or 0), 0)

    def test_b231_answer_section_excerpt_is_complete(self) -> None:
        excerpt = self.cases["B-231"]["answer_section_excerpt"]
        self.assertIn("高三数学参考答案", excerpt)
        for answer in ("故选 C", "故选 A", "故选 D", "故选 B"):
            self.assertIn(answer, excerpt)


if __name__ == "__main__":
    unittest.main()
