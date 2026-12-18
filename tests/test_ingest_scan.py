"""PDF 一律当原卷大图的入库判据。

钉住六条：
- 不管有没有文本层，PDF **一条占位题都不落池**——只渲染原卷页图；
- 自动切题已关闭：页图挂到批次上但不跑版面探块、不裁图、不带自动题块框；
- 页数按**实际渲染出的页面图**算，不认文本解析猜的数；
- 渲染器缺席时同样不造假题，批次空着等老师处理；Word 仍走文本自动拆题；
- 扫描版 Word 在 word/media 页图渲染补齐前落一条占位题，不交空批次；
- auto_split_pages 旧助手仍留作兼容单测，但扫描服务流程不再调用。

运行：``.venv/Scripts/python.exe -m unittest tests.test_ingest_scan``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.ingest import service as ingest  # noqa: E402
from app.core.ingest.intake import media as ingest_media  # noqa: E402
from app.core.ingest.intake.text import DocxExtract  # noqa: E402
from app.core.ingest import route as ingest_route  # noqa: E402
from app.core.pending import service  # noqa: E402


def _pages(count: int) -> list[dict[str, Any]]:
    return [
        {"name": f"pimg_page{index:04d}.png", "uri": f"/static/pending/pimg_page{index:04d}.png",
         "page": index}
        for index in range(1, count + 1)
    ]


class PdfAlwaysPageSourceTest(unittest.IsolatedAsyncioTestCase):
    async def test_native_text_pdf_still_returns_pages_only(self) -> None:
        """文本层再完美的 PDF 也不在这一步拆题：只交页图，裁图入池交给下一段。"""
        documents, warnings, kind, text, scan = await ingest._items_from_file(
            "模拟1.pdf", b"%PDF-1.7")
        self.assertTrue(scan)
        self.assertEqual(kind, "pdf")
        self.assertEqual(text, "")
        self.assertEqual(documents, [])
        self.assertTrue(any("自动切题已关闭" in warning for warning in warnings))
        self.assertTrue(any("手动框选" in warning for warning in warnings))

    async def test_word_keeps_auto_split(self) -> None:
        with mock.patch.object(ingest_media, "extract_docx_document_full",
                               return_value=DocxExtract(
                                   "1. 求 $x+1=2$ 的解。\n2. 求 $x-1=0$ 的解。", [], False)):
            documents, _warnings, kind, _text, scan = await ingest._items_from_file(
                "闭环样卷.docx", b"PK")
        self.assertFalse(scan)
        self.assertEqual(kind, "docx")
        self.assertGreaterEqual(len(documents), 2)

    async def test_scanned_word_gets_placeholder_not_empty_batch(self) -> None:
        """C 类扫描 Word 在页图渲染补齐前先落一条占位题，不许返回空批次。"""
        notes = ["整页扫描图：word/media 中检测到整页大图、文字近乎为零，"
                 "按页面图处理，不生成题目"]
        with mock.patch.object(ingest_media, "extract_docx_document_full",
                               return_value=DocxExtract("", notes, True)):
            documents, warnings, kind, text, scan = await ingest._items_from_file(
                "扫描样卷.docx", b"PK")
        self.assertEqual(kind, "docx")
        self.assertFalse(scan, "页图渲染补齐前不许走原卷大图分支，否则占位题会被清掉")
        self.assertEqual(text, "")
        self.assertEqual(warnings, notes)
        self.assertEqual(len(documents), 1)
        stem = documents[0]["stem"]
        self.assertIn("整页扫描件", stem)
        self.assertIn("原卷图暂不支持", stem)
        self.assertIn("请提供 PDF 或图片", stem)


class StagePdfBatchTest(unittest.TestCase):
    """PDF 在立批次时就不该有占位题；Word 仍先放占位题。"""

    def test_text_pdf_creates_batch_without_questions(self) -> None:
        created = {"batch_id": "B-001", "batch": {"batch_id": "B-001"},
                   "saved_ids": [], "dedupe_queued": False}
        with mock.patch.object(service, "store_source_backup",
                               return_value="pending_backup/x.pdf"), \
                mock.patch.object(service, "create_batch", return_value=created) as create, \
                mock.patch.object(service, "save_draft") as save:
            result = ingest._stage_one_batch("模拟1.pdf", b"%PDF")
        create.assert_called_once()
        self.assertTrue(create.call_args.kwargs["scan"])
        save.assert_not_called()
        self.assertEqual(result["saved_ids"], [])
        self.assertTrue(result["page_only"])
        self.assertTrue(any("自动切题已关闭" in text for text in result["warnings"]))
        self.assertEqual(result["jobs"][0]["pending_id"], "")
        self.assertTrue(result["jobs"][0]["page_only"])

    def test_word_still_uses_parsing_placeholder(self) -> None:
        saved = {"batch_id": "B-002", "batch": {"batch_id": "B-002"},
                 "saved_ids": ["p_placeholder01"], "dedupe_queued": False}
        with mock.patch.object(service, "store_source_backup",
                               return_value="pending_backup/y.docx"), \
                mock.patch.object(service, "save_draft", return_value=saved) as save:
            result = ingest._stage_one_batch("闭环样卷.docx", b"PK")
        save.assert_called_once()
        self.assertEqual(result["jobs"][0]["pending_id"], "p_placeholder01")
        self.assertFalse(result["jobs"][0]["page_only"])


class AutoSplitPagesTest(unittest.TestCase):
    """解析完成后不再等老师逐框确认：每个识别框直接裁图、连同题块文字生成待审题。"""

    def _pages(self) -> list[dict[str, Any]]:
        return [{
            "name": "pimg_page0001.png",
            "uri": "/static/pending/pimg_page0001.png",
            "page": 1,
            "width": 1654,
            "height": 2339,
            "regions": [
                {"no": 1, "x": 100.0, "y": 200.0, "w": 1400.0, "h": 300.0,
                 "label": "1. 第一题", "text": "1. 已知集合 A\nA. 甲\nB. 乙"},
                {"no": 2, "x": 100.0, "y": 520.0, "w": 1400.0, "h": 260.0,
                 "label": "2. 第二题", "text": "2. 第二题"},
            ],
        }]

    def test_each_crop_becomes_pending_shell(self) -> None:
        pages = self._pages()
        crops = {1: [
            {"index": 0, "no": 1, "region": pages[0]["regions"][0],
             "png": b"\x89PNG\r\n\x1a\none", "width": 2100, "height": 450},
            {"index": 1, "no": 2, "region": pages[0]["regions"][1],
             "png": b"\x89PNG\r\n\x1a\ntwo", "width": 2100, "height": 390},
        ]}
        with mock.patch.object(ingest.page_render, "crop_pdf_regions",
                               return_value=(crops, [])), \
                mock.patch.object(
                    service, "save_draft",
                    return_value={"saved_ids": ["p_auto0001", "p_auto0002"]}) as save, \
                mock.patch.object(service, "set_batch_pages") as set_pages:
            notes = ingest_route.auto_split_pages("模拟1.pdf", b"%PDF", "B-001", pages)

        self.assertEqual(notes, [])
        items = save.call_args.args[0]
        self.assertEqual(save.call_args.kwargs["batch_id"], "B-001")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["page_no"], 1)
        shell = items[0]["question"]
        # 每个 crop 都落一道显性占位壳，正文交切图识别，不从文本层取。
        self.assertEqual(shell["type"], "solution")
        self.assertIn("请对照题图录入", shell["stem"])
        self.assertEqual(shell["source"]["question_no"], "1")
        self.assertIn("第 2 题", items[1]["question"]["stem"])
        self.assertEqual(shell["images"][0]["id"], "img_auto_1_0")
        self.assertTrue(items[0]["assets"][0]["data_url"].startswith("data:image/png;base64,"))
        # 框与待审题绑定后写回批次页图：重开批次时框才知道自己「已入池」。
        self.assertEqual(pages[0]["regions"][0]["pending_id"], "p_auto0001")
        self.assertEqual(pages[0]["regions"][1]["pending_id"], "p_auto0002")
        set_pages.assert_called_once_with("B-001", pages)

    def test_shell_is_explicit_placeholder(self) -> None:
        """自动切题壳永远是显性占位，绝不编题干。"""
        shell = ingest_route.auto_split_shell(3, 7, "img_auto_3_6", "模拟1")
        self.assertIn("第 7 题", shell["stem"])
        self.assertIn("请对照题图录入", shell["stem"])
        self.assertEqual(shell["type"], "solution")
        self.assertEqual(shell["images"][0]["id"], "img_auto_3_6")

    def test_no_regions_means_no_pending_questions(self) -> None:
        with mock.patch.object(ingest.page_render, "crop_pdf_regions",
                               return_value=({}, ["没有渲染器"])), \
                mock.patch.object(service, "save_draft") as save, \
                mock.patch.object(service, "set_batch_pages") as set_pages:
            notes = ingest_route.auto_split_pages("无框.pdf", b"%PDF", "B-001", self._pages())
        self.assertEqual(notes, ["没有渲染器"])
        save.assert_not_called()
        set_pages.assert_not_called()

    def test_save_failure_keeps_pages_for_manual_splitting(self) -> None:
        pages = self._pages()
        crops = {1: [{"index": 0, "no": 1, "region": pages[0]["regions"][0],
                      "png": b"\x89PNG", "width": 10, "height": 10}]}
        with mock.patch.object(ingest.page_render, "crop_pdf_regions",
                               return_value=(crops, [])), \
                mock.patch.object(service, "save_draft",
                                  side_effect=RuntimeError("池子满了")), \
                mock.patch.object(service, "set_batch_pages") as set_pages:
            notes = ingest_route.auto_split_pages("模拟1.pdf", b"%PDF", "B-001", pages)
        self.assertTrue(any("自动切图落池失败" in note for note in notes))
        set_pages.assert_not_called()
        self.assertNotIn("pending_id", pages[0]["regions"][0])


class RunJobsScanExpansionTest(unittest.IsolatedAsyncioTestCase):
    """页数只认渲染出来的页面图；PDF 只挂页图，不落题。"""

    async def test_page_only_job_attaches_pages_and_auto_splits(self) -> None:
        pages = _pages(2)
        with mock.patch.object(ingest.page_render, "build_pages",
                               return_value=(pages, [1, 2], [])), \
                mock.patch.object(service, "set_batch_pages") as set_pages, \
                mock.patch.object(ingest, "auto_split_pages") as auto_split, \
                mock.patch.object(ingest.layout_router, "run_scan") as run_scan, \
                mock.patch.object(ingest.whole_prefetch, "start", return_value=None), \
                mock.patch.object(service, "save_draft") as save:
            await ingest.run_ingest_jobs("B-001", [{
                "pending_id": "", "name": "模拟1.pdf", "data": b"%PDF", "page_only": True,
            }])
        set_pages.assert_called_once_with("B-001", pages)
        auto_split.assert_not_called()
        run_scan.assert_not_called()
        save.assert_not_called()

    async def test_auto_regions_are_stripped_from_pages_before_save(self) -> None:
        """build_pages 从文本层算出的自动题块框不许进新批次：手动框选从零开始。"""
        pages = _pages(1)
        pages[0].update({
            "width": 1654,
            "height": 2339,
            "regions": [{"no": 1, "x": 10.0, "y": 20.0, "w": 300.0, "h": 120.0}],
        })
        with mock.patch.object(ingest.page_render, "build_pages",
                               return_value=(pages, [1], [])), \
                mock.patch.object(service, "set_batch_pages") as set_pages, \
                mock.patch.object(ingest, "auto_split_pages") as auto_split, \
                mock.patch.object(ingest.layout_router, "run_scan") as run_scan, \
                mock.patch.object(ingest.whole_prefetch, "start", return_value=None), \
                mock.patch.object(service, "save_draft") as save:
            await ingest.run_ingest_jobs("B-009", [{
                "pending_id": "", "name": "区域卷.pdf", "data": b"%PDF", "page_only": True,
            }])
        saved_pages = set_pages.call_args.args[1]
        self.assertNotIn("regions", saved_pages[0])
        self.assertEqual(saved_pages[0]["page"], 1)
        auto_split.assert_not_called()
        run_scan.assert_not_called()
        save.assert_not_called()

    async def test_page_skip_notes_reach_the_batch_log(self) -> None:
        """整页跳过要带页号与原因进批次流水，不能只在内存里判完就丢。"""
        pages = _pages(2)
        note = "第 2 页按答题卡页跳过自动切题（页图保留）"
        with mock.patch.object(ingest.page_render, "build_pages",
                               return_value=(pages, [1, 2], [note])), \
                mock.patch.object(service, "set_batch_pages"), \
                mock.patch.object(ingest, "auto_split_pages", return_value=[]), \
                mock.patch.object(ingest, "save_route") as save_route:
            await ingest.run_ingest_jobs("B-010", [{
                "pending_id": "", "name": "答题卡卷.pdf", "data": b"%PDF",
                "page_only": True,
            }])
        route_text = str([call.args[2] for call in save_route.call_args_list])
        self.assertIn("答题卡页", route_text)
        self.assertIn("第 2 页", route_text)

    async def test_page_render_failure_keeps_job_alive(self) -> None:
        """页图渲染抛错不许带崩整份作业：流水照样落账，提示老师重新拖入。"""
        with mock.patch.object(ingest.page_render, "build_pages",
                               side_effect=RuntimeError("渲染器炸了")), \
                mock.patch.object(ingest.page_render, "pdf_text_health",
                                  return_value={}), \
                mock.patch.object(ingest, "save_route") as save_route:
            await ingest.run_ingest_jobs("B-011", [{
                "pending_id": "", "name": "坏页.pdf", "data": b"%PDF",
                "page_only": True,
            }])
        route_text = str([call.args[2] for call in save_route.call_args_list])
        self.assertIn("原卷页图没渲染出来", route_text)

    async def test_renderer_missing_still_saves_nothing(self) -> None:
        with mock.patch.object(ingest.page_render, "build_pages",
                               return_value=([], [], [])), \
                mock.patch.object(service, "set_batch_pages") as set_pages, \
                mock.patch.object(ingest, "auto_split_pages") as auto_split, \
                mock.patch.object(service, "save_draft") as save:
            await ingest.run_ingest_jobs("B-002", [{
                "pending_id": "", "name": "无渲染器.pdf", "data": b"%PDF", "page_only": True,
            }])
        set_pages.assert_not_called()
        auto_split.assert_not_called()
        save.assert_not_called()

    async def test_legacy_scan_placeholder_is_cleaned_after_pages_attach(self) -> None:
        """P1：页图挂上以后按**整批**清「正在解析」占位行，不再只删作业自带的那一条。

        单删一条会漏掉并行/重跑留下的其他占位行，池子里于是多出一行坏题
        （2026-12-08 事故：一批 10 题读出 11 行、待审永不归零）。
        """
        pages = _pages(1)
        with mock.patch.object(
                ingest, "_items_from_file",
                new=mock.AsyncMock(return_value=([], [], "pdf", "", True))), \
                mock.patch.object(ingest.page_render, "build_pages",
                                  return_value=(pages, [1], [])), \
                mock.patch.object(service, "set_batch_pages") as set_pages, \
                mock.patch.object(ingest, "prune_parse_placeholders",
                                  return_value=1) as prune, \
                mock.patch.object(service, "save_draft") as save:
            await ingest.run_ingest_jobs("B-003", [{
                "pending_id": "p_placeholder02", "name": "老占位.pdf", "data": b"%PDF",
            }])
        set_pages.assert_called_once_with("B-003", pages)
        prune.assert_called_once_with("B-003")
        save.assert_not_called()

    async def test_non_scan_documents_are_replaced_in_place(self) -> None:
        documents = [ingest._placeholder("真题一道"), ingest._placeholder("真题两道")]
        saved: list[dict[str, Any]] = []

        def capture(items: Any, **_kwargs: Any) -> dict[str, Any]:
            saved.extend(items)
            return {"saved_ids": ["p_x"]}

        with mock.patch.object(
                ingest, "_items_from_file",
                new=mock.AsyncMock(return_value=(documents, [], "docx", "源文本", False))), \
                mock.patch.object(ingest.page_render, "build_pages",
                                  return_value=([], [1, 1], [])), \
                mock.patch.object(service, "save_draft", side_effect=capture):
            await ingest.run_ingest_jobs("B-004", [{
                "pending_id": "p_placeholder03", "name": "卷子.docx", "data": b"PK",
            }])

        self.assertEqual(len(saved), 2)
        self.assertEqual([item["question"]["stem"] for item in saved], ["真题一道", "真题两道"])
        self.assertEqual(saved[0]["pending_id"], "p_placeholder03")

    async def test_scanned_word_lands_a_placeholder_question(self) -> None:
        saved: list[dict[str, Any]] = []

        def capture(items: Any, **_kwargs: Any) -> dict[str, Any]:
            saved.extend(items)
            return {"saved_ids": ["p_scan01"]}

        with mock.patch.object(
                ingest_media, "extract_docx_document_full",
                return_value=DocxExtract(
                    "", ["整页扫描图：按页面图处理"], True)), \
                mock.patch.object(ingest.page_render, "build_pages",
                                  return_value=([], [], [])), \
                mock.patch.object(service, "save_draft", side_effect=capture):
            await ingest.run_ingest_jobs("B-005", [{
                "pending_id": "p_placeholder04", "name": "扫描样卷.docx", "data": b"PK",
            }])

        self.assertEqual(len(saved), 1, "扫描 Word 不许交空批次")
        self.assertEqual(saved[0]["pending_id"], "p_placeholder04")
        self.assertIn("整页扫描件", saved[0]["question"]["stem"])


if __name__ == "__main__":
    unittest.main()
