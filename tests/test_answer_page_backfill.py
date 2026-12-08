"""答案页识别与按题号回填（2026-12-08）：判页、join、校验、不覆盖、错位修复。

全用假页图/假 items/假云端客户端：不联网、不碰真实 data/。池子读写一律 mock。
运行：.venv/Scripts/python.exe -m unittest tests.test_answer_page_backfill
"""

from __future__ import annotations

try:
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys
    import pathlib as _path

    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import json
import unittest
from unittest import mock

from app.core.ingest import answer_join, answer_pages, route as ingest_route
from app.core.pending import service as pending_service


def _options(letters: str = "ABCD") -> list[dict[str, str]]:
    return [{"key": letter, "content": letter.lower()} for letter in letters]


def _item(number: int, kind: str = "single_choice", page: int = 1,
          letters: str = "ABCD", answer=None, solution=None) -> dict:
    document = {"stem": "题干 %d" % number, "type": kind,
                "source": {"question_no": str(number)}}
    if kind in ("single_choice", "multiple_choice"):
        document["options"] = _options(letters)
    if answer is not None:
        document["answer"] = answer
    if solution is not None:
        document["solution"] = solution
    return {"id": "p%d" % number, "page_no": page, "origin": "ingest.auto_split",
            "assets": [], "question": document}


def _answer(keys: str, final: str = "") -> dict:
    return {"kind": "choice", "choice_keys": list(keys), "final": final or keys}


class DetectAnswerPagesTest(unittest.TestCase):
    def test_title_page_is_detected(self) -> None:
        pages = [{"page": 2, "name": "a.png", "width": 100, "height": 100,
                  "regions": [{"text": "数学参考答案\n1. A  2. B  3. C"}]}]
        found = answer_pages.detect_answer_pages(pages, [_item(1, page=1)], None, {})
        self.assertEqual([page["page"] for page in found], [2])
        self.assertEqual(found[0]["role"], "table")

    def test_question_page_with_footer_title_is_excluded(self) -> None:
        pages = [{"page": 1, "name": "a.png", "width": 100, "height": 100,
                  "regions": [{"text": "22. 已知函数\n数学参考答案"}]}]
        found = answer_pages.detect_answer_pages(pages, [_item(22, page=1)], None, {})
        self.assertEqual(found, [])

    def test_skipped_page_from_route_is_detected(self) -> None:
        pages = [{"page": 2, "name": "b.png", "width": 100, "height": 100,
                  "regions": []}]
        route = {"failures": [{"page_no": 2, "reason": "疑似答案/解析页，已跳过自动切题"}]}
        found = answer_pages.detect_answer_pages(pages, [_item(1, page=1)], None, route)
        self.assertEqual([page["page"] for page in found], [2])

    def test_forward_jump_page_is_not_answer_page(self) -> None:
        pages = [{"page": 2, "name": "b.png", "width": 100, "height": 100,
                  "regions": []}]
        route = {"failures": [{"page_no": 2,
                               "reason": "本页最小题号跳到 20，超出续页上限 18，"
                                         "疑似答案/解析页，已跳过自动切题"}]}
        found = answer_pages.detect_answer_pages(pages, [_item(1, page=1)],
                                                 None, route)
        self.assertEqual(found, [])

    def test_blank_page_without_evidence_is_ignored(self) -> None:
        pages = [{"page": 2, "name": "b.png", "width": 100, "height": 100,
                  "regions": []}]
        found = answer_pages.detect_answer_pages(pages, [_item(1, page=1)], None, {})
        self.assertEqual(found, [])

    def test_ocr_lines_title_is_detected(self) -> None:
        pages = [{"page": 2, "name": "b.png", "width": 100, "height": 100,
                  "regions": []}]
        lines = {2: [{"text": "参考答案"}, {"text": "1 A 2 C 3 B 4 B 5 D"}]}
        found = answer_pages.detect_answer_pages(pages, [_item(1, page=1)], lines, {})
        self.assertEqual([page["page"] for page in found], [2])

    def test_dense_letter_table_is_detected(self) -> None:
        pages = [{"page": 2, "name": "b.png", "width": 100, "height": 100,
                  "regions": [{"text": "题号\n1\n2\n3\n4\n答案\nA\nC\nB\nD"}]}]
        found = answer_pages.detect_answer_pages(pages, [_item(1, page=1)], None, {})
        self.assertEqual([page["page"] for page in found], [2])


class JoinAnswerTest(unittest.TestCase):
    def test_missing_number_warns_and_stays_empty(self) -> None:
        items = [_item(1), _item(2), _item(3)]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 1, "answer": "A"},
                                        {"no": 3, "answer": "C"}], warnings)
        answer_join.apply(items, plan, warnings)
        self.assertEqual(items[0]["question"]["answer"]["final"], "A")
        self.assertNotIn("answer", items[1]["question"])
        self.assertEqual(items[2]["question"]["answer"]["final"], "C")
        self.assertEqual(plan["missing_answer_numbers"], [2])
        self.assertTrue(any("第 2 题" in note for note in warnings))

    def test_letter_not_in_options_is_rejected(self) -> None:
        items = [_item(1, letters="AB")]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 1, "answer": "C"}], warnings)
        answer_join.apply(items, plan, warnings)
        self.assertEqual(plan["writes"], [])
        self.assertEqual(plan["rejected"][0]["reason"], "答案字母 C 不在选项里")
        self.assertNotIn("answer", items[0]["question"])

    def test_solution_text_not_written_into_choice_answer(self) -> None:
        items = [_item(1)]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 1, "answer": "解：因为所以"}], warnings)
        answer_join.apply(items, plan, warnings)
        self.assertEqual(plan["writes"], [])
        self.assertTrue(plan["rejected"])
        self.assertNotIn("answer", items[0]["question"])

    def test_existing_answer_is_not_overwritten(self) -> None:
        items = [_item(1, answer=_answer("A", "A"))]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 1, "answer": "B"}], warnings)
        answer_join.apply(items, plan, warnings)
        self.assertEqual(items[0]["question"]["answer"]["final"], "A")
        self.assertEqual(plan["skipped"], [1])

    def test_question_number_gap_warns(self) -> None:
        items = [_item(1), _item(2), _item(4)]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 1, "answer": "A"}], warnings)
        self.assertEqual(plan["missing_question_numbers"], [3])
        self.assertTrue(any("题号不连续" in note and "第 3 题" in note
                            for note in warnings))

    def test_dropped_number_warns(self) -> None:
        items = [_item(1)]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 9, "answer": "A"}], warnings)
        self.assertEqual(plan["dropped"], [{"no": 9, "answer": "A"}])
        self.assertTrue(any("没有对应题目" in note for note in warnings))

    def test_more_answers_than_questions_warns(self) -> None:
        items = [_item(1)]
        warnings: list[str] = []
        answer_join.plan(items, [{"no": 1, "answer": "A"},
                                 {"no": 2, "answer": "B"}], warnings)
        self.assertTrue(any("多于题目" in note for note in warnings))
        self.assertTrue(any("没有对应题目" in note for note in warnings))

    def test_fill_latex_answer_is_wrapped(self) -> None:
        items = [_item(15, kind="fill_blank")]
        plan = answer_join.plan(items, [{"no": 15, "answer": "\\left[0,\\frac{2\\sqrt{3}}{3}\\right]"}])
        answer_join.apply(items, plan, [])
        self.assertEqual(items[0]["question"]["answer"]["final"],
                         "$\\left[0,\\frac{2\\sqrt{3}}{3}\\right]$")

    def test_solution_question_long_text_goes_to_solution(self) -> None:
        items = [_item(2, kind="solution")]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 2, "answer": "解：（1）由题意得 a=1。"}], warnings)
        self.assertEqual(plan["writes"][0]["kind"], "solution")
        answer_join.apply(items, plan, warnings)
        self.assertNotIn("answer", items[0]["question"])
        self.assertIn("解：", items[0]["question"]["solution"])

    def test_repair_moves_long_answer_into_solution(self) -> None:
        long_text = "解：" + "x" * 200
        items = [_item(20, kind="solution", answer={"kind": "text",
                                                   "content": long_text,
                                                   "final": long_text})]
        warnings: list[str] = []
        changed = answer_join.repair_misplaced_solutions(items, warnings)
        self.assertEqual(len(changed), 1)
        self.assertNotIn("answer", items[0]["question"])
        self.assertEqual(items[0]["question"]["solution"], long_text)
        self.assertTrue(any("解析正文" in note for note in warnings))


class _FakeClient:
    def __init__(self, responses: list[dict]) -> None:
        self.responses = list(responses)
        self.calls: list[dict] = []

    async def chat_completion(self, **kwargs):
        self.calls.append(kwargs)
        if len(self.responses) > 1:
            return self.responses.pop(0)
        return self.responses[0]


def _chat(content: str = "", finish: str = "stop") -> dict:
    return {"content": content, "finish_reason": finish,
            "usage": {"prompt_tokens": 100, "completion_tokens": 20}}


class RecognizePageBatchTest(unittest.IsolatedAsyncioTestCase):
    async def test_parse_and_usage(self) -> None:
        client = _FakeClient([_chat(json.dumps(
            {"answers": [{"no": 1, "answer": "A"}, {"no": 6, "answer": "解：x=1"}]}))])
        pages = [{"page": 5, "name": "a.png", "role": "solution"}]
        with mock.patch.object(answer_pages, "_image_data_url", return_value="data:x"):
            outcome = await answer_pages.recognize_page_batch(pages, client=client)
        self.assertTrue(outcome["ok"])
        self.assertEqual([item["no"] for item in outcome["answers"]], [1, 6])
        self.assertEqual(outcome["calls"], 1)
        self.assertEqual(outcome["prompt_tokens"], 100)
        self.assertEqual(outcome["completion_tokens"], 20)
        self.assertEqual(len(client.calls), 1)

    async def test_truncated_batch_is_split(self) -> None:
        truncated = _chat("{}", "length")
        good = _chat(json.dumps({"answers": [{"no": 1, "answer": "A"}]}))
        client = _FakeClient([truncated, good, good])
        pages = [{"page": 5, "name": "a.png", "role": "solution"},
                 {"page": 6, "name": "b.png", "role": "solution"}]
        with mock.patch.object(answer_pages, "_image_data_url", return_value="data:x"):
            outcome = await answer_pages.recognize_page_batch(pages, client=client)
        self.assertEqual(outcome["calls"], 3)
        self.assertEqual(outcome["answers"][0]["no"], 1)

    async def test_empty_json_returns_no_answers(self) -> None:
        client = _FakeClient([_chat(json.dumps({"answers": []}))])
        pages = [{"page": 5, "name": "a.png", "role": "solution"}]
        with mock.patch.object(answer_pages, "_image_data_url", return_value="data:x"):
            outcome = await answer_pages.recognize_page_batch(pages, client=client)
        self.assertFalse(outcome["ok"])
        self.assertEqual(outcome["answers"], [])


class BackfillTest(unittest.IsolatedAsyncioTestCase):
    def _snapshot(self, items: list[dict]) -> dict:
        return {"items": items, "page_images": [
            {"page": 2, "name": "b.png", "width": 100, "height": 100, "regions": []}],
            "route": {"failures": [{"page_no": 2,
                                    "reason": "疑似答案/解析页，已跳过自动切题"}]}}

    async def test_backfill_writes_and_records_cost(self) -> None:
        items = [_item(1), _item(2)]
        route: dict = {}
        binding = mock.Mock(is_configured=True, base_url="http://x", api_key="k",
                            model="m", name="seat")
        saved: list[dict] = []

        def fake_save(batch, *, batch_id=None, origin="", **_kwargs):
            saved.extend(batch)
            return {"saved_ids": [entry["pending_id"] for entry in batch]}

        with mock.patch.object(answer_pages.service, "list_batch_questions",
                               side_effect=[self._snapshot(items), self._snapshot(items)]), \
                mock.patch.object(answer_pages.ai_center, "resolve_task",
                                  return_value=binding), \
                mock.patch.object(answer_pages, "recognize_page_batch",
                                  mock.AsyncMock(return_value={
                                      "ok": True,
                                      "answers": [{"no": 1, "answer": "A"},
                                                  {"no": 2, "answer": "C"}],
                                      "calls": 1, "prompt_tokens": 300,
                                      "completion_tokens": 40, "elapsed_ms": 1200,
                                      "notes": []})), \
                mock.patch.object(answer_pages.service, "save_draft",
                                  side_effect=fake_save):
            result = await answer_pages.backfill("B-001", {"lines_by_page": {}},
                                                 route)
        self.assertTrue(result["handled"])
        self.assertEqual(items[0]["question"]["answer"]["final"], "A")
        self.assertEqual(items[1]["question"]["answer"]["final"], "C")
        self.assertEqual(len(saved), 2)
        self.assertEqual(route["answer_pages"]["calls"], 1)
        self.assertEqual(route["answer_pages"]["prompt_tokens"], 300)
        self.assertEqual(route["answer_pages"]["elapsed_ms"], 1200)

    async def test_no_binding_returns_handled_false(self) -> None:
        items = [_item(1)]
        route: dict = {}
        binding = mock.Mock(is_configured=False)
        with mock.patch.object(answer_pages.service, "list_batch_questions",
                               return_value=self._snapshot(items)), \
                mock.patch.object(answer_pages.ai_center, "resolve_task",
                                  return_value=binding):
            result = await answer_pages.backfill("B-001", {}, route)
        self.assertFalse(result["handled"])
        self.assertTrue(route["failures"])

    async def test_no_answer_page_returns_handled_false(self) -> None:
        route: dict = {}
        with mock.patch.object(answer_pages.service, "list_batch_questions",
                               return_value={"items": [_item(1)], "page_images": []}):
            result = await answer_pages.backfill("B-001", {}, route)
        self.assertFalse(result["handled"])
        self.assertEqual(route, {})


class FillScanBatchGateTest(unittest.IsolatedAsyncioTestCase):
    async def test_cloud_handled_skips_local_backfill(self) -> None:
        from app.core.ingest import answer_backfill

        items = [_item(1)]
        filled = {"note": "识别完成", "done": True}
        local = mock.MagicMock()
        with mock.patch.object(pending_service, "list_batch_questions",
                               return_value={"items": items}), \
                mock.patch.object(ingest_route.recognize_router, "fill_batch",
                                  mock.AsyncMock(return_value=filled)), \
                mock.patch.object(answer_pages, "backfill",
                                  mock.AsyncMock(return_value={"handled": True})), \
                mock.patch.object(answer_backfill, "backfill", local):
            await ingest_route.fill_scan_batch("B-001", layout={"lines_by_page": {}})
        local.assert_not_called()


if __name__ == "__main__":
    unittest.main()
