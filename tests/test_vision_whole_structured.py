"""云端 AI OCR 新主链路（每页原图直接出结构化 items → 跨页合并 → 契约映射落待审池）。

全用假模型（patch OpenAICompatibleProvider）与隔离临时工作区，不出网、不碰真实 data/。
运行：``.venv/Scripts/python.exe -m unittest tests.test_vision_whole_structured``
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
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.core.config import plugin_source_root, settings
from app.core.ingest.recognize import (page_verify, vision_pages, vision_prompts,
                                       vision_whole, shared as recognize_shared)
from app.core.pending import db as pending_db, service as pending_service


class FakeVisionProvider:
    """假视觉模型：按页返回整页结构化 items JSON；记录每次请求。"""

    calls: list[dict] = []
    pages: dict[int, list[dict]] = {}

    def __init__(self, **_kwargs):
        pass

    async def chat_completion(self, **kwargs):
        FakeVisionProvider.calls.append(kwargs)
        spot = str(kwargs.get("spot") or "")
        number = 1
        for token in spot.split():
            if token.isdigit():
                number = int(token)
                break
        items = FakeVisionProvider.pages.get(number, [])
        return {"content": json.dumps({"items": items}, ensure_ascii=False),
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
                "cache": {"hit_tokens": 0, "miss_tokens": 100},
                "finish_reason": "stop", "model": "fake-vl"}


class PageRecognitionAndMergeTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        FakeVisionProvider.calls = []
        FakeVisionProvider.pages = {
            1: [
                {"paper_question_no": "1", "question_type": "single_choice",
                 "stem": "已知 $x=1$，则 $x=$（ ）", "options": ["1", "2"],
                 "answer": "", "analysis": "", "continues_next": True},
                {"paper_question_no": "2", "question_type": "detailed_answer",
                 "stem": "证明 $f(x)=x$。", "options": [], "answer": "",
                 "analysis": "", "continues_next": True},
            ],
            2: [
                {"paper_question_no": "1", "question_type": "single_choice",
                 "stem": "续：下列结论正确的是（ ）", "options": ["3", "4"],
                 "answer": "C", "analysis": "由条件得 C。", "continues_next": False},
                {"paper_question_no": "2", "question_type": "detailed_answer",
                 "stem": "（2）讨论其单调性。", "options": [],
                 "answer": "见解析", "analysis": "求导可得。", "continues_next": False},
                {"paper_question_no": "", "question_type": "fill_in_blank",
                 "stem": "缺题号的一小问：$2+2=$____", "options": [],
                 "answer": "4", "analysis": "", "continues_next": False},
            ],
        }

    async def test_per_page_items_call_system_prompt_and_merge(self) -> None:
        binding = SimpleNamespace(is_configured=True, api_key="k",
                                  base_url="https://vision.test/v1",
                                  model="vl-mock", name="假视觉")
        page_images = [{"page": 1, "name": "p1.png"}, {"page": 2, "name": "p2.png"}]
        with mock.patch("app.core.ai.platform.client.OpenAICompatibleProvider",
                        FakeVisionProvider):
            pages, failures = await vision_pages.recognize_pages(
                page_images, binding, lambda _entry: "data:image/png;base64,AA==")
        self.assertEqual(failures, [])
        self.assertEqual([number for number, _items in pages], [1, 2])
        self.assertEqual(len(FakeVisionProvider.calls), 2)
        call = FakeVisionProvider.calls[0]
        self.assertEqual(call["temperature"], 0.2)
        self.assertEqual(call["images"], ["data:image/png;base64,AA=="])
        self.assertIn("逐字转录", call["system_prompt"])
        self.assertIn("paper_question_no", call["system_prompt"])
        self.assertIn("bbox:", call["system_prompt"])
        self.assertIn("1 / 2 页", call["user_message"])
        self.assertIn("2 / 2 页", FakeVisionProvider.calls[-1]["user_message"])

        merged, stats = vision_pages.merge_page_items(pages)
        self.assertEqual([item["number"] for item in merged], [1, 2, 0])
        first, second, unknown = merged
        self.assertIn("已知 $x=1$", first["stem"])
        self.assertIn("续：下列结论", first["stem"])
        self.assertEqual([row["key"] for row in first["options"]],
                         ["A", "B", "C", "D"])
        self.assertEqual(first["pages"], [1, 2])
        self.assertEqual(first["answer"], "C")
        self.assertIn("证明 $f(x)=x$", second["stem"])
        self.assertIn("（2）讨论其单调性", second["stem"])
        self.assertEqual(second["answer"], "见解析")
        self.assertTrue(unknown["synthetic"])
        self.assertEqual(unknown["type"], "fill_blank")
        self.assertTrue(any("原题号" in text for text in unknown["risks"]))
        self.assertEqual(stats["cross_page_merges"], 2)
        self.assertEqual(stats["unknown_number_items"], 1)

    def test_unknown_number_after_self_contained_question_stays_standalone(self) -> None:
        pages = [
            (1, [{"paper_question_no": "1", "question_type": "single_choice",
                  "stem": "第一题", "options": ["1", "2"], "answer": "A",
                  "continues_next": False}]),
            (2, [{"paper_question_no": "", "question_type": "solution",
                  "stem": "第二页题号没认出来的一题", "options": [],
                  "answer": "略", "continues_next": False}]),
        ]
        merged, stats = vision_pages.merge_page_items(pages)
        self.assertEqual(len(merged), 2, "上一题没标续页，缺题号题不能并进上一题")
        self.assertEqual(merged[0]["stem"], "第一题")
        self.assertTrue(merged[1]["synthetic"])
        self.assertEqual(stats["unknown_number_items"], 1)

    def test_fold_orphan_items_folds_analysis_and_drops_instruction(self) -> None:
        merged = [
            {"number": 4, "paper_question_no": "4", "type": "single_choice",
             "stem": "已知 $f(x)=\\cos(x+\\varphi)$，则“$f(\\pi)+f(-\\pi)=0$”是“$f(x)$ 是奇函数”的",
             "options": [{"key": "A", "content": "充分"}, {"key": "B", "content": "必要"}],
             "answer": "C", "solution": "【分析】略", "figures": [], "risks": [], "pages": [1]},
            {"number": 19, "paper_question_no": "19", "type": "solution",
             "stem": "阿尔法狗测试：让棋手与甲、乙、丙比赛，记甲赢得比赛的概率。",
             "options": [], "answer": "", "solution": "", "figures": [],
             "risks": [], "pages": [2]},
            {"number": 0, "paper_question_no": "", "type": "solution",
             "stem": "当 $k$ 为奇数时，$f(x)=\\cos\\left(x+\\dfrac{\\pi}{2}+k\\pi\\right)=\\sin x$，"
                     "为奇函数；若 $f(x)$ 是奇函数，则 $f(\\pi)+f(-\\pi)=0$，故选：$C$",
             "options": [], "answer": "$C$", "solution": "", "figures": [],
             "risks": ["本页有题目但模型未给出原题号"], "pages": [3]},
            {"number": 0, "paper_question_no": "", "type": "solution",
             "stem": "解答时要求写出必要的文字说明或证明过程或演算步骤.",
             "options": [], "answer": "", "solution": "", "figures": [], "risks": [], "pages": [2]},
            {"number": 0, "paper_question_no": "(ii)", "type": "solution",
             "stem": "若比赛不限制局数，记“甲赢得比赛”为事件 $M$，证明：$P(M)=1$。",
             "options": [], "answer": "", "solution": "", "figures": [], "risks": [], "pages": [2]},
        ]
        report = vision_pages.fold_orphan_items(merged)
        self.assertEqual([item["paper_question_no"] for item in merged], ["4", "19"],
                         "无题号解析/小问号伪题不允许再作为独立题留存")
        self.assertEqual(report["dropped_instructions"], 1)
        self.assertEqual(report["folded"], 2)
        self.assertIn("当 $k$ 为奇数时", merged[0]["solution"],
                      "无题号解析按关键词归并回第 4 题解析")
        self.assertIn("若比赛不限制局数", merged[1]["stem"],
                      "“(ii)”小问续段并入第 19 题题干")
        self.assertEqual(len(merged), 2)


class VisionWholeLandingTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        FakeVisionProvider.calls = []
        FakeVisionProvider.pages = {
            1: [
                {"paper_question_no": "1", "question_type": "single_choice",
                 "stem": "已知 $x=1$，则 $x=$（ ）", "options": ["1", "2"],
                 "answer": "", "analysis": "", "continues_next": True},
            ],
            2: [
                {"paper_question_no": "1", "question_type": "single_choice",
                 "stem": "续：则 $x+1=$（ ）", "options": ["3", "4"],
                 "answer": "B", "analysis": "代入得 2。", "continues_next": False},
                {"paper_question_no": "", "question_type": "detailed_answer",
                 "stem": "缺题号解答题：求 $1+1$。", "options": [],
                 "answer": "2", "analysis": "直接相加。", "continues_next": False},
            ],
        }
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"), os.environ.get("JZO_PLUGINS_DIR"),
                       settings.workspace_id)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        plugin_dir = plugin_source_root() or (
            Path(__file__).resolve().parents[1] / "plugins")
        os.environ["JZO_PLUGINS_DIR"] = str(plugin_dir)
        settings.workspace_id = None
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        for key, value in zip(("JZO_DATA_DIR", "JZO_PLUGINS_DIR"), self._saved[:2]):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        settings.workspace_id = self._saved[2]

    async def test_structured_pages_merge_and_land_in_pending_pool(self) -> None:
        batch = pending_service.create_batch(source_name="结构化卷.pdf")
        batch_id = batch["batch_id"]
        binding = SimpleNamespace(is_configured=True, api_key="k",
                                  base_url="https://vision.test/v1",
                                  model="vl-mock", name="假视觉")
        page_images = [{"page": 1, "name": "p1.png"}, {"page": 2, "name": "p2.png"}]
        route: dict = {}

        async def fake_verify(*_args, **_kwargs):
            return {"pass": 2, "corrected": 0, "uncertain": 0, "mismatch": 0,
                    "skipped": 0, "error": 0, "not_confirmed": 0}

        def fake_data_url(_entry):
            return "data:image/png;base64,AA=="

        with mock.patch.object(vision_whole.ai_center, "resolve_task",
                               return_value=binding), \
                mock.patch.object(vision_whole, "_page_data_url",
                                  side_effect=fake_data_url), \
                mock.patch("app.core.ai.platform.client.OpenAICompatibleProvider",
                           FakeVisionProvider), \
                mock.patch.object(page_verify, "verify_many", side_effect=fake_verify), \
                mock.patch.object(recognize_shared, "save_back",
                                  wraps=recognize_shared.save_back) as save_spy:
            outcome = await vision_whole.run(
                batch_id, "结构化卷.pdf", b"%PDF-1.7", page_images, route)
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(outcome["attempted"], 1, "无题号解析片段归并回真题，不再当新题")
        self.assertEqual(outcome["filled"], 1)
        self.assertGreaterEqual(save_spy.call_count, 1)
        data = pending_service.list_batch_questions(batch_id)
        items = data.get("items") or []
        self.assertEqual(len(items), 1, "跨页合并后只落 1 道真题，不产生无题号伪题")
        questions = [item.get("question") or {} for item in items]
        first = next(q for q in questions
                     if str((q.get("source") or {}).get("question_no")) == "1")
        self.assertIn("已知 $x=1$", first["stem"])
        self.assertIn("续：则 $x+1=$", first["stem"])
        self.assertEqual([row["key"] for row in first["options"]],
                         ["A", "B", "C", "D"])
        self.assertEqual((first.get("answer") or {}).get("final"), "B")
        self.assertIn("代入得 2", str(first.get("solution") or ""))
        self.assertEqual(first["type"], "single_choice")
        self.assertTrue(any(entry.get("code") == "vision_risk"
                            for entry in route.get("failures") or []))
        self.assertEqual(route["ai_whole"]["mode"], "vision_items")
        self.assertEqual(route["vision_merge"]["merged_items"], 1)
        self.assertEqual(route["vision_merge"].get("folded_orphans"), 1)

    async def test_answer_layer_normalizes_fractions_and_reports_fidelity(self) -> None:
        """云端结构化答案解析与 MinerU 同走 answer_layer：分式口径/内容自检有显式告警。"""
        FakeVisionProvider.pages = {1: [
            {"paper_question_no": "1", "question_type": "detailed_answer",
             "stem": "已知 $x=1$，求代数式的值。", "options": [],
             "answer": "见解析",
             "analysis": (r"由 $\frac{1}{2}+x^{2}$ 与 $\overrightarrow{QM}\cdot\overrightarrow{QN}$，"
                          r"向量 $\vec{}$ 残缺。"),
             "continues_next": False},
        ]}
        batch = pending_service.create_batch(source_name="答案层卷.pdf")
        batch_id = batch["batch_id"]
        binding = SimpleNamespace(is_configured=True, api_key="k",
                                  base_url="https://vision.test/v1",
                                  model="vl-mock", name="假视觉")
        page_images = [{"page": 1, "name": "p1.png"}]
        route: dict = {}

        async def fake_verify(*_args, **_kwargs):
            return {"pass": 1, "corrected": 0, "uncertain": 0, "mismatch": 0,
                    "skipped": 0, "error": 0, "not_confirmed": 0}

        with mock.patch.object(vision_whole.ai_center, "resolve_task",
                               return_value=binding), \
                mock.patch.object(vision_whole, "_page_data_url",
                                  return_value="data:image/png;base64,AA=="), \
                mock.patch("app.core.ai.platform.client.OpenAICompatibleProvider",
                           FakeVisionProvider), \
                mock.patch.object(page_verify, "verify_many", side_effect=fake_verify):
            outcome = await vision_whole.run(
                batch_id, "答案层卷.pdf", b"%PDF-1.7", page_images, route)
        self.assertTrue(outcome["ok"], outcome)
        self.assertIn("answer_fidelity", route)
        self.assertGreaterEqual(route["answer_fidelity"].get("structure_count", 0), 1)
        self.assertTrue(any("内容自检" in note and "向量算子残缺" in note
                            for note in route.get("ai_backfill_warnings") or []))
        items = pending_service.list_batch_questions(batch_id).get("items") or []
        first = items[0]["question"]
        self.assertEqual((first.get("answer") or {}).get("final"), "见解析")
        solution = str(first.get("solution") or "")
        self.assertIn(r"\dfrac{1}{2}", solution)
        self.assertIn(r"x^{2}", solution)
        self.assertIn(r"\overrightarrow{QM}\cdot\overrightarrow{QN}", solution)


class EmptyPageFailureTest(unittest.IsolatedAsyncioTestCase):
    async def test_empty_page_is_explicit_warning_not_silent(self) -> None:
        binding = SimpleNamespace(is_configured=True, api_key="k",
                                  base_url="https://vision.test/v1",
                                  model="vl-mock", name="假视觉")

        async def fake_pages(*_args, **_kwargs):
            return [(1, [{"paper_question_no": "1",
                          "question_type": "fill_in_blank",
                          "stem": "求 $x$：____", "options": [],
                          "answer": "1", "analysis": ""}]),
                    (2, [])], []

        def fake_save(_item, _doc, _batch, _origin, _failure=None, **_kwargs):
            return True

        route: dict = {}
        page_images = [{"page": 1, "name": "p1.png"}, {"page": 2, "name": "p2.png"}]
        with mock.patch.object(vision_whole.ai_center, "resolve_task",
                               return_value=binding), \
                mock.patch.object(vision_whole, "recognize_pages",
                                  side_effect=fake_pages), \
                mock.patch.object(page_verify, "verify_many",
                                  new=mock.AsyncMock(return_value={"pass": 1})), \
                mock.patch.object(recognize_shared, "save_back", side_effect=fake_save):
            outcome = await vision_whole.run("B-EMPTY", "空页.pdf", b"%PDF",
                                             page_images, route)
        self.assertTrue(outcome["ok"])
        self.assertTrue(any("第 2 页没有识别出任何题目" in text
                            for text in route.get("warnings") or []))
        self.assertEqual(route["vision_merge"]["pages_without_items"], [2])


if __name__ == "__main__":
    unittest.main()
