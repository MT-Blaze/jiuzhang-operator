"""阶段 3 回归：入库归一唯一链 / 复核证据链 / 门禁收敛与修复。

纯离线假模型，读 tests/fixtures；题库重放只读打开 data/banks 下的 v2 库（不存在则跳过）。
运行：``.venv/Scripts/python.exe -m unittest tests.test_stage3_convergence``
"""

from __future__ import annotations

try:
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:
    import sys as _sys
    import pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import asyncio
import json
import re
import sqlite3
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.core.content import latex_normalize, latex_norm, latex_style_dict, math_markdown, question_rules
from app.core.content import question_parser, question_text
from app.core.ingest.intake import answer_quality, ownership, solutions
from app.core.ingest.reference import (
    math_markdown as ref_math_markdown,
    pdf_review_plan,
    pdf_table_evidence,
    pdf_transcript_alignment,
)
from app.core.ingest.recognize import mineru_whole, mineru_extract, shared as recognize_shared
from app.core.ingest.recognize import whole_parse
from app.core.pending.batch import batches

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "answer_pipeline_golden.json"


def _stage3_fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["stage3"]


class StorageNormalizationChainTest(unittest.TestCase):
    def test_fillin_macro_is_shared_by_reference_math_markdown(self) -> None:
        self.assertIs(ref_math_markdown.normalize_fillin_macro,
                      math_markdown.normalize_fillin_macro)
        self.assertEqual(ref_math_markdown.normalize_fillin_macro("填 ____。"), r"填 \fillin.")
        self.assertEqual(ref_math_markdown.normalize_fillin_macro(r"\underline{\hspace{2em}}"),
                         r"\fillin.")
        self.assertEqual(ref_math_markdown.normalize_fillin_macro(r"\underline{x}"),
                         r"\underline{x}")

    def test_storage_chain_order_and_idempotence(self) -> None:
        data = _stage3_fixture()["storage_samples"]
        for sample in data:
            source = sample["input"]
            once = latex_normalize.normalize_for_storage(source)
            twice = latex_normalize.normalize_for_storage(once)
            self.assertEqual(once, twice, source)
            for part in sample["expected_parts"]:
                self.assertIn(part, once, source)

    def test_storage_chain_compacts_solution_and_strips_stem_number(self) -> None:
        text = "【解析】第一步。\n\n\n\n第二步。"
        out = latex_normalize.normalize_for_storage(text, is_answer=True)
        self.assertNotIn("\n\n\n", out)
        number, stem = latex_normalize.normalize_stem_for_storage("3. 已知 $x^{2}=1$，求 $x$。")
        self.assertEqual(number, "3")
        self.assertTrue(stem.startswith("已知 "))
        # 多行小问答案先宏展开再分式/指数口径，固定顺序且幂等
        raw = r"(1) $\underline{x}$ 与 $x^{\,n/10+1}$；事件 $\bar A$"
        once = latex_normalize.normalize_for_storage(raw, is_answer=True)
        self.assertIn(r"\underline{x}", once)
        self.assertIn(r"\overline{A}", once)
        self.assertIn(r"x^{\frac{n}{10}+1}", once)
        self.assertEqual(latex_normalize.normalize_for_storage(once, is_answer=True), once)

    def test_bank_v2_readonly_replay_has_no_new_rewrite_vs_old_chain(self) -> None:
        db = ROOT / "data" / "banks" / "org.jiuzhang.bank-engine.v2.db"
        if not db.is_file():
            self.skipTest("题库 v2 库不存在，跳过只读重放")
        def old_chain(text: str) -> str:
            step = question_parser.normalize_latex(text)
            step = latex_norm.normalize_notation(step)
            return question_rules.normalize_roman_labels(
                math_markdown.ensure_fillin_period(
                    latex_style_dict.clean_for_write(step)["text"]))
        con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
        checked = diffs = 0
        try:
            fields = (
                ("stems", "stem", False, "deleted_at is null"),
                ("question_solutions", "content", True, ""),
                ("question_answers", "answer_content", True, ""),
                ("stem_options", "content", False, ""),
            )
            for table, column, is_answer, where in fields:
                sql = "select %s from %s where %s is not null%s" % (
                    column, table, column, (" and " + where) if where else "")
                for (text,) in con.execute(sql + " limit 300"):
                    if not text or not str(text).strip():
                        continue
                    checked += 1
                    if old_chain(text) != latex_normalize.normalize_for_storage(
                            text, is_answer=is_answer):
                        diffs += 1
        finally:
            con.close()
        self.assertGreater(checked, 500)
        self.assertEqual(diffs, 0, "入库唯一链对题库现存样本产生了旧链之外的新改写")


class ReviewEvidenceChainTest(unittest.TestCase):
    def test_table_evidence_and_layout_partition(self) -> None:
        source = (
            "1. 题干\n\n<table><tr><td>A</td><td>$x$</td></tr>"
            "<tr><td>B</td><td>2</td></tr></table>\n\n"
            "| 列1 | 列2 |\n| --- | --- |\n| 1 | 2 |\n\n"
            r"\begin{tabular}{|c|c|}a & b \\ \hline\end{tabular}")
        report = pdf_table_evidence.collect_table_evidence(source)
        self.assertEqual(report["count"], 3)
        self.assertEqual((report["html"], report["pipe"], report["tabular"]), (1, 1, 1))
        layout = [
            {"type": "image", "path": "images/a.jpg", "page_idx": 0},
            {"type": "table", "path": "images/t.jpg", "page_idx": 0},
            {"type": "header", "path": "images/h.jpg", "page_idx": 0},
            {"path": "images/legacy.jpg", "page_idx": 1},
        ]
        buckets = pdf_table_evidence.partition_layout_blocks(layout)
        self.assertEqual([r["path"] for r in buckets["figure"]],
                         ["images/a.jpg", "images/legacy.jpg"])
        self.assertEqual([r["path"] for r in buckets["table"]], ["images/t.jpg"])
        self.assertEqual([r["path"] for r in buckets["noise"]], ["images/h.jpg"])
        self.assertTrue(pdf_table_evidence.is_figure_block({"type": "chart"}))
        self.assertFalse(pdf_table_evidence.is_figure_block({"type": "table"}))
        self.assertTrue(pdf_table_evidence.is_figure_block({"path": "legacy.jpg"}))

    def test_transcript_alignment_page_and_segment(self) -> None:
        source = (
            "1. 已知函数 $f(x)=x^{2}$，求其单调区间。\n"
            "2. 在三角形 ABC 中，证明正弦定理。\n")
        questions = [
            {"paper_question_no": "1", "content": "已知函数 $f(x)=x^{2}$，求其单调区间。",
             "answer_markdown": ""},
            {"paper_question_no": "2", "content": "在三角形 ABC 中，证明正弦定理。",
             "answer_markdown": ""},
        ]
        page_texts = [("1", "已知函数 f(x) 求其单调区间"), ("2", "在三角形 ABC 中证明正弦定理")]
        result = pdf_transcript_alignment.align_questions(
            questions, page_texts=page_texts, source_text=source)
        self.assertEqual(result["kind"], "pdf_transcript_alignment")
        self.assertEqual(result["source_segments"], 2)
        self.assertEqual(result["matched_segment"], 2)
        self.assertEqual(result["aligned_to_page"], 2)
        self.assertEqual(result["items"]["1"]["source_page"], 1)
        self.assertEqual(result["items"]["2"]["source_page"], 2)

    def test_review_plan_collects_warning_fields_and_summary(self) -> None:
        questions = [
            {"paper_question_no": "1", "content": "题干", "answer_markdown": "",
             "review": "选项缺失", "_image_review": ["failsafe"], "_fidelity_review": ["孤立右括号"]},
            {"paper_question_no": "2", "content": "干净题干", "answer_markdown": ""},
        ]
        plan = pdf_review_plan.build_review_plan(
            questions, source_text="1. 题干\n2. 干净题干")
        self.assertEqual(plan["kind"], "pdf_review_plan")
        self.assertEqual(plan["summary"]["total"], 2)
        self.assertEqual(plan["summary"]["needs_review"], 1)
        item = plan["items"][0]
        self.assertEqual(item["question_no"], "1")
        self.assertIn("stem", item["fields"])
        self.assertTrue(any("选项缺失" in reason for reason in item["reasons"]))
        self.assertTrue(any("配图" in reason for reason in item["reasons"]))

    def test_golden_batches_replay_through_review_evidence(self) -> None:
        for batch_id, payload in _stage3_fixture()["batches"].items():
            source = payload["question_snippet"] + "\n\n" + payload.get("table_snippet", "")
            parsed, _tail = mineru_whole.split_with_tail_kinds(source)
            questions = [{"paper_question_no": str(number), "content": text,
                          "answer_markdown": ""} for number, text, _kind in parsed]
            alignment = pdf_transcript_alignment.align_questions(
                questions, source_text=source)
            table = pdf_table_evidence.collect_table_evidence(source)
            plan = pdf_review_plan.build_review_plan(
                questions, source_text=source,
                route={"transcript_alignment": alignment, "table_evidence": table})
            self.assertGreaterEqual(plan["summary"]["total"], 1, batch_id)
            self.assertEqual(table["kind"], "pdf_table_evidence")
            self.assertIn("summary", plan)
            self.assertGreaterEqual(table["count"], 1, batch_id)

    def test_whole_parse_result_carries_review_evidence(self) -> None:
        markdown = "1. 已知 $x=1$，求值。\n【答案】$x=1$\n"
        calls: list[dict] = []

        async def fake_model(_binding, _system, user, **_kwargs):
            calls.append({"user": user})
            ids = re.findall(r'<mathbank-math id="([^"]+)">', user)
            row = {"content": "已知 [[%s]]，求值。" % ids[0],
                   "answer_markdown": "[EXTRACTED_ORIGINAL]【答案】[[%s]]" % ids[1],
                   "question_type": "detailed_answer", "paper_question_no": "1"}
            return {"content": json.dumps({"questions": [row]}, ensure_ascii=False),
                    "usage": {"prompt_tokens": 10, "completion_tokens": 10},
                    "cache": {"hit_tokens": 0, "miss_tokens": 10},
                    "finish_reason": "stop", "model": "mock"}

        binding = SimpleNamespace(api_key="k", base_url="https://ai.test/v1",
                                  model="mock", name="Mock", reasoning_effort="",
                                  is_configured=True, task="solve")
        with mock.patch.object(whole_parse, "catalog_data",
                               return_value={"modules": [], "difficulties": []}), \
                mock.patch.object(whole_parse, "_resolve_binding", return_value=binding), \
                mock.patch.object(whole_parse, "_call_model", side_effect=fake_model):
            result = asyncio.run(whole_parse.parse_paper_text(
                markdown, page_texts=[("1", "已知 x=1，求值。")], generate_answers=True))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["transcript_alignment"]["kind"], "pdf_transcript_alignment")
        self.assertEqual(result["table_evidence"]["kind"], "pdf_table_evidence")
        self.assertEqual(result["review_plan"]["kind"], "pdf_review_plan")
        self.assertEqual(result["review_plan"]["summary"]["total"], 1)


class GateConvergenceStage3Test(unittest.IsolatedAsyncioTestCase):
    def test_lost_script_exempts_complete_math_span(self) -> None:
        document = {"stem": r"已知 $3^{n}$，则 $3-a$ 的值为（ ）", "type": "solution"}
        # 3^n 题干里，完整数学段内的 3-a 是减法式，不能误判上下标丢失。
        self.assertEqual(answer_quality._lost_script(r"由 $3-a=1$ 得 $a=2$。", document), False)
        verdict = answer_quality.check_solution(
            r"由 $3-a=1$ 得 $a=2$。", document, 11)
        self.assertTrue(verdict.ok, verdict.reasons)
        # 数学段外仍保留原判据：裸写 3-a 属于疑似丢失 3^{-a}。
        self.assertTrue(answer_quality._lost_script(r"所以 3-a=1。", document))
        self.assertFalse(answer_quality.check_solution(
            r"所以 3-a=1。", document, 11).ok)

    def test_stray_dollar_line_with_complete_math_is_left_alone(self) -> None:
        line = _stage3_fixture()["stray_dollar_lines"][0]
        self.assertEqual(question_text.repair_stray_dollars(line), line)
        # 对拍：真正漏开 `$` 的行（已含中文导致后续数学式不成对）仍需修复。
        broken = "③ 0 < m < 2$ 时， $1 \\lt x \\lt \\dfrac{2}{m}$ $;"
        fixed = question_text.repair_stray_dollars(broken)
        self.assertIn("③ $0 < m < 2$ 时", fixed)

    def test_ownership_table_rows_still_pass(self) -> None:
        html = ("<table><tr><td>1</td><td>甲</td></tr>"
                "<tr><td>2</td><td>乙</td></tr></table>")
        self.assertEqual(ownership.merged_problem(html, 8, strict=True), "")

    async def _run_whole_with_rows(self, rows, *, patch_doc=None):
        route: dict = {}
        items = [{"id": "p1", "page_no": 1,
                  "question": {"stem": "本地题干", "source": {"question_no": "1"}}},
                 {"id": "p2", "page_no": 1,
                  "question": {"stem": "本地题干", "source": {"question_no": "2"}}}]
        markdown = ("1. 题干一 已知 $x=1$ （ ）A.1 B.2 C.3 D.4\n"
                    "【答案】A\n【解析】由 $x=1$ 得 A。\n\n"
                    "2. 题干二 已知 $x=2$ （ ）A.1 B.2 C.3 D.4\n"
                    "【答案】B\n【解析】由 $x=2$ 得 B。\n")
        saved: list[dict] = []

        def save(_item, document, _batch_id, _origin, _failure=None, **_kwargs):
            saved.append(document)
            return True

        async def fake_call(_binding, _system, user, **_kwargs):
            ids = iter(re.findall(r'<mathbank-math id="([^"]+)">', user))

            def obey(text):
                return re.sub(r"\$[^$]+\$", lambda m: "[[%s]]" % next(ids, m.group(0)[1:-1]), text)

            payload = []
            for row in rows:
                item = dict(row)
                item["content"] = obey(item["content"])
                item["answer_markdown"] = "[EXTRACTED_ORIGINAL]" + obey(item["answer_markdown"])
                payload.append(item)
            return {"content": json.dumps({"questions": payload}, ensure_ascii=False),
                    "usage": {"prompt_tokens": 100, "completion_tokens": 50},
                    "cache": {"hit_tokens": 0, "miss_tokens": 100},
                    "finish_reason": "stop", "model": "mock"}

        binding = SimpleNamespace(base_url="https://mineru.test", api_key="k", model="mineru")
        ai_binding = SimpleNamespace(api_key="k", base_url="https://ai.test/v1",
                                     model="mock", name="Mock", reasoning_effort="",
                                     task="solve", is_configured=True)
        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True, "markdown": markdown}]), \
                mock.patch.object(mineru_whole.ai_backfill, "mode", return_value="ai"), \
                mock.patch.object(mineru_whole.whole_parse, "catalog_data",
                                  return_value={"modules": [], "difficulties": []}), \
                mock.patch.object(mineru_whole.whole_parse, "_resolve_binding",
                                  return_value=ai_binding), \
                mock.patch.object(mineru_whole.whole_parse, "_call_model", side_effect=fake_call), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save), \
                mock.patch.object(mineru_whole, "region_anchors", return_value={}), \
                mock.patch.object(batches, "resequence_by_question_no", return_value=[]):
            if patch_doc is not None:
                with mock.patch.object(mineru_whole.whole_parse, "parsed_to_document",
                                       side_effect=patch_doc):
                    result = await mineru_whole._run_whole(
                        "B-UP", items, [0, 1], binding, route, None,
                        {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 1})
            else:
                result = await mineru_whole._run_whole(
                    "B-UP", items, [0, 1], binding, route, None,
                    {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 1})
        return result, route, saved

    async def test_mineru_coverage_counts_persisted_with_solution(self) -> None:
        rows = [
            {"content": "题干一 已知 $x=1$ （ ）A.1 B.2 C.3 D.4",
             "answer_markdown": "【答案】A\n【解析】由 $x=1$ 得结论。",
             "question_type": "single_choice", "paper_question_no": "1"},
            {"content": "题干二 已知 $x=2$ （ ）A.1 B.2 C.3 D.4",
             "answer_markdown": "【答案】B\n【解析】由 $x=2$ 得结论。",
             "question_type": "single_choice", "paper_question_no": "2"},
        ]
        result, route, _saved = await self._run_whole_with_rows(rows)
        self.assertTrue(result["ok"], result)
        coverage = route["ai_backfill"]["answer_coverage"]
        self.assertEqual(coverage["persisted_with_solution"], 2)
        self.assertEqual(coverage["persisted_empty_solution"], [])
        self.assertFalse([f for f in route.get("failures", [])
                          if f.get("code") == "whole_solution_missing"])

    async def test_mineru_records_solution_missing_failure(self) -> None:
        rows = [
            {"content": "题干一 已知 $x=1$ （ ）A.1 B.2 C.3 D.4",
             "answer_markdown": "【答案】A\n【解析】由 $x=1$ 得结论。",
             "question_type": "single_choice", "paper_question_no": "1"},
            {"content": "题干二 已知 $x=2$ （ ）A.1 B.2 C.3 D.4",
             "answer_markdown": "【答案】B\n【解析】由 $x=2$ 得结论。",
             "question_type": "single_choice", "paper_question_no": "2"},
        ]
        original = whole_parse.parsed_to_document

        def drop_solution(question, number, **kwargs):
            document, option_refs, stem_refs, entry = original(question, number, **kwargs)
            document = dict(document)
            document.pop("solution", None)
            return document, option_refs, stem_refs, entry

        with mock.patch("app.core.ingest.intake.text.apply_entry", lambda *a, **k: None):
            result, route, _saved = await self._run_whole_with_rows(
                rows, patch_doc=drop_solution)
        self.assertTrue(result["ok"], result)
        coverage = route["ai_backfill"]["answer_coverage"]
        self.assertEqual(coverage["persisted_empty_solution"], [1, 2])
        failures = [f for f in route.get("failures", [])
                    if f.get("code") == "whole_solution_missing"]
        self.assertEqual(sorted(f.get("question_no") for f in failures), [1, 2])

    async def test_formula_lock_zero_consumption_retries_once_then_falls_back(self) -> None:
        markdown = "1. 已知 $x=1$，求值。\n【答案】$x=1$\n"
        calls = {"n": 0}

        async def ignoring(_binding, _system, _user, **_kwargs):
            calls["n"] += 1
            row = {"content": "已知 $x=1$，求值。",
                   "answer_markdown": "[EXTRACTED_ORIGINAL]【答案】$x=1$",
                   "question_type": "detailed_answer", "paper_question_no": "1"}
            return {"content": json.dumps({"questions": [row]}, ensure_ascii=False),
                    "usage": {"prompt_tokens": 10, "completion_tokens": 10},
                    "cache": {"hit_tokens": 0, "miss_tokens": 10},
                    "finish_reason": "stop", "model": "mock"}

        binding = SimpleNamespace(api_key="k", base_url="https://ai.test/v1",
                                  model="mock-model", name="Mock", reasoning_effort="",
                                  is_configured=True, task="solve")
        route: dict = {}
        with mock.patch.object(whole_parse, "catalog_data",
                               return_value={"modules": [], "difficulties": []}), \
                mock.patch.object(whole_parse, "_resolve_binding", return_value=binding), \
                mock.patch.object(whole_parse, "_call_model", side_effect=ignoring):
            result = await whole_parse.parse_paper_text(markdown, route=route)
        self.assertTrue(result["ok"], result)
        self.assertEqual(calls["n"], 2, "零消费回退应强制重试一次")
        locks = result["math_locks"]
        self.assertEqual(locks["math_lock_attempts"], 2)
        self.assertTrue(locks["math_lock_retried"])
        self.assertTrue(locks["math_lock_zero_consumption"])
        self.assertEqual(locks["math_lock_model"], "mock-model")
        self.assertTrue(any("公式锁定协议" in note for note in result["warnings"]))
        stats = route["stats"]["math_locks"]["by_model"]["mock-model"]
        self.assertEqual(stats["retries"], 1)
        self.assertEqual(stats["zero_consumption"], 1)
        self.assertEqual(stats["compliance_rate"], 0.0)

    async def test_formula_lock_zero_consumption_retry_succeeds(self) -> None:
        markdown = "1. 已知 $x=1$，求值。\n【答案】$x=1$\n"
        calls = {"n": 0}

        async def flaky(_binding, _system, user, **_kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                row = {"content": "已知 $x=1$，求值。",
                       "answer_markdown": "[EXTRACTED_ORIGINAL]【答案】$x=1$",
                       "question_type": "detailed_answer", "paper_question_no": "1"}
            else:
                ids = re.findall(r'<mathbank-math id="([^"]+)">', user)
                row = {"content": "已知 [[%s]]，求值。" % ids[0],
                       "answer_markdown": "[EXTRACTED_ORIGINAL]【答案】[[%s]]" % ids[1],
                       "question_type": "detailed_answer", "paper_question_no": "1"}
            return {"content": json.dumps({"questions": [row]}, ensure_ascii=False),
                    "usage": {"prompt_tokens": 10, "completion_tokens": 10},
                    "cache": {"hit_tokens": 0, "miss_tokens": 10},
                    "finish_reason": "stop", "model": "mock"}

        binding = SimpleNamespace(api_key="k", base_url="https://ai.test/v1",
                                  model="mock-model", name="Mock", reasoning_effort="",
                                  is_configured=True, task="solve")
        with mock.patch.object(whole_parse, "catalog_data",
                               return_value={"modules": [], "difficulties": []}), \
                mock.patch.object(whole_parse, "_resolve_binding", return_value=binding), \
                mock.patch.object(whole_parse, "_call_model", side_effect=flaky):
            result = await whole_parse.parse_paper_text(markdown)
        self.assertTrue(result["ok"], result)
        self.assertEqual(calls["n"], 2)
        self.assertTrue(result["math_locks"]["math_lock_retried"])
        self.assertEqual(result["math_locks"]["math_locks_restored"], 2)
        self.assertEqual(result["questions"][0]["content"], "已知 $x=1$，求值。")
        self.assertFalse(any("公式锁定协议" in note for note in result["warnings"]))


if __name__ == "__main__":
    unittest.main()
