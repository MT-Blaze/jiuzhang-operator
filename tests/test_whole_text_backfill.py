"""整卷文本回填（2026-12-08）：云端清单是真相，裁图只挂图。

实测缺陷（B-003 吉林黑龙江十校）：本地切题把第 15 题切在第（1）问就断了，
第（2）问落进第 16 题的裁图；题干由裁图逐题重认，第 15 题就只剩（1）。
本模块盯三件事：

1. 切块边界不把大题标题带进题块（标题只留在上一题的块尾或整行丢弃）；
2. 整卷块里两问完整时，回填出来的题干也完整，来源标记是 whole；
3. 整卷文本缺这一题号时退回裁图识别，来源标记是 crop 并留一条说明；
   题号对不上绝不硬配。

运行：.venv/Scripts/python.exe -m unittest tests.test_whole_text_backfill
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import hashlib
import unittest
from types import SimpleNamespace
from unittest import mock

from app.core.ingest import route as ingest_route
from app.core.ingest.recognize import (ai as recognize_ai, mineru_extract,
                                       mineru_whole, shared as recognize_shared,
                                       whole_anchor, whole_prefetch, whole_text)

# 第 15 题原卷两问（(2) 在 PDF 文本层里紧跟 (1)，裁图边界正好切在中间）。
Q15_BLOCK = ("15. 已知集合 $A=\\{x\\mid 3-x>1\\}$，$B=\\{x\\mid 2a-3<x<2a+5\\}$.\n"
             "（1）当 $a=1$ 时，求 $A\\cap B$；\n"
             "（2）若 $(\\complement_{R} A)\\cap B=\\varnothing$，求 $a$ 的取值范围.")


def _markdown(*blocks: str) -> str:
    return "\n".join(blocks) + "\n"


def _item(number: str, stem: str = "裁图认出来的残缺题干") -> dict:
    return {"id": "p_" + number, "page_no": 3,
            "question": {"stem": stem, "source": {"question_no": number},
                         "images": [{"uri": "/static/pending/pimg_%s.png" % number}]}}


def _binding() -> SimpleNamespace:
    return SimpleNamespace(base_url="https://mineru.test", api_key="k", model="mineru")


class SplitBoundaryTest(unittest.TestCase):
    """大题标题是卷面导航，不许进题块；题号才是块边界。"""

    def test_section_title_line_is_dropped_not_stuck_to_next_question(self) -> None:
        text = _markdown("11. 甲题", "A. 1", "B. 2",
                         "三、填空题：本题共 3 小题，每小题 5 分，共 15 分.",
                         "12. 乙题", "13. 丙题")
        blocks = dict(mineru_whole.split_markdown(text))
        self.assertEqual(sorted(blocks), [11, 12, 13])
        self.assertNotIn("填空题", blocks[12])
        self.assertNotIn("填空题", blocks[11])
        self.assertTrue(blocks[12].startswith("12."))

    def test_markdown_heading_style_section_title_also_dropped(self) -> None:
        text = _markdown("11. 甲题", "## 三、填空题：本题共 3 小题，每小题 5 分",
                         "12. 乙题")
        blocks = dict(mineru_whole.split_markdown(text))
        self.assertNotIn("填空题", blocks[12])
        self.assertNotIn("填空题", blocks[11])

    def test_title_glued_to_previous_line_stays_with_previous_block(self) -> None:
        # MinerU 把标题接在上一题选项行尾时，标题只留在上一题块尾，绝不越界。
        text = _markdown("11. 甲题", "A. 1 B. 2 三、填空题：本题共 3 小题", "12. 乙题")
        blocks = dict(mineru_whole.split_markdown(text))
        self.assertNotIn("填空题", blocks[12])
        self.assertTrue(blocks[12].startswith("12."))

    def test_answer_area_repeated_section_title_still_stops(self) -> None:
        text = _markdown("## 一、单选题", "1. 甲", "## 一、单选题", "1-3 ABC")
        self.assertEqual([number for number, _ in mineru_whole.split_markdown(text)], [1])


class WholeBlockDocumentTest(unittest.TestCase):
    """整卷块 → 契约题目：一个字的正文都不丢，(2) 问跟着 (1) 走。"""

    def test_two_part_question_keeps_both_parts(self) -> None:
        document = whole_anchor.document_of(Q15_BLOCK, 15)
        self.assertIn("（1）", document["stem"])
        self.assertIn("（2）", document["stem"])
        self.assertIn("求 $a$ 的取值范围", document["stem"])
        self.assertEqual(document["source"]["question_no"], "15")

    def test_question_number_is_stripped_from_stem(self) -> None:
        document = whole_anchor.document_of(Q15_BLOCK, 15)
        self.assertFalse(document["stem"].startswith("15"))


class StashTest(unittest.TestCase):
    """暂存原文：按题号精确取块；换了原卷就不认旧卷文。"""

    def test_stash_round_trip_and_blocks(self) -> None:
        route: dict = {}
        numbers = whole_text.stash(route, _markdown(Q15_BLOCK,
                                                    "16. 已知 $a>0$，$b>0$."))
        self.assertEqual(numbers, [15, 16])
        self.assertEqual(route["markdown_questions"], [15, 16])
        blocks, _notes = whole_text.resolve(route, "B-900", [15, 16, 17])
        self.assertEqual(sorted(blocks), [15, 16])
        self.assertIn("（2）", blocks[15])

    def test_number_mismatch_is_not_paired(self) -> None:
        route: dict = {}
        whole_text.stash(route, _markdown(Q15_BLOCK))
        blocks, _notes = whole_text.resolve(route, "B-900", [16])
        # 取块是按题号精确查表：本地只有第 16 题时，第 15 题的块一个字段都不许借给它。
        self.assertIsNone(blocks.get(16))
        self.assertIn(15, blocks)

    def test_changed_source_sha_ignores_stale_stash(self) -> None:
        route = {"source_sha256": "new"}
        whole_text.stash(route, _markdown(Q15_BLOCK), sha="old")
        self.assertEqual(whole_text.stashed(route), "")

    def test_empty_markdown_does_not_clear_existing_stash(self) -> None:
        route: dict = {}
        whole_text.stash(route, _markdown(Q15_BLOCK))
        whole_text.stash(route, "   ")
        self.assertTrue(route[whole_text.STASH_KEY].startswith("15."))


class WholePriorityTest(unittest.IsolatedAsyncioTestCase):
    """题干优先取整卷文本；缺块才退回裁图，并记来源。"""

    def _binding(self) -> SimpleNamespace:
        return SimpleNamespace(is_configured=True)

    async def test_whole_text_wins_and_crop_never_called(self) -> None:
        route: dict = {}
        whole_text.stash(route, _markdown(Q15_BLOCK))
        captured: dict = {}

        def save_back(item, document, batch_id, origin, failure=None) -> bool:
            captured["document"] = document
            captured["origin"] = origin
            return True

        with mock.patch.object(recognize_ai.ai_center, "resolve_task",
                               return_value=self._binding()), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save_back), \
                mock.patch.object(whole_anchor, "document_of",
                                  wraps=whole_anchor.document_of) as parsed, \
                mock.patch.object(recognize_ai.ai_recognize, "recognize") as vision:
            outcome = await recognize_ai.run("B-900", [_item("15")], scope="all",
                                             route=route)
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["filled"], 1)
        self.assertEqual(captured["origin"], "ingest.whole_text")
        self.assertIn("（2）", captured["document"]["stem"])
        vision.assert_not_called()
        parsed.assert_called_once()
        # 裁图只作对照图：本地图原样留着。
        self.assertTrue(captured["document"]["images"], "整卷回填不许把本地对照图丢掉")
        self.assertEqual(route["stem_sources"], {"15": "whole"})
        self.assertEqual(route["whole_text"]["whole"], 1)
        self.assertEqual(route["whole_text"]["fallback"], 0)

    async def test_missing_block_falls_back_to_crop_with_marker(self) -> None:
        route: dict = {}
        whole_text.stash(route, _markdown("16. 已知 $a>0$，$b>0$."))
        captured: dict = {}

        def save_back(item, document, batch_id, origin, failure=None) -> bool:
            captured["origin"] = origin
            captured["document"] = document
            return True

        question = {"type": "solution", "stem": "裁图认出来的第 15 题",
                    "options": [], "answer": "", "solution": ""}
        with mock.patch.object(recognize_ai.ai_center, "resolve_task",
                               return_value=self._binding()), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save_back), \
                mock.patch.object(recognize_shared, "first_image_uri",
                                  return_value="/static/pending/pimg_15.png"), \
                mock.patch.object(recognize_ai.ai_recognize, "recognize",
                                  new=mock.AsyncMock(return_value={
                                      "ok": True, "question": question})):
            outcome = await recognize_ai.run("B-900", [_item("15")], scope="all",
                                             route=route)
        self.assertTrue(outcome["ok"])
        self.assertEqual(captured["origin"], "ingest.ai_fill")
        self.assertEqual(route["stem_sources"], {"15": "crop"})
        self.assertEqual(route["whole_text"]["fallback"], 1)
        steps = [entry.get("step") for entry in route.get("failures") or []]
        self.assertIn(whole_text.NOTE_STEP, steps)
        reason = next(entry["reason"] for entry in route["failures"]
                      if entry.get("step") == whole_text.NOTE_STEP)
        self.assertIn("第 15 题", reason)

    async def test_whole_text_works_without_ocr_binding(self) -> None:
        route: dict = {}
        whole_text.stash(route, _markdown(Q15_BLOCK))
        captured: dict = {}

        def save_back(item, document, batch_id, origin, failure=None) -> bool:
            captured["origin"] = origin
            return True

        with mock.patch.object(recognize_ai.ai_center, "resolve_task",
                               return_value=SimpleNamespace(is_configured=False)), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save_back), \
                mock.patch.object(recognize_ai.ai_recognize, "recognize") as vision:
            outcome = await recognize_ai.run("B-900", [_item("15")], scope="all",
                                             route=route)
        self.assertTrue(outcome["ok"], "整卷文本能盖住时，没指派 OCR 也该回填成功")
        self.assertEqual(captured["origin"], "ingest.whole_text")
        vision.assert_not_called()

    async def test_no_ocr_binding_and_no_whole_text_reports_clearly(self) -> None:
        with mock.patch.object(recognize_ai.ai_center, "resolve_task",
                               return_value=SimpleNamespace(is_configured=False)), \
                mock.patch.object(recognize_ai.ai_recognize, "recognize") as vision:
            outcome = await recognize_ai.run("B-900", [_item("15")], scope="all",
                                             route={})
        self.assertFalse(outcome["ok"])
        self.assertIn("还没指派可用模型", outcome["detail"])
        vision.assert_not_called()

    async def test_no_stash_keeps_crop_only_and_writes_nothing(self) -> None:
        route: dict = {}
        question = {"type": "solution", "stem": "裁图题干", "options": [],
                    "answer": "", "solution": ""}
        with mock.patch.object(recognize_ai.ai_center, "resolve_task",
                               return_value=self._binding()), \
                mock.patch.object(recognize_shared, "save_back", return_value=True), \
                mock.patch.object(recognize_shared, "first_image_uri",
                                  return_value="/static/pending/a.png"), \
                mock.patch.object(recognize_ai.ai_recognize, "recognize",
                                  new=mock.AsyncMock(return_value={
                                      "ok": True, "question": question})):
            outcome = await recognize_ai.run("B-900", [_item("15")], scope="all",
                                             route=route)
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["whole_text"], {})
        self.assertNotIn("stem_sources", route)
        self.assertNotIn("failures", route)


class WholeRunStashTest(unittest.IsolatedAsyncioTestCase):
    """正式整卷回填：原文留在 route 上，重切后还能按题号回填。"""

    async def test_whole_run_stashes_markdown_and_marks_source(self) -> None:
        route: dict = {"source_sha256": "abc"}
        markdown = _markdown(Q15_BLOCK, "16. 已知 $a>0$，$b>0$.")
        saved: list[str] = []

        def save(item, _document, _batch_id, origin, _failure=None) -> bool:
            saved.append(origin)
            return True

        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True, "markdown": markdown}]), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save):
            result = await mineru_whole._run_whole(
                "B-900", [_item("15"), _item("16")], [0, 1], _binding(),
                route, None, {"ok": True, "name": "原卷.pdf",
                              "data": b"%PDF", "pages": 3})
        self.assertTrue(result["ok"])
        self.assertEqual(route[whole_text.STASH_KEY], markdown)
        self.assertEqual(route[whole_text.SHA_KEY],
                         hashlib.sha256(b"%PDF").hexdigest(), "暂存要跟原卷字节的 sha 绑在一起")
        self.assertEqual(route["markdown_questions"], [15, 16])
        self.assertEqual(route["stem_sources"], {"15": "whole", "16": "whole"})
        self.assertEqual(saved, ["ingest.mineru", "ingest.mineru"])


class SettleEmptyStashTest(unittest.IsolatedAsyncioTestCase):
    """本地没切出占位：结果不落池，但原文必须留下（B-003 就丢在这一步）。"""

    async def test_empty_settle_keeps_markdown_for_later(self) -> None:
        markdown = _markdown(Q15_BLOCK, "16. 已知 $a>0$.")
        handle = SimpleNamespace(
            settle=mock.AsyncMock(return_value={"ok": True, "markdown": markdown}))
        route: dict = {"source_sha256": "abc"}
        await whole_prefetch.settle_empty(handle, route)
        self.assertEqual(route[whole_text.STASH_KEY], markdown)
        self.assertEqual(route["markdown_questions"], [15, 16])
        note = next(entry for entry in route["failures"]
                    if entry["step"] == mineru_whole.MISSING_STEP)
        self.assertEqual(note["severity"], "warn")
        self.assertIn("已暂存", note["reason"])


class ClientPayloadTest(unittest.TestCase):
    """整卷原文留库不留包：卡片与题目接口不能把几十万字发给浏览器。"""

    def test_route_for_client_drops_only_the_markdown(self) -> None:
        from app.core.pending.batch import batches

        route = {"whole_markdown": "15. " + "x" * 5000,
                 "markdown_questions": [15], "note": "整卷已回"}
        client = batches._route_for_client(route)
        self.assertNotIn("whole_markdown", client)
        self.assertEqual(client["markdown_questions"], [15])
        self.assertEqual(client["note"], "整卷已回")
        self.assertIn("whole_markdown", route, "减负只改出口，不许动库里那份")


class SaveRouteStickyTest(unittest.TestCase):
    """重切会用全新快照重写 route：整卷原文与来源标记必须被保全。"""

    def test_snapshot_without_stash_keeps_stored_markdown(self) -> None:
        stored = {"whole_markdown": _markdown(Q15_BLOCK),
                  "whole_markdown_sha": "abc",
                  "stem_sources": {"15": "whole"},
                  "failures": [{"step": "识别·MinerU（整卷）"}]}
        written: dict = {}

        service = SimpleNamespace(read_batch_route=lambda _batch: dict(stored),
                                  set_batch_route=lambda _batch, route: written.update(route))
        snapshot = {"note": "重切完成", "phase": "done"}
        ingest_route.save_route(service, "B-003", snapshot)
        self.assertIn("whole_markdown", written)
        self.assertEqual(written["stem_sources"], {"15": "whole"})
        self.assertEqual(written["failures"], stored["failures"])

    def test_new_snapshot_markdown_wins_over_stored(self) -> None:
        stored = {"whole_markdown": "15. 旧卷"}
        written: dict = {}

        service = SimpleNamespace(read_batch_route=lambda _batch: dict(stored),
                                  set_batch_route=lambda _batch, route: written.update(route))
        ingest_route.save_route(service, "B-003",
                                {"whole_markdown": "15. 新卷", "note": "重新解析"})
        self.assertEqual(written["whole_markdown"], "15. 新卷")


if __name__ == "__main__":
    unittest.main()
