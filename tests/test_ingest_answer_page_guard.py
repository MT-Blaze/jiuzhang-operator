"""假题（答案页 68.45 → 题号 68）与缺选项 choice 答案的定向单测。

运行：``.venv/Scripts/python.exe -m unittest tests.test_ingest_answer_page_guard``
覆盖：
- 跨页题号链的「向前跳」门禁：答案页的 68 不再生成题号，previous_max 不被带高，
  存活题号回到 19 后 ``_report_missing`` 重新报出缺第 9、10 题；
- 无 options 的解答题不再被塞 ``answer.kind=choice``，题干保留、答案留空带 warning，
  同一份文档能过契约（保存不再被整题拒收）；
- 契约拒收原文进 ``route["failures"][*]["detail"]``，不再只剩「池子写入被拒」。
全用假传输层与假落库，不调云端、不碰真实 ``data/``。
"""

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import unittest
from types import SimpleNamespace
from unittest import mock

from app.core.ingest.intake import solutions
from app.core.ingest.intake import text as intake_text
from app.core.ingest.recognize import guards, mineru_extract, mineru_whole, shared
from app.core.ingest.route import new_ledger
from app.core.pending.meta.sync import contract_probe
from jzo_plugin_sdk.questions import (
    QuestionValidationError,
    prepare_new_question,
    validate_question,
)


def _binding() -> SimpleNamespace:
    return SimpleNamespace(base_url="https://mineru.test", api_key="k", model="mineru")


def _item(question_no: int, page_no: int = 1) -> dict:
    return {"id": "p%d" % question_no, "page_no": page_no,
            "question": {"stem": "本地题干", "source": {"question_no": str(question_no)}}}


class AnswerPageForwardJumpTest(unittest.TestCase):
    """答案页的「68.45」被 OCR 读成题号 68：整页按解析页跳过，漏题提醒回到 1..19。"""

    def _paper(self) -> list[dict]:
        return [
            {"page": 1, "regions": [{"no": n} for n in (1, 2, 3, 4, 5, 6)]},
            {"page": 2, "regions": [{"no": n} for n in (7, 8)]},
            # 第 9、10 题缺失：续页从 11 起跳 3 个号，仍在「上一页最大 + 块数 + 1」内。
            {"page": 3, "regions": [{"no": n} for n in (11, 12, 13, 14)]},
            {"page": 4, "regions": [{"no": n} for n in (15, 16, 17, 18, 19)]},
            {"page": 12, "regions": [{
                "no": 68,
                "text": "68. 由 μ1 = 3765/55 ≈ 68.45，选 A．",
            }]},
        ]

    def test_01_answer_page_number_is_dropped_and_missing_9_10_reported(self):
        entries = self._paper()
        ledger = new_ledger()
        notes = guards.apply_chain_guards(entries, ledger=ledger, file="卷.pdf")

        alive = [region.get("no") for entry in entries
                 for region in entry.get("regions") or []]
        self.assertNotIn(68, alive)
        self.assertEqual(entries[-1]["regions"], [])
        self.assertEqual(notes, [])

        info = [failure for failure in ledger["failures"]
                if failure["step"] == "自动切题·P12"]
        self.assertEqual(len(info), 1)
        self.assertEqual(info[0]["severity"], "info")
        self.assertIn("68", info[0]["reason"])
        self.assertIn("续页上限", info[0]["reason"])

        warn = [failure for failure in ledger["failures"]
                if failure["step"] == "自动切题·漏题"]
        self.assertEqual(len(warn), 1)
        self.assertEqual(warn[0]["severity"], "warn")
        self.assertIn("缺第 9、10 题", warn[0]["reason"])
        self.assertFalse([row for row in ledger["progress"]
                          if row.get("level") == "error"])

    def test_02_page_after_two_missing_numbers_is_not_an_answer_page(self):
        entries = [
            {"page": 1, "regions": [{"no": n} for n in (1, 2, 3, 4, 5, 6)]},
            {"page": 2, "regions": [{"no": n} for n in (7, 8)]},
            {"page": 3, "regions": [{"no": n} for n in (11, 12)]},
        ]
        ledger = new_ledger()
        guards.apply_chain_guards(entries, ledger=ledger, file="卷.pdf")
        self.assertEqual([region["no"] for region in entries[2]["regions"]], [11, 12])
        self.assertFalse([failure for failure in ledger["failures"]
                          if failure["step"] == "自动切题·P3"])


class ChoiceAnswerWithoutOptionsTest(unittest.TestCase):
    """无 options 的解答题：choice 答案不落地，题干保住，同一份文档能过契约。"""

    def _document(self) -> dict:
        return intake_text._document(
            "已知函数 $f(x)=x^2$，求 $f(1)$ 的值。", [], "", 0, "", "1")

    def test_01_solution_keeps_stem_drops_choice_answer_with_warning(self):
        document = self._document()
        stem = document["stem"]
        warnings: list[str] = []
        solutions_entry = solutions.AnswerEntry(no=1, answer="A", kind="choice")

        consumed: dict = {}

        def fake_save_draft(items, **_kwargs):
            # 与 pending.service.save_draft 同一把尺子：补齐元信息后过契约。
            prepared = prepare_new_question(items[0]["question"])
            validate_question(contract_probe(prepared))
            consumed["document"] = prepared

        with mock.patch("app.core.pending.service.save_draft",
                        side_effect=fake_save_draft):
            intake_text.apply_entry(document, solutions_entry, warnings)
            saved = shared.save_back({"id": "p_1", "page_no": 1}, document,
                                     "B-1", "ingest.test")

        self.assertTrue(saved, warnings)
        self.assertEqual(document["stem"], stem)
        self.assertNotIn("answer", document)
        self.assertTrue(any("选项" in note and "答案留空" in note
                            for note in warnings), warnings)
        self.assertEqual(consumed["document"]["stem"], stem)
        self.assertNotIn("answer", consumed["document"])


class FailureTextTest(unittest.TestCase):
    """成因文本只抄前几条字段错误，不带堆栈、不泄无关现场。"""

    def test_01_first_three_errors_kept_and_extra_counted(self):
        error = QuestionValidationError(
            ["(root).field%d: 错误%d" % (index, index) for index in range(5)])
        text = shared._failure_text(error)
        self.assertTrue(text.startswith("QuestionValidationError: "))
        self.assertIn("(root).field0", text)
        self.assertIn("(root).field2", text)
        self.assertNotIn("(root).field3", text)
        self.assertIn("另有 2 条", text)
        self.assertNotIn("Traceback", text)


class SaveBackFailureDetailTest(unittest.IsolatedAsyncioTestCase):
    """契约失败必须把字段错误原文送进 route.failures，不再只剩「池子写入被拒」。"""

    def _contract_error(self) -> QuestionValidationError:
        bad = prepare_new_question({
            "type": "solution", "stem": "题干", "difficulty": "L1",
            "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
        })
        with self.assertRaises(QuestionValidationError) as caught:
            validate_question(contract_probe(bad))
        return caught.exception

    async def test_01_route_failure_detail_carries_contract_errors(self):
        route: dict = {}
        error = self._contract_error()

        def refuse(_items, **_kwargs):
            raise error

        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True,
                                              "markdown": "1. 已知 $x+1=2$，求 $x$。",
                                              "detail": ""}]), \
                mock.patch.object(mineru_whole.ai_backfill, "mode",
                                  return_value="rule"), \
                mock.patch("app.core.pending.service.save_draft",
                           side_effect=refuse):
            result = await mineru_whole._run_whole(
                "B-001", [_item(1)], [0], _binding(), route, None,
                {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 7})

        self.assertEqual(result["filled"], 0)
        failure = [entry for entry in route["failures"]
                   if entry["step"] == mineru_whole.WHOLE_STEP][0]
        self.assertIn("池子写入被拒", failure["reason"])
        self.assertIn("MinerU 已认出", failure["reason"])
        self.assertEqual(failure["code"], "whole_backfill_rejected")
        self.assertEqual(failure["question_no"], 1)
        self.assertIn("QuestionValidationError", failure["detail"])
        self.assertIn("answer.kind", failure["detail"])
        self.assertIn("只收 text/expression/proof", failure["detail"])


if __name__ == "__main__":
    unittest.main()
