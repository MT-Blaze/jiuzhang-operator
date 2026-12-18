# -*- coding: utf-8 -*-
"""PDFium 原生崩溃隔离（2026-12-07 卡）：子进程崩了，主进程不许陪葬。

判据：
- 渲染/文本层体检/行坐标/按框裁图四个入口都在子进程里跑，主进程只收结果；
- 子进程非 0 退出 → 降级出空结果 + `pdf_crash` 成因，其它文件照跑；
- 崩溃现场至少留下退出码/页码；Windows 事件日志里有异常码/偏移就一并带上；
- 真实 PDF 走子进程仍能出页图、裁图，行为与旧实现一致。

运行：`.venv/Scripts/python.exe -m unittest tests.test_ingest_pdf_crash`
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import config  # noqa: E402
from app.core.ingest import service as ingest  # noqa: E402
from app.core.ingest.render import pdf_isolation  # noqa: E402
from app.core.ingest.render import service as page_render  # noqa: E402
from app.core.pending import db as pending_db  # noqa: E402
from app.core.pending import service  # noqa: E402

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
EVENT_ZH = (
    "日志名称:          Application\r\n"
    "来源:            Application Error\r\n"
    "错误应用程序名称: python.exe, 版本: 3.14.6.0\r\n"
    "错误模块名称: pdfium.dll, 版本: 150.0.7869.0\r\n"
    "异常代码: 0x80000003\r\n"
    "错误偏移量: 0x0000000000123abc\r\n"
)
EVENT_EN = (
    "Faulting application name: python.exe\r\n"
    "Faulting module name: pdfium.dll, version: 150.0.7869.0\r\n"
    "Exception code: 0xc0000005\r\n"
    "Fault offset: 0x0000000000045678\r\n"
)


def _crash(operation: str = "pages", **extra) -> pdf_isolation.PdfCrash:
    data = {"returncode": 3, "stderr": "boom", "page_no": 2}
    data.update(extra)
    return pdf_isolation.PdfCrash(operation, **data)


class PdfCrashRecordTest(unittest.TestCase):
    """崩溃现场：人话、退出码、页码、事件日志异常码/偏移。"""

    def test_note_says_pdfium_crashed_and_text_is_lost(self) -> None:
        crash = _crash()
        self.assertIn("pdfium 崩了", crash.note())
        self.assertIn("这一页抽不出文字", crash.note())
        self.assertIn("3", crash.note())
        self.assertIn("第 2 页", crash.detail())
        self.assertIn("pdf_crash", crash.detail())
        self.assertEqual(crash.as_dict()["code"], "pdf_crash")
        self.assertEqual(crash.as_dict()["page_no"], 2)

    def test_timeout_is_marked_without_lying_about_exit_code(self) -> None:
        crash = pdf_isolation.PdfCrash("pages", timed_out=True)
        self.assertIn("超时", crash.note())
        self.assertIn("超时", crash.detail())

    def test_event_log_chinese_and_english_records_are_parsed(self) -> None:
        zh = pdf_isolation.parse_event_text(EVENT_ZH)
        self.assertEqual(zh.get("exception_code"), "0x80000003")
        self.assertEqual(zh.get("fault_offset"), "0x0000000000123abc")
        self.assertIn("pdfium.dll", zh.get("module", ""))
        en = pdf_isolation.parse_event_text(EVENT_EN)
        self.assertEqual(en.get("exception_code"), "0xc0000005")
        self.assertEqual(en.get("fault_offset"), "0x0000000000045678")

    def test_unrelated_event_is_ignored(self) -> None:
        self.assertEqual(pdf_isolation.parse_event_text("错误模块名称: ntdll.dll"), {})


class _IsolatedPdf(unittest.TestCase):
    """临时数据目录：页图资产不写进老师真实工作区。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._saved_env = os.environ.get("JZO_DATA_DIR")
        self._saved_ws = config.settings.workspace_id
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        config.settings.workspace_id = None
        self.addCleanup(self._restore)
        self.addCleanup(self._settle_dedupe_threads)

    def _settle_dedupe_threads(self, timeout: float = 20.0) -> None:
        stragglers = [t for t in threading.enumerate()
                      if getattr(t, "name", "") == "jzo-dedupe-warm"]
        deadline = time.monotonic() + timeout
        for thread in stragglers:
            thread.join(max(0.1, deadline - time.monotonic()))
        alive = [thread.name for thread in stragglers if thread.is_alive()]
        if alive:
            self.fail(f"后台初查线程未在 {timeout} 秒内收口：{alive}")

    def _restore(self) -> None:
        if self._saved_env is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = self._saved_env
        config.settings.workspace_id = self._saved_ws
        self.tmp.cleanup()


class PdfCrashDegradeTest(_IsolatedPdf):
    """子进程非 0 退出：四个入口都降级并回调 pdf_crash，不让异常冒到主循环。"""

    def setUp(self) -> None:
        super().setUp()
        if page_render._pdfium is None:
            self.skipTest("本机没装 pypdfium2")
        patcher = mock.patch.object(pdf_isolation, "_execute", side_effect=_crash())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_render_crashes_into_empty_pages_and_records(self) -> None:
        seen = []
        entries, warnings = page_render._pdf_pages_builtin(
            b"%PDF-1.7", on_crash=seen.append)
        self.assertEqual(entries, [])
        self.assertEqual(len(seen), 1)
        self.assertIn("pdfium 崩了", warnings[0])
        self.assertEqual(seen[0].page_no, 2)

    def test_text_health_and_page_lines_degrade_quietly(self) -> None:
        seen = []
        health = page_render.pdf_text_health(b"%PDF-1.7", on_crash=seen.append)
        self.assertFalse(health["has_text_layer"])
        self.assertEqual(health["pages"], 0)
        self.assertEqual(len(seen), 1)
        lines = page_render.pdf_page_lines(b"%PDF-1.7", on_crash=seen.append)
        self.assertEqual(lines, [])
        self.assertEqual(len(seen), 2)

    def test_crop_crashes_into_empty_crops_and_records(self) -> None:
        seen = []
        crops, warnings = page_render.crop_pdf_regions(
            b"%PDF-1.7",
            [{"page": 1, "width": 1654, "height": 2339,
              "regions": [{"no": 1, "x": 10, "y": 10, "w": 100, "h": 80}]}],
            on_crash=seen.append)
        self.assertEqual(crops, {})
        self.assertEqual(len(seen), 1)
        self.assertIn("pdfium 崩了", warnings[0])


class PdfChildRealRunTest(_IsolatedPdf):
    """真实 PDF 仍走子进程出页图与裁图：隔离不是「把功能关掉」。"""

    @staticmethod
    def _blank_pdf() -> bytes:
        pdfium = page_render._pdfium
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "blank.pdf"
            document = pdfium.PdfDocument.new()
            try:
                document.new_page(595, 842)
                document.save(str(source))
            finally:
                document.close()
            return source.read_bytes()

    def test_render_and_crop_work_through_the_child_process(self) -> None:
        if page_render._pdfium is None:
            self.skipTest("本机没装 pypdfium2")
        data = self._blank_pdf()
        entries, warnings = page_render._pdf_pages_builtin(data)
        self.assertEqual(warnings, [])
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["page"], 1)
        raw = (pending_db.pending_assets_dir() / entries[0]["name"]).read_bytes()
        self.assertTrue(raw.startswith(PNG_SIGNATURE))
        crops, crop_warnings = page_render.crop_pdf_regions(data, [{
            "page": 1, "width": entries[0]["width"], "height": entries[0]["height"],
            "regions": [{"no": 1, "x": 100, "y": 120, "w": 500, "h": 300}]}])
        self.assertEqual(crop_warnings, [])
        self.assertEqual(len(crops.get(1) or []), 1)
        self.assertTrue(crops[1][0]["png"].startswith(PNG_SIGNATURE))

    def test_health_runs_in_child_and_reports_one_page(self) -> None:
        if page_render._pdfium is None:
            self.skipTest("本机没装 pypdfium2")
        health = page_render.pdf_text_health(self._blank_pdf())
        self.assertEqual(health["pages"], 1)
        self.assertFalse(health["has_text_layer"])

    @staticmethod
    def _text_pdf(text: str) -> bytes:
        """最小单页 PDF：Helvetica 一行英文/ASCII，用来钉文本层体检口径。"""
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = ("BT /F1 12 Tf 72 720 Td (" + escaped + ") Tj ET").encode("latin-1")
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n"
            + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ]
        out = bytearray(b"%PDF-1.4\n")
        offsets = [0]
        for number, body in enumerate(objects, 1):
            offsets.append(len(out))
            out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
        for offset in offsets[1:]:
            out += f"{offset:010d} 00000 n \n".encode()
        out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
                f"startxref\n{xref}\n%%EOF\n").encode()
        return bytes(out)

    def test_watermark_only_text_layer_is_not_a_text_layer(self) -> None:
        r"""组卷站二维码占位串 `{#QQAB...#}` 不算文本层（B-033 扫描卷实测）。"""
        if page_render._pdfium is None:
            self.skipTest("本机没装 pypdfium2")
        watermark = self._text_pdf(
            "{#{QQABQYiAogAIQJIAARhCAQHSCgEQkAAACYoOhAAQoAAAyRFABAA=}#}")
        health = page_render.pdf_text_health(watermark)
        self.assertEqual(health["pages"], 1)
        self.assertEqual(health["text_chars"], 0)
        self.assertFalse(health["has_text_layer"])
        real = page_render.pdf_text_health(self._text_pdf("1. Given set A={1,2}, find its subsets."))
        self.assertTrue(real["has_text_layer"])


class PdfWorkerNonZeroExitTest(_IsolatedPdf):
    """真起一个非 0 退出的子进程：走的是真 subprocess，不是打桩 _execute。"""

    def test_real_child_exit_is_caught_and_recorded(self) -> None:
        if page_render._pdfium is None:
            self.skipTest("本机没装 pypdfium2")
        script = Path(self.tmp.name) / "crash_worker.py"
        script.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
        seen = []
        with mock.patch.object(pdf_isolation, "WORKER_SCRIPT", script):
            entries, warnings = page_render._pdf_pages_builtin(
                b"%PDF-1.7", on_crash=seen.append)
        self.assertEqual(entries, [])
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].returncode, 3)
        self.assertIn("pdfium 崩了", warnings[0])
        self.assertIn("退出码", warnings[0])


class PdfCrashIngestTest(_IsolatedPdf, unittest.IsolatedAsyncioTestCase):
    """一份文件崩了只记 pdf_crash，同一批里后面的文件照常落池。"""

    def _placeholder_batch(self, name: str) -> tuple[str, str]:
        result = service.save_draft(
            [{"question": ingest._placeholder(f"（正在解析：{name}）")}],
            source_name=name, origin="ingest")
        return result["batch_id"], result["saved_ids"][0]

    async def test_crash_marks_pdf_crash_and_keeps_processing_next_file(self) -> None:
        batch_id, pending_id = self._placeholder_batch("崩坏卷.pdf")
        text = "1. 求 $x+1=2$ 的解。\n答案：$x=1$。\n".encode("utf-8")
        with mock.patch.object(pdf_isolation, "_execute", side_effect=_crash()), \
                mock.patch.object(page_render, "_pdf_pages_pdftoppm",
                                  return_value=([], [])):
            await ingest.run_ingest_jobs(batch_id, [
                {"pending_id": "", "name": "崩坏卷.pdf",
                 "data": b"%PDF-1.7", "page_only": True},
                {"pending_id": pending_id, "name": "续跑卷.md",
                 "data": text, "page_only": False},
            ])
        route = service.read_batch_route(batch_id)
        failures = route.get("failures") or []
        self.assertEqual(len(failures), 1, "渲染与体检两次崩溃按 file+step 合成一条账")
        entry = failures[0]
        self.assertEqual(entry["file"], "崩坏卷.pdf")
        self.assertEqual(entry["step"], "pdf_crash")
        self.assertEqual(entry.get("code"), "pdf_crash")
        self.assertEqual(entry["page_no"], 2)
        self.assertIn("pdfium 崩了", entry["reason"])
        self.assertIn("这一页抽不出文字", entry["reason"])
        self.assertIn("退出码", entry["detail"])
        self.assertTrue(route.get("done"), "崩溃批次也必须收口，前端才能收摊")
        items = service.list_batch_questions(batch_id)["items"]
        stems = [str((item.get("question") or {}).get("stem") or "") for item in items]
        self.assertTrue(any("求" in stem for stem in stems),
                        "前一份崩了，同一批的后一份必须继续落池")
        self.assertFalse(any("正在解析" in stem for stem in stems),
                         "续跑文件已替换占位题")

    async def test_success_text_file_has_no_pdf_crash_trace(self) -> None:
        """反证：没崩的文件不许挂 pdf_crash 痕。"""
        batch_id, pending_id = self._placeholder_batch("正常卷.md")
        text = "1. 求 $x-1=0$ 的解。\n".encode("utf-8")
        await ingest.run_ingest_jobs(batch_id, [{
            "pending_id": pending_id, "name": "正常卷.md",
            "data": text, "page_only": False,
        }])
        route = service.read_batch_route(batch_id)
        self.assertNotIn("pdf_crash", [entry.get("step")
                                       for entry in route.get("failures") or []])
        self.assertTrue(route.get("done"))


if __name__ == "__main__":
    unittest.main()