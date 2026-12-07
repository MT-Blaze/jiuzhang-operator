# -*- coding: utf-8 -*-
"""recognize/ 下五个 PDFium 入口的崩溃隔离（2026-12-07 卡）。

背景：08:24:38 那次原生崩溃来自 recognize/ 里直接在 uvicorn 进程里开 PDF 的
路径。本卡把五处入口全部搬进 pdf_worker 子进程（复用 render.pdf_isolation）：

- OCR 切题页图渲染（ocr.detect）；
- 公式文字层坐标（formula._textlayer_spans）；
- 行内位图公式（inline_formula_images.discover）；
- 缺字公式图（missing_math_images.discover）；
- 整卷 MinerU 判页数（mineru_whole.decide_pdf）。

判据：
- 五个入口的生产路径都不再自己开 PdfDocument，也不再 import pypdfium2；
- 真起一个 sys.exit(3) 的子进程：主进程存活、入口退空结果、回调记一次崩溃；
- 真 PDF 走子进程，快照与在主进程里读 PDFium 的结果逐字段一致（改造前后等价）；
- crosspage 第二次裁图也带 on_crash：崩了记 pdf_crash 而不是只留 warning。

运行：.venv/Scripts/python.exe -m unittest tests.test_ingest_pdf_recognize_isolation
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import asyncio
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from app.core.ingest.layout import router as layout_router  # noqa: E402
from app.core.ingest.render import pdf as page_pdf  # noqa: E402
from app.core.ingest.render import pdf_isolation, pdf_jobs  # noqa: E402
from app.core.ingest.render import service as page_render  # noqa: E402
from app.core.ingest.recognize import (  # noqa: E402
    crosspage, formula, inline_formula_images as inline, mineru_whole,
    missing_math_images as mm, ocr, reidentify,
)
from app.core.pending import service as pending_service  # noqa: E402

RECOGNIZE_DIR = Path(page_render.__file__).resolve().parents[1] / "recognize"
ENTRY_FILES = ("ocr.py", "formula.py", "inline_formula_images.py",
               "mineru_whole.py", "missing_math_images.py")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _item_png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (60, 40), "white").save(out, "PNG")
    return out.getvalue()


def _blank_pdf(pages: int = 1) -> bytes:
    """真 PDF：空白页（只验渲染与页数，不需要文字层）。"""
    pdfium = page_render._pdfium
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "blank.pdf"
        document = pdfium.PdfDocument.new()
        try:
            for _ in range(pages):
                document.new_page(595, 842)
            document.save(str(source))
        finally:
            document.close()
        return source.read_bytes()


def _text_pdf() -> bytes:
    """手写最小真 PDF：一页两行纯文本（Helvetica），不依赖外部素材。"""
    content = (b"BT /F1 14 Tf 72 760 Td (1. x = 2 + 3) Tj ET\n"
               b"BT /F1 14 Tf 72 720 Td (2. y <= 5) Tj ET\n")
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]"
        b"/Resources<</Font<</F1 5 0 R>>>>/Contents 4 0 R>>",
        b"<</Length " + str(len(content)).encode() + b">>stream\n" + content + b"endstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += str(index).encode() + b" 0 obj\n" + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 " + str(len(objects) + 1).encode() + b"\n"
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += ("%010d 00000 n \n" % offset).encode()
    out += (b"trailer\n<</Size " + str(len(objects) + 1).encode()
            + b"/Root 1 0 R>>\nstartxref\n" + str(xref).encode() + b"\n%%EOF\n")
    return bytes(out)


class _RealCrashWorker:
    """真子进程崩：临时脚本 sys.exit(3)，走的是真 subprocess，不是打桩 _execute。"""

    def __init__(self, test: unittest.TestCase) -> None:
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        script = Path(self.folder.name) / "crash_worker.py"
        script.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
        self.patcher = mock.patch.object(pdf_isolation, "WORKER_SCRIPT", script)
        self.patcher.start()
        self.stopped = False
        test.addCleanup(self.stop)
        test.addCleanup(self.folder.cleanup)

    def stop(self) -> None:
        if not self.stopped:
            self.stopped = True
            self.patcher.stop()


class NoDirectPdfiumTest(unittest.TestCase):
    """五个入口的源码里不许再自己开文档：PDFium 只在子进程里碰。"""

    def test_entry_sources_do_not_open_documents(self) -> None:
        for name in ENTRY_FILES:
            source = (RECOGNIZE_DIR / name).read_text(encoding="utf-8")
            self.assertNotIn("PdfDocument(", source, name + " 仍在主进程开 PDF")
            self.assertNotIn("import pypdfium2", source, name + " 仍直接 import pypdfium2")

    def test_entries_go_through_the_child_jobs(self) -> None:
        expected = {
            "ocr.py": "pdf_page_pngs",
            "formula.py": "pdf_page_digest",
            "inline_formula_images.py": "pdf_page_digest",
            "missing_math_images.py": "pdf_page_digest",
            "mineru_whole.py": "pdf_page_count",
        }
        for name, api in expected.items():
            source = (RECOGNIZE_DIR / name).read_text(encoding="utf-8")
            self.assertIn(api, source, name + " 没走 " + api)


class OcrCrashTest(unittest.TestCase):
    """OCR 页图渲染崩了：退空版面、记 pdf_crash、后续页/卷照跑。"""

    def setUp(self) -> None:
        if page_render._pdfium is None:
            self.skipTest("本机没装 pypdfium2")
        self.engine = lambda *args, **kwargs: None
        patcher = mock.patch.object(ocr, "_engine", side_effect=lambda *a, **k: self.engine)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_crash_degrades_ocr_and_records_once(self) -> None:
        _RealCrashWorker(self)
        seen: list = []
        layout = ocr.detect("崩坏卷.pdf", b"%PDF-1.7", [{"page": 1}],
                            tier="small", on_crash=seen.append)
        self.assertFalse(layout["ok"])
        self.assertEqual(layout["pages"], {})
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].returncode, 3)
        self.assertIn("pdfium 崩了", layout["detail"])
        self.assertIn("这一页抽不出文字", layout["detail"])
        self.assertTrue(any(row["level"] == "warn" for row in layout["status"]))

    def test_next_page_still_processed_after_a_crash(self) -> None:
        _RealCrashWorker(self)
        seen: list = []
        ocr.detect("崩坏卷.pdf", b"%PDF-1.7", [{"page": 1}], on_crash=seen.append)
        # 主进程还活着：换一份真页图，同一入口照常把这一页切出来。
        rendered = {1: {"png": _item_png(), "width": 60, "height": 40}}
        fixed = {"rows": [{"text": "1. 已知", "x0": 5.0, "y0": 5.0,
                           "x1": 55.0, "y1": 15.0}],
                 "regions": [{"no": 1, "x": 1.0, "y": 2.0, "w": 3.0, "h": 4.0}],
                 "columns": 1, "score": 1, "median": 1.0, "rot": 0}
        with mock.patch.object(page_pdf, "pdf_page_pngs",
                               return_value=(1, rendered, [])), \
                mock.patch.object(ocr, "_orient", return_value=fixed):
            layout = ocr.detect("正常卷.pdf", b"%PDF-1.7", [{"page": 1}])
        self.assertTrue(layout["ok"], layout)
        self.assertEqual(len(layout["pages"].get(1) or []), 1)
        self.assertEqual(layout["engine"], "ocr")


class FormulaCrashTest(unittest.TestCase):
    """公式坐标崩了：这一题退空坐标并记账，别的题照跑。"""

    def setUp(self) -> None:
        if page_render._pdfium is None:
            self.skipTest("本机没装 pypdfium2")
        patcher = mock.patch.object(formula.recognize_shared, "item_image_bytes",
                                   return_value=_item_png())
        patcher.start()
        self.addCleanup(patcher.stop)

    def _context(self) -> tuple[dict, list]:
        item = {"id": "p_crash", "page_no": 1, "question": {"stem": "占位"}}
        pages = [{"page": 1, "width": 1700.0, "height": 2200.0,
                  "regions": [{"pending_id": "p_crash", "no": 1,
                               "x": 0.0, "y": 0.0, "w": 1700.0, "h": 800.0}]}]
        return item, pages

    def test_discover_spans_degrades_and_records(self) -> None:
        _RealCrashWorker(self)
        item, pages = self._context()
        seen: list = []
        spans = formula.discover_spans(item, pages, b"%PDF-1.7", on_crash=seen.append)
        self.assertEqual(spans, [])
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].returncode, 3)
        self.assertIn("pdfium 崩了", seen[0].note())
        self.assertEqual(seen[0].as_dict()["code"], "pdf_crash")

    def test_inline_and_missing_degrade_and_record(self) -> None:
        _RealCrashWorker(self)
        item, pages = self._context()
        seen: list = []
        self.assertEqual(inline.discover(item, pages, b"%PDF-1.7",
                                         on_crash=seen.append), [])
        self.assertEqual(mm.discover(item, pages, b"%PDF-1.7",
                                     on_crash=seen.append), [])
        self.assertEqual([crash.returncode for crash in seen], [3, 3])

    def test_next_question_still_processed_after_a_crash(self) -> None:
        worker = _RealCrashWorker(self)
        item, pages = self._context()
        seen: list = []
        self.assertEqual(formula.discover_spans(item, pages, b"%PDF-1.7",
                                                on_crash=seen.append), [])
        self.assertEqual(len(seen), 1)
        # 主进程还活着：换回正常子进程，下一道题照常出坐标。
        worker.stop()
        snapshot = {"page": 1, "width": 595.0, "height": 842.0,
                    "lines": [{"text": "x = 2", "left": 10.0, "bottom": 10.0,
                               "right": 40.0, "top": 20.0, "missing": 0}],
                    "chars": [["x", [10.0, 10.0, 18.0, 20.0]],
                              [" ", [18.0, 10.0, 22.0, 10.0]],
                              ["=", [22.0, 12.0, 30.0, 18.0]],
                              [" ", [30.0, 10.0, 34.0, 10.0]],
                              ["2", [34.0, 10.0, 40.0, 20.0]]],
                    "char_boxes": [], "has_text": True, "objects": []}
        with mock.patch.object(formula.pdf_render, "pdf_page_digest",
                               return_value=snapshot):
            spans = formula.discover_spans(item, pages, b"%PDF-1.7")
        self.assertEqual(len(spans), 1, spans)
        self.assertIn("x = 2", spans[0]["text"])

    def test_one_child_per_question_not_three(self) -> None:
        item, pages = self._context()
        snapshot = {"page": 1, "width": 595.0, "height": 842.0, "lines": [],
                    "chars": [], "char_boxes": [], "has_text": False, "objects": []}
        with mock.patch.object(formula.pdf_render, "pdf_page_digest",
                               return_value=snapshot) as digest:
            formula.discover_spans(item, pages, b"%PDF-1.7")
        digest.assert_called_once()


class MineruWholeCrashTest(unittest.TestCase):
    """整卷判定崩了：按「读不出」回退单题批送并记 pdf_crash。"""

    def test_decide_pdf_degrades_and_records(self) -> None:
        if page_render._pdfium is None:
            self.skipTest("本机没装 pypdfium2")
        _RealCrashWorker(self)
        seen: list = []
        decision = mineru_whole.decide_pdf("崩坏卷.pdf", b"%PDF-1.7",
                                           on_crash=seen.append)
        self.assertFalse(decision["ok"])
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].returncode, 3)
        self.assertIn("原卷副本读不出", decision["reason"])
        self.assertIn("pdfium 崩了", decision["reason"])

    def test_route_ledger_gets_pdf_crash_entry(self) -> None:
        crash = pdf_isolation.PdfCrash("page_count", 3, stderr="boom", page_no=1)
        route: dict = {}
        mineru_whole._record_pdf_crash(route, crash)
        entry = (route.get("failures") or [])[0]
        self.assertEqual(entry["step"], "pdf_crash")
        self.assertEqual(entry["code"], "pdf_crash")
        self.assertEqual(entry["page_no"], 1)
        self.assertIn("pdfium 崩了", entry["reason"])
        self.assertIn("这一页抽不出文字", entry["reason"])


class CrosspageCrashTest(unittest.TestCase):
    """第二次裁图（跨页续段）崩了：记 pdf_crash，只跳过这一道跨页题。"""

    def _pages(self) -> tuple[list, dict, dict, dict]:
        entries = [
            {"page": 1, "width": 3000, "height": 4739,
             "regions": [{"no": 8, "x": 30, "y": 3980, "w": 2900, "h": 315}]},
            {"page": 2, "width": 3000, "height": 4739, "regions": []},
        ]
        lines = {1: [{"text": "8. 设数集 M", "left": 40, "top": 4000,
                      "right": 2900, "bottom": 4285},
                     {"text": "第1页/共3页", "left": 1200, "top": 4600,
                      "right": 1600, "bottom": 4640}],
                 2: [{"text": "A. 1/3", "left": 40, "top": 150,
                      "right": 300, "bottom": 230},
                     {"text": "9. 下一题", "left": 40, "top": 600,
                      "right": 2900, "bottom": 660}]}
        main_png = b"\x89PNG\r\n\x1a\nmain"
        crops = {1: [{"index": 0, "no": 8,
                      "region": dict(entries[0]["regions"][0]),
                      "png": main_png, "width": 60, "height": 20}]}
        return entries, lines, {1: 1, 2: 1}, crops

    def test_crash_marks_pdf_crash_and_skips_only_that_question(self) -> None:
        if page_render._pdfium is None:
            self.skipTest("本机没装 pypdfium2")
        _RealCrashWorker(self)
        entries, lines, columns, crops = self._pages()
        original = crops[1][0]["png"]
        seen: list = []
        extra, trace, notes = crosspage.stitch_cross_questions(
            "卷.pdf", b"%PDF-1.7", entries, lines, columns, crops,
            on_crash=seen.append)
        self.assertEqual((extra, trace), ({}, {}))
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].returncode, 3)
        self.assertIn("跨页续段裁图失败", " ".join(notes))
        self.assertEqual(crops[1][0]["png"], original, "裁图崩了不许改动原题图")

    def test_route_passes_its_crash_recorder_down(self) -> None:
        from app.core.ingest import route as ingest_route

        seen: dict = {}

        def fake_cross(name, data, pages, lines, columns, crops, on_crash=None):
            seen["on_crash"] = on_crash
            return {}, {}, []

        pages = [{"page": 1, "width": 3000, "height": 4739,
                  "regions": [{"no": 1, "x": 10, "y": 10, "w": 100, "h": 80}]}]
        crops = {1: [{"index": 0, "no": 1, "region": pages[0]["regions"][0],
                      "png": PNG_SIGNATURE, "width": 10, "height": 10}]}
        with mock.patch.object(ingest_route.page_render, "crop_pdf_regions",
                               return_value=(crops, [])), \
                mock.patch.object(ingest_route.crosspage, "stitch_cross_questions",
                                  side_effect=fake_cross), \
                mock.patch.object(pending_service, "save_draft",
                                  return_value={"saved_ids": ["p_auto0001"]}):
            ingest_route.auto_split_pages(
                "卷.pdf", b"%PDF-1.7", "B-001", pages,
                ledger=ingest_route.new_ledger())
        self.assertTrue(callable(seen.get("on_crash")),
                        "crosspage 必须拿到 pdf_crash 记账回调")


class RunScanOnCrashTest(unittest.TestCase):
    """版面调度把 on_crash 透传给 OCR：崩了记在同一个批次账本上。"""

    def test_run_scan_forwards_on_crash(self) -> None:
        callback = lambda crash: None
        with mock.patch.object(ocr, "detect", return_value={"ok": False}) as detect:
            asyncio.run(layout_router.run_scan(
                "卷.pdf", b"", [{"page": 1}], "auto", {"has_text_layer": False},
                {}, on_crash=callback))
        self.assertIs(detect.call_args.kwargs.get("on_crash"), callback)


class ReidentifyCrashLedgerTest(unittest.TestCase):
    """重认路崩了：这道题在 route.failures 里落一条 code=pdf_crash。"""

    def test_pdf_crash_entry_shape_and_dedupe(self) -> None:
        # 批次级已经有一条 pdf_crash（某份文件渲染崩了）：重认的崩溃不许顶掉它。
        route: dict = {"failures": [{
            "file": "崩坏卷.pdf", "page_no": 0, "step": "pdf_crash",
            "reason": "pdfium 崩了", "detail": "整份文件", "retryable": True,
            "code": "pdf_crash"}]}
        crash = pdf_isolation.PdfCrash("page_digest", 3, stderr="boom", page_no=2)
        setter = lambda _b, payload: route.update(payload)
        with mock.patch.object(pending_service, "read_batch_route",
                               return_value=route):
            with mock.patch.object(pending_service, "set_batch_route",
                                   side_effect=setter):
                reidentify._attach_pdf_crash("B-001", "p_test", crash)
                reidentify._attach_pdf_crash("B-001", "p_test", crash)
                reidentify._attach_pdf_crash("B-001", "p_other", crash)
        failures = route["failures"]
        self.assertEqual(len(failures), 3, "文件级一条；两道题各一条；同题不重复")
        self.assertEqual(failures[0]["file"], "崩坏卷.pdf", "批次级崩溃账必须留着")
        mine = [entry for entry in failures if "p_test" in entry["detail"]]
        self.assertEqual(len(mine), 1)
        entry = mine[0]
        self.assertEqual(entry["step"], "pdf_crash")
        self.assertEqual(entry["code"], "pdf_crash")
        self.assertEqual(entry["page_no"], 2)
        self.assertIn("pdfium 崩了", entry["reason"])
        self.assertEqual(len([e for e in failures if "p_other" in e["detail"]]), 1)


class NormalPathRegressionTest(unittest.TestCase):
    """真 PDF 走子进程：快照与主进程读 PDFium 的结果逐字段一致。"""

    def setUp(self) -> None:
        if page_render._pdfium is None:
            self.skipTest("本机没装 pypdfium2")

    def test_child_digest_matches_in_process_pdfium(self) -> None:
        data = _text_pdf()
        digest = page_pdf.pdf_page_digest(data, 1)
        self.assertIsNotNone(digest)
        document = page_render._pdfium.PdfDocument(data)
        try:
            page = document[0]
            try:
                local = pdf_jobs.page_snapshot(page)
            finally:
                page.close()
        finally:
            document.close()
        def plain(value):
            return json.loads(json.dumps(value, ensure_ascii=False))

        for key in ("width", "height", "lines", "chars", "char_boxes",
                    "has_text", "objects"):
            self.assertEqual(plain(digest.get(key)), plain(local.get(key)), key)
        self.assertTrue(digest["lines"], "真 PDF 的文字行不许为空")

    def test_page_pngs_byte_identical_to_in_process_render(self) -> None:
        data = _blank_pdf()
        total, rendered, warnings = page_pdf.pdf_page_pngs(data, [1])
        self.assertEqual((total, warnings), (1, []))
        self.assertTrue(rendered[1]["png"].startswith(PNG_SIGNATURE))
        document = page_render._pdfium.PdfDocument(data)
        try:
            page = document[0]
            try:
                bitmap = page.render(scale=200 / 72.0)
                try:
                    local_png = page_pdf._png_from_bitmap(bitmap)
                finally:
                    bitmap.close()
            finally:
                page.close()
        finally:
            document.close()
        self.assertEqual(rendered[1]["png"], local_png)

    def test_inline_and_missing_snapshot_paths_match_page_paths(self) -> None:
        data = _text_pdf()
        digest = page_pdf.pdf_page_digest(data, 1)
        region = {"no": 1, "x": 0.0, "y": 0.0, "w": 1653.0, "h": 2339.0}
        document = page_render._pdfium.PdfDocument(data)
        try:
            page = document[0]
            try:
                from_page = inline.detect(page, region, 595.0, 842.0, 1653.0, 2339.0)
                missing_page = mm.detect(page, region, 595.0, 842.0, 1653.0, 2339.0)
            finally:
                page.close()
        finally:
            document.close()
        self.assertEqual(
            inline.spans_from_snapshot(digest, region, 595.0, 842.0, 1653.0, 2339.0),
            from_page)
        self.assertEqual(
            mm.spans_from_lines(digest["lines"], region, 595.0, 842.0, 1653.0, 2339.0),
            missing_page)

    def test_textlayer_spans_unchanged_for_real_pdf(self) -> None:
        data = _text_pdf()
        digest = page_pdf.pdf_page_digest(data, 1)
        region = {"no": 1, "x": 0.0, "y": 0.0, "w": 1653.0, "h": 2339.0}
        # 改造前的读法：在主进程里逐字读 textpage，再按同一套规则算 span。
        document = page_render._pdfium.PdfDocument(data)
        try:
            page = document[0]
            try:
                textpage = page.get_textpage()
                try:
                    chars = [[textpage.get_text_range(i, 1),
                              [float(v) for v in textpage.get_charbox(i)]]
                             for i in range(textpage.count_chars())]
                finally:
                    textpage.close()
            finally:
                page.close()
        finally:
            document.close()
        local = formula._spans_from_chars(chars, 595.0, 842.0, region, 1653.0, 2339.0)
        item = {"id": "p_text", "page_no": 1,
                "question": {"stem": "1. x = 2 + 3"}}
        pages = [{"page": 1, "width": 1653.0, "height": 2339.0,
                  "regions": [dict(region, pending_id="p_text")]}]
        with mock.patch.object(formula.recognize_shared, "item_image_bytes",
                               return_value=_item_png()):
            child = formula._textlayer_spans(item, pages, data)
        self.assertEqual(child, local)
        self.assertTrue(child, "真 PDF 的文字层公式坐标不许为空")
        self.assertTrue(any("x = 2 + 3" in str(span.get("text") or "")
                            for span in child), child)

    def test_whole_decision_counts_pages_in_child(self) -> None:
        decision = mineru_whole.decide_pdf("文本卷.pdf", _text_pdf())
        self.assertTrue(decision["ok"])
        self.assertEqual(decision["pages"], 1)


if __name__ == "__main__":
    unittest.main()
