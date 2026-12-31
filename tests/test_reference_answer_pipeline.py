"""参考项目答案/解析回填链路对齐回归（2026-12-27）。

覆盖：公式锁定送入/恢复与失败口径、合并 answer_markdown 板块归一与拆分、
output_fidelity 对账、fraction_style 分式规范、latex_preflight 预检与
latex_diagnostics 本地诊断、image_references 引用扫描与补齐。
运行：``.venv/Scripts/python.exe -m unittest tests.test_reference_answer_pipeline``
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
from types import SimpleNamespace
from unittest import mock

from jzo_plugin_sdk.content import (
    fraction_style,
    latex_diagnostics,
    latex_preflight,
)

from app.core.ingest.reference import (
    image_references,
    output_fidelity,
    parsing_pipeline,
)
from app.core.ingest.recognize import whole_parse


class _WholeParseMixin:
    def _binding(self):
        return SimpleNamespace(api_key="k", base_url="https://ai.test/v1",
                               model="mock", name="Mock", reasoning_effort="",
                               is_configured=True, task="solve")

    def _run(self, markdown: str, fake_model, *, generate_answers: bool = True):
        with mock.patch.object(whole_parse, "catalog_data",
                               return_value={"modules": [], "difficulties": []}), \
                mock.patch.object(whole_parse, "_resolve_binding",
                                  return_value=self._binding()), \
                mock.patch.object(whole_parse, "_call_model", side_effect=fake_model):
            import asyncio
            return asyncio.run(whole_parse.parse_paper_text(
                markdown, generate_answers=generate_answers))


class MathLockWholeParseTest(_WholeParseMixin, unittest.TestCase):
    def test_locked_formulas_are_restored_exactly(self) -> None:
        markdown = "1. 已知 $x=1$，求其值。\n【答案】$x=1$\n"

        async def fake_model(_binding, _system, user, **_kwargs):
            ids = re.findall(r'<mathbank-math id="([^"]+)">', user)
            self.assertEqual(len(ids), 2)
            row = {
                "content": "已知 [[%s]]，求其值。" % ids[0],
                "answer_markdown": "[EXTRACTED_ORIGINAL]【答案】[[%s]]" % ids[1],
                "question_type": "detailed_answer",
                "paper_question_no": "1",
            }
            return {"content": json.dumps({"questions": [row]}, ensure_ascii=False),
                    "usage": {"prompt_tokens": 10, "completion_tokens": 10},
                    "cache": {"hit_tokens": 0, "miss_tokens": 10},
                    "finish_reason": "stop", "model": "mock"}

        result = self._run(markdown, fake_model)
        self.assertTrue(result["ok"], result)
        q = result["questions"][0]
        self.assertEqual(q["content"], "已知 $x=1$，求其值。")
        self.assertEqual(q["answer_markdown"], "【答案】$x=1$")
        self.assertEqual(result["math_locks"]["math_locks_restored"], 2)
        self.assertEqual(result["math_locks"]["math_locks_overwritten"], 0)

    def test_partial_lock_loss_aborts_instead_of_silent_formula_loss(self) -> None:
        markdown = "1. 已知 $x=1$，求其值。\n【答案】$x=1$\n"

        async def fake_model(_binding, _system, user, **_kwargs):
            ids = re.findall(r'<mathbank-math id="([^"]+)">', user)
            row = {
                "content": "已知 [[%s]]，求其值。" % ids[0],
                "answer_markdown": "[EXTRACTED_ORIGINAL]【答案】$x=1$",
                "question_type": "detailed_answer", "paper_question_no": "1",
            }
            return {"content": json.dumps({"questions": [row]}, ensure_ascii=False),
                    "usage": {"prompt_tokens": 10, "completion_tokens": 10},
                    "cache": {"hit_tokens": 0, "miss_tokens": 10},
                    "finish_reason": "stop", "model": "mock"}

        result = self._run(markdown, fake_model)
        self.assertFalse(result["ok"])
        self.assertIn("公式定位标记", result["errors"][0])

    def test_model_ignoring_lock_protocol_falls_back_with_warning(self) -> None:
        markdown = "1. 已知 $x=1$，求其值。\n【答案】$x=1$\n"

        async def fake_model(_binding, _system, _user, **_kwargs):
            row = {"content": "已知 $x=1$，求其值。",
                   "answer_markdown": "[EXTRACTED_ORIGINAL]【答案】$x=1$",
                   "question_type": "detailed_answer", "paper_question_no": "1"}
            return {"content": json.dumps({"questions": [row]}, ensure_ascii=False),
                    "usage": {"prompt_tokens": 10, "completion_tokens": 10},
                    "cache": {"hit_tokens": 0, "miss_tokens": 10},
                    "finish_reason": "stop", "model": "mock"}

        result = self._run(markdown, fake_model)
        self.assertTrue(result["ok"], result)
        self.assertTrue(any("公式锁定协议" in note for note in result["warnings"]))


class AnswerMarkdownNormalizeAndSplitTest(unittest.TestCase):
    def test_section_heads_are_separated_and_empty_answer_shell_collapsed(self) -> None:
        q = {"question_type": "detailed_answer", "paper_question_no": "1",
             "content": "题干",
             "answer_markdown": "【答案】\n【答案】C【解析】因为 $x=1$。"}
        out = parsing_pipeline.post_process_pdf_parsed_questions([q], source_text="")
        self.assertEqual(out[0]["answer_markdown"],
                         "【答案】C\n\n【解析】因为 $x=1$。")

    def test_split_handles_repeated_answer_heads_and_keeps_table_solution(self) -> None:
        answer, solution = whole_parse._split_answer_fields(
            "【答案】(1) $\\frac12$\n【答案】(2) $\\frac13$\n【解析】通分。", "detailed_answer")
        self.assertIn("(1)", answer)
        self.assertIn("(2)", answer)
        self.assertNotIn("【答案】", answer)
        self.assertEqual(solution, "通分。")
        table_answer, table_solution = whole_parse._split_answer_fields(
            "【答案】见解析\n【解析】\n<table><tr><td>$\\frac{1}{2}$</td></tr></table>",
            "detailed_answer")
        self.assertEqual(table_answer, "见解析")
        self.assertIn("<table>", table_solution)
        self.assertNotIn("【解析】", table_solution)

    def test_explicit_tfrac_and_exponent_fraction_style(self) -> None:
        self.assertEqual(
            fraction_style.normalize_fraction_style(
                r"$x=\frac{1}{2}+2^{\frac{1}{2}}+\tfrac{1}{3}$"),
            r"$x=\dfrac{1}{2}+2^{\frac{1}{2}}+\tfrac{1}{3}$")
        # 定界符不配对时整段保守不动
        raw = r"$\frac{1}{2}"
        self.assertEqual(fraction_style.normalize_fraction_style(raw), raw)


class OutputFidelityTest(unittest.TestCase):
    def test_option_count_loss_and_structure_issues_are_reported(self) -> None:
        source = ("1. 题干\n\\begin{choices}\n\\item 甲\n\\item 乙\n"
                  "\\item 丙\n\\item 丁\n\\end{choices}\n")
        q = {"paper_question_no": "1", "question_type": "single_choice",
             "content": "题干\n\\begin{choices}\\item 甲\\item 乙\\item 丙\\end{choices}",
             "answer_markdown": "【答案】A\n\n【解析】$x) < 3$"}
        report = output_fidelity.check_split_output_fidelity([q], source)
        self.assertEqual(report["checked"], 1)
        reasons = "\n".join(q.get("_fidelity_review") or [])
        self.assertIn("选项变少", reasons)
        self.assertIn("孤立右括号", reasons)
        self.assertIn("内容自检", output_fidelity.format_fidelity_log(report))

    def test_postprocess_surfaces_fidelity_warning_via_review(self) -> None:
        source = "1. 题干 $x=1$\n"
        q = {"paper_question_no": "1", "question_type": "detailed_answer",
             "content": "题干 $x=1$", "answer_markdown": "【答案】A\n【解析】$y)$"}
        out = parsing_pipeline.post_process_pdf_parsed_questions(
            [q], source_text=source, generate_answers_bool=True)
        self.assertTrue(out[0].get("_fidelity_review"))


    def test_postprocess_checks_raw_choices_before_markdown_adaptation(self) -> None:
        source = ("1. 题干\n\\begin{choices}\n\\item 甲\n\\item 乙\n"
                  "\\item 丙\n\\item 丁\n\\end{choices}\n")
        ok_q = {"paper_question_no": "1", "question_type": "single_choice",
                "content": ("题干\n\\begin{choices}\\item 甲\\item 乙"
                            "\\item 丙\\item 丁\\end{choices}"),
                "answer_markdown": "【答案】A"}
        out = parsing_pipeline.post_process_pdf_parsed_questions([dict(ok_q)], source_text=source)
        self.assertFalse(out[0].get("_fidelity_review"))
        loss_q = dict(ok_q, content=("题干\n\\begin{choices}\\item 甲\\item 乙"
                                     "\\item 丙\\end{choices}"))
        out_loss = parsing_pipeline.post_process_pdf_parsed_questions([loss_q], source_text=source)
        self.assertTrue(any("选项变少" in item
                            for item in out_loss[0].get("_fidelity_review") or []))


class PreflightAndDiagnosticsTest(unittest.TestCase):
    def test_preflight_repairs_unicode_math_and_is_idempotent(self) -> None:
        tex = ("\\documentclass{article}\n\\begin{document}\n"
               "若 $x≤1$，且 $A=\\check{\\partial}_{R}(B)$。\n\\end{document}\n")
        repaired, notes = latex_preflight.repair_latex_before_compile(tex)
        self.assertIn("\\leq", repaired)
        self.assertIn("\\complement", repaired)
        self.assertTrue(notes)
        repaired2, notes2 = latex_preflight.repair_latex_before_compile(repaired)
        self.assertEqual(repaired2, repaired)
        self.assertEqual(notes2, [])

    def test_diagnostic_explains_undefined_command(self) -> None:
        tex = "\\documentclass{article}\n\\begin{document}\n\\foo\n\\end{document}\n"
        log = "! Undefined control sequence.\nl.3 \\foo\n"
        diag = latex_diagnostics.build_local_latex_diagnostic(log, tex)
        self.assertIn("\\foo", diag["summary"])
        self.assertEqual(diag["command"], "\\foo")
        self.assertFalse(diag["ai_used"])


class ImageReferencesTest(unittest.TestCase):
    def test_scans_and_reconciles_missing_local_images(self) -> None:
        refs = image_references.iter_question_image_references(
            '["a.png"]', "见图 ![](images/b.jpg) 与 \\includegraphics{c.png}",
            "解析 <img src=\"d.png\"> https://x.test/e.png")
        self.assertIn("a.png", refs)
        self.assertIn("images/b.jpg", refs)
        self.assertIn("c.png", refs)
        self.assertIn("d.png", refs)
        merged, added = image_references.reconcile_question_image_paths(
            ["a.png"], "![](images/b.jpg) ![](https://x.test/e.png)",
            "<img src=\"d.png\"> ![](asset://asset-1)")
        keys = [image_references.image_reference_key(item) for item in merged]
        self.assertEqual(sorted(keys), ["a.png", "b.jpg", "d.png"])
        self.assertEqual(len(added), 2)


if __name__ == "__main__":
    unittest.main()
