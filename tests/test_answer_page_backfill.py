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

from app.core.ingest import answer_join, answer_pages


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
        self.assertEqual(plan["rejected"][0]["reason"],
                         "选项疑似缺 C，请核对原题选项（答案字母 C 不在选项里）")
        self.assertNotIn("answer", items[0]["question"])

    def test_letter_not_in_options_points_at_missing_option(self) -> None:
        # 选项只有 A–B 时答案带 C：拒收理由要能定位到「选项疑似缺 C」。
        items = [_item(1, letters="AB")]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 1, "answer": "C"}], warnings)
        self.assertIn("选项疑似缺 C", plan["rejected"][0]["reason"])

    def test_multiple_choice_abd_with_full_options_is_accepted(self) -> None:
        # B-013 第 12 题回归：选项 A–D 齐全时，多选 ABD 必须写入 choice_keys。
        items = [_item(12, kind="multiple_choice")]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 12, "answer": "ABD"}], warnings)
        answer_join.apply(items, plan, warnings)
        self.assertEqual(plan["rejected"], [])
        self.assertEqual(items[0]["question"]["answer"]["choice_keys"], ["A", "B", "D"])
        self.assertEqual(items[0]["question"]["answer"]["final"], "ABD")

    def test_single_choice_with_two_letters_is_rejected(self) -> None:
        items = [_item(1)]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 1, "answer": "AB"}], warnings)
        answer_join.apply(items, plan, warnings)
        self.assertEqual(plan["writes"], [])
        self.assertIn("单选题答案必须恰好 1 个", plan["rejected"][0]["reason"])
        self.assertNotIn("answer", items[0]["question"])

    def test_multiple_choice_with_one_letter_is_rejected(self) -> None:
        items = [_item(1, kind="multiple_choice")]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 1, "answer": "B"}], warnings)
        answer_join.apply(items, plan, warnings)
        self.assertEqual(plan["writes"], [])
        self.assertIn("2–8 个", plan["rejected"][0]["reason"])
        self.assertNotIn("answer", items[0]["question"])

    def test_multiple_choice_with_two_letters_is_accepted(self) -> None:
        items = [_item(1, kind="multiple_choice")]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 1, "answer": "BC"}], warnings)
        answer_join.apply(items, plan, warnings)
        self.assertEqual(items[0]["question"]["answer"]["final"], "BC")
        self.assertEqual(items[0]["question"]["type"], "multiple_choice")

    def test_single_choice_with_one_letter_is_accepted(self) -> None:
        items = [_item(1)]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 1, "answer": "B"}], warnings)
        answer_join.apply(items, plan, warnings)
        self.assertEqual(items[0]["question"]["answer"]["final"], "B")

    def test_choice_answer_with_watermark_tail_keeps_first_line(self) -> None:
        items = [_item(1)]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 1, "answer": "B\n试资讯"}], warnings)
        answer_join.apply(items, plan, warnings)
        self.assertEqual(items[0]["question"]["answer"]["final"], "B")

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

    def test_choice_solution_conclusion_mismatch_is_rejected(self) -> None:
        """解析结论写了别的选项（如 Q1 答案 D 却写故选：C）：串题解析拒收。"""
        items = [_item(1, kind="single_choice", answer=_answer("D"))]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 1,
            "solution": "根据全集与补集可得真子集个数，故选：C。"}], warnings)
        self.assertEqual(plan["writes"], [])
        self.assertTrue(any("解析结论与答案不一致" in item["reason"]
                            for item in plan["rejected"]), plan["rejected"])
        answer_join.apply(items, plan, warnings)
        self.assertNotIn("solution", items[0]["question"])

    def test_answer_page_extends_truncated_solution(self) -> None:
        """已有解析是本次解析的完整前缀且更短（尾行被 OCR 截断）：补全成更全的一份。"""
        old = "对于 $A$，由 $a > b > 0$，则 $a^{2} > b^{2}$，故 A 正确；故 C 正确."
        new = ("对于 A，由 a > b > 0，则 a^2 > b^2，故 A 正确；故 C 正确。"
               "对于 D，当 c=0 时不符合，故 D 错误；故选：AC。")
        items = [_item(9, kind="multiple_choice", answer=_answer("AC"),
                       solution=old)]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 9, "solution": new}], warnings)
        self.assertEqual(plan["filled_numbers"], [9])
        self.assertFalse(any("未覆盖" in note for note in warnings), warnings)
        answer_join.apply(items, plan, warnings)
        self.assertIn("不符合", items[0]["question"]["solution"])
        self.assertIn("故选：$AC$", items[0]["question"]["solution"])
        self.assertTrue(any("补全" in note for note in warnings), warnings)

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

    def test_fill_latex_answer_is_kept_verbatim(self) -> None:
        items = [_item(15, kind="fill_blank")]
        plan = answer_join.plan(items, [{"no": 15, "answer": "\\left[0,\\frac{2\\sqrt{3}}{3}\\right]"}])
        answer_join.apply(items, plan, [])
        self.assertEqual(items[0]["question"]["answer"]["final"],
                         "\\left[0,\\frac{2\\sqrt{3}}{3}\\right]")

    def test_answer_and_solution_are_written_together(self) -> None:
        items = [_item(15, kind="fill_blank")]
        plan = answer_join.plan(items, [{"no": 15, "answer": "2",
                                        "solution": "由题意得 2。"}])
        answer_join.apply(items, plan, [])
        self.assertEqual(items[0]["question"]["answer"]["final"], "2")
        self.assertEqual(items[0]["question"]["solution"], "由题意得 2。")

    def test_fill_answer_is_not_rewritten_by_gate(self) -> None:
        items = [_item(15, kind="fill_blank")]
        items[0]["question"]["stem"] = r"$9^{x}$"
        plan = answer_join.plan(items, [{"no": 15, "answer": r"9x+1"}])
        answer_join.apply(items, plan, [])
        # 门禁只判收不收；逐字口径不把原页的 9x+1 改写成 9^{x}+1。
        self.assertEqual(items[0]["question"]["answer"]["final"], r"9x+1")

    def test_solution_can_fill_when_answer_already_exists(self) -> None:
        items = [_item(15, kind="fill_blank", answer=_answer("2"))]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 15, "answer": "2",
                                        "solution": "由题意得 2。"}], warnings)
        self.assertEqual(plan["skipped"], [])
        answer_join.apply(items, plan, warnings)
        self.assertEqual(items[0]["question"]["answer"]["final"], "2")
        self.assertEqual(items[0]["question"]["solution"], "由题意得 2。")

    def test_existing_solution_is_not_overwritten(self) -> None:
        items = [_item(15, kind="fill_blank", solution="原解析")]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 15, "solution": "新解析"}], warnings)
        self.assertEqual(plan["writes"], [])
        self.assertEqual(plan["skipped"], [15])
        answer_join.apply(items, plan, warnings)
        self.assertEqual(items[0]["question"]["solution"], "原解析")
        self.assertTrue(any("已有解析" in note for note in warnings))

    def test_suspicious_solution_is_not_written(self) -> None:
        items = [_item(5, kind="solution")]
        warnings: list[str] = []
        plan = answer_join.plan(items, [{"no": 5, "solution": "6. 这是下一题的解析"}],
                                warnings)
        self.assertEqual(plan["writes"], [])
        self.assertEqual(plan["rejected"][0]["part"], "solution")
        answer_join.apply(items, plan, warnings)
        self.assertNotIn("solution", items[0]["question"])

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


class AttributionTest(unittest.IsolatedAsyncioTestCase):
    def test_prompt_is_attribution_only(self) -> None:
        self.assertIn("归属", answer_pages.ATTRIBUTION_PROMPT)
        self.assertIn("严禁改写", answer_pages.ATTRIBUTION_PROMPT)
        self.assertIn("role", answer_pages.ATTRIBUTION_PROMPT)
        for removed in ("ANSWER_PROMPT", "_image_data_url", "recognize_page_batch"):
            self.assertFalse(hasattr(answer_pages, removed))

    async def test_ai_reply_only_maps_ids_to_mineru_paragraphs(self) -> None:
        tail = ("## 参考答案\n\n【答案】3\n\n由题意得 3。\n\n"
                "重复题干段（应忽略）")
        client = _FakeClient([_chat(json.dumps({"assignments": [
            {"id": 1, "no": 2, "role": "answer"},
            {"id": 2, "no": 2, "role": "solution"},
            {"id": 3, "no": 2, "role": "ignore"}]}))])
        items = [_item(1, kind="fill_blank"), _item(2, kind="fill_blank")]
        stats = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0}
        notes: list[str] = []
        found = await answer_pages._attribute_with_ai(
            tail, items, {2}, client, stats, notes)
        self.assertEqual(found[2]["answer"], "3")
        self.assertEqual(found[2]["solution"], "由题意得 3。")
        self.assertEqual(len(client.calls), 1)
        self.assertFalse(client.calls[0].get("images"), "归属判定不看图")
        self.assertIn("由题意得 3。", client.calls[0]["user_message"])
        self.assertEqual(stats["calls"], 1)
        self.assertEqual(stats["prompt_tokens"], 100)


class BackfillTest(unittest.IsolatedAsyncioTestCase):
    MARKDOWN = (
        "1. 第一题题干（ ）\n"
        "2. 第二题题干（ ）\n"
        "## 参考答案\n"
        "1. 【答案】A\n"
        "【解析】由题意得 1。\n"
        "2. 【答案】B\n"
        "【解析】由题意得 2。"
    )

    def _snapshot(self, items: list[dict], route: dict | None = None) -> dict:
        return {"items": items,
                "page_images": [{"page": 2, "name": "b.png", "width": 100,
                                 "height": 100, "regions": []}],
                "route": route if route is not None else {
                    "failures": [{"page_no": 2,
                                  "reason": "疑似答案/解析页，已跳过自动切题"}]}}

    async def test_backfill_from_mineru_text_without_ai_when_complete(self) -> None:
        items = [_item(1), _item(2)]
        route = {"whole_markdown": self.MARKDOWN}
        saved: list[dict] = []

        def fake_save(batch, *, batch_id=None, origin="", **_kwargs):
            saved.extend(batch)
            return {"saved_ids": [entry["pending_id"] for entry in batch]}

        with mock.patch.object(answer_pages.service, "list_batch_questions",
                               side_effect=[self._snapshot(items, route),
                                            self._snapshot(items, route)]), \
                mock.patch.object(answer_pages.ai_center, "resolve_task",
                                  side_effect=AssertionError("规则已覆盖，不应调用 AI")), \
                mock.patch.object(answer_pages.service, "save_draft",
                                  side_effect=fake_save):
            result = await answer_pages.backfill("B-001", {"lines_by_page": {}},
                                                 route)
        self.assertTrue(result["handled"])
        self.assertEqual(items[0]["question"]["answer"]["final"], "A")
        self.assertEqual(items[0]["question"]["solution"], "由题意得 1。")
        self.assertEqual(items[1]["question"]["answer"]["final"], "B")
        self.assertEqual(len(saved), 2)
        self.assertEqual(route["answer_pages"]["source"], "mineru")
        self.assertEqual(route["answer_pages"]["calls"], 0)
        self.assertEqual(route["answer_pages"]["filled"], 2)

    async def test_gap_is_attributed_by_text_ai_with_verbatim_mineru_text(self) -> None:
        items = [_item(1, kind="fill_blank"), _item(2, kind="fill_blank")]
        route = {"whole_markdown": "## 参考答案\n\n【答案】3\n\n由题意得 3。"}
        binding = mock.Mock(is_configured=True, base_url="http://x", api_key="k",
                            model="m", name="seat")
        client = _FakeClient([_chat(json.dumps({"assignments": [
            {"id": 1, "no": 2, "role": "answer"},
            {"id": 2, "no": 2, "role": "solution"}]}))])
        saved: list[dict] = []

        def fake_save(batch, *, batch_id=None, origin="", **_kwargs):
            saved.extend(batch)
            return {"saved_ids": [entry["pending_id"] for entry in batch]}

        with mock.patch.object(answer_pages.service, "list_batch_questions",
                               side_effect=[self._snapshot(items, route),
                                            self._snapshot(items, route)]), \
                mock.patch.object(answer_pages.ai_center, "resolve_task",
                                  return_value=binding), \
                mock.patch.object(answer_pages, "_client", return_value=client), \
                mock.patch.object(answer_pages.service, "save_draft",
                                  side_effect=fake_save):
            result = await answer_pages.backfill("B-001", {"lines_by_page": {}},
                                                 route)
        self.assertTrue(result["handled"])
        self.assertEqual(items[1]["question"]["answer"]["final"], "3")
        self.assertEqual(items[1]["question"]["solution"], "由题意得 3。")
        self.assertEqual(route["answer_pages"]["source"], "mineru")
        self.assertEqual(route["answer_pages"]["calls"], 1)
        self.assertEqual(route["answer_pages"]["prompt_tokens"], 100)

    async def test_no_mineru_result_falls_back_to_vision_answer_pages(self) -> None:
        from app.core.ingest import answer_pages_vision

        items = [_item(1)]
        route: dict = {}
        binding = mock.Mock(is_configured=True, base_url="http://x", api_key="k",
                            model="m", name="seat")
        saved: list[dict] = []

        def fake_save(batch, *, batch_id=None, origin="", **_kwargs):
            saved.extend(batch)
            return {"saved_ids": [entry["pending_id"] for entry in batch]}

        async def fake_vision(pages, *, binding=None):
            return {"ok": True, "answers": [{"no": 1, "answer": "A",
                                             "solution": "由题意得结论。"}],
                    "calls": 1, "prompt_tokens": 10, "completion_tokens": 5,
                    "elapsed_ms": 12, "notes": []}

        with mock.patch.object(answer_pages.service, "list_batch_questions",
                               side_effect=[self._snapshot(items), self._snapshot(items)]), \
                mock.patch.object(answer_pages.ai_center, "resolve_task",
                                  return_value=binding), \
                mock.patch.object(answer_pages_vision, "recognize_page_batch",
                                  side_effect=fake_vision), \
                mock.patch.object(answer_pages.service, "save_draft",
                                  side_effect=fake_save):
            result = await answer_pages.backfill("B-001", {}, route)
        self.assertTrue(result["handled"])
        self.assertEqual(items[0]["question"]["answer"]["final"], "A")
        self.assertEqual(items[0]["question"]["solution"], "由题意得结论。")
        self.assertEqual(route["answer_pages"]["source"], "vision")
        self.assertEqual(route["answer_pages"]["filled"], 1)
        self.assertEqual(len(saved), 1)

    async def test_no_answer_page_returns_handled_false(self) -> None:
        route: dict = {}
        with mock.patch.object(answer_pages.service, "list_batch_questions",
                               return_value={"items": [_item(1)], "page_images": []}):
            result = await answer_pages.backfill("B-001", {}, route)
        self.assertFalse(result["handled"])
        self.assertEqual(route, {})


if __name__ == "__main__":
    unittest.main()
