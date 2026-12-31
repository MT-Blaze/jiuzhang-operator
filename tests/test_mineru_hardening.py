"""MinerU 结果加固回归（第一批）：URL/zip 白名单、原件绑定、坏页校验与配图裁剪。

运行：``.venv/Scripts/python.exe -m unittest tests.test_mineru_hardening``

全部用临时目录与 Pillow/pypdfium2 合成的最小 PDF，不联网、不读真实 data/。
覆盖：
- 结果包 URL 域名白名单/非 https/凭据/端口/重定向逐跳重校验；
- zip 成员路径穿越、绝对路径、符号链接、加密、体积与 Markdown 上限；
- ``_origin.pdf`` 缺失降级、像素一致/不一致/页数不一致/损坏；
- 版面块校验（未知类型、空文本、非法 bbox、资产标记、超大页）与坏页回退；
- PDF 配图按版面 bbox 从原 PDF 裁剪、回退计数、占位一一对应。
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import asyncio
import base64
import io
import json
import sys
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image, ImageColor  # noqa: E402

from app.core.ingest.recognize import (  # noqa: E402
    mineru, mineru_badpages, mineru_blocks, mineru_download,
    mineru_extract, mineru_figures, mineru_verify, mineru_whole,
    shared as recognize_shared, whole_anchor)


def _pdf_pages(specs: list[tuple[str, str]]) -> bytes:
    """合成 200×200 最小 PDF；specs=[(底色, 矩形色)]，矩形画在左上 20–120。"""
    images = []
    for background, ink in specs:
        image = Image.new("RGB", (200, 200), ImageColor.getrgb(background))
        ink_rgb = ImageColor.getrgb(ink)
        for x in range(20, 120):
            for y in range(20, 120):
                image.putpixel((x, y), ink_rgb)
        images.append(image)
    buffer = io.BytesIO()
    images[0].save(buffer, format="PDF", resolution=72.0,
                   save_all=len(images) > 1, append_images=images[1:])
    return buffer.getvalue()


def _zip(entries: dict[str, bytes | str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _binding() -> SimpleNamespace:
    return SimpleNamespace(base_url="https://mineru.test", api_key="k",
                           model="mineru")


def _item(number: int, page: int = 1) -> dict:
    return {"id": "p%d" % number, "page_no": page,
            "question": {"stem": "本地题干", "source": {"question_no": str(number)}}}


class ResultUrlGuardTest(unittest.TestCase):
    def test_official_hosts_and_injected_hosts_accepted(self) -> None:
        for url in ("https://cdn-mineru.openxlab.org.cn/out/abc.zip",
                    "https://bucket.oss-cn-beijing.aliyuncs.com/abc.zip",
                    "https://mineru.net/result/abc.zip",
                    "https://sub.mineru.net/abc.zip"):
            self.assertEqual(mineru_download.validate_result_url(url), url)
        self.assertTrue(mineru_download.validate_result_url(
            "https://files.example.org/a.zip", allowed_hosts=["example.org"]))
        self.assertTrue(mineru_download.validate_result_url(
            "https://mineru.test/a.zip", base_url="https://mineru.test/api/v4"))

    def test_rejects_unsafe_url_shapes(self) -> None:
        bad = [
            "http://cdn-mineru.openxlab.org.cn/a.zip",
            "https://user:pass@cdn-mineru.openxlab.org.cn/a.zip",
            "https://cdn-mineru.openxlab.org.cn:8443/a.zip",
            "https://evil.example/a.zip",
            "https://mineru.net.evil.example/a.zip",
            "https://mineru.net/a.zip#frag",
            "https://mineru.net/a.zip\nX-Injected: 1",
            "ftp://mineru.net/a.zip",
            "",
        ]
        for url in bad:
            with self.assertRaises(mineru_download.ResultPackError, msg=url):
                mineru_download.validate_result_url(url)

    def test_loopback_base_url_exemption_is_exact(self) -> None:
        base = "http://127.0.0.1:8123/api/v4"
        self.assertTrue(mineru_download.validate_result_url(
            "http://127.0.0.1:8123/zip", base_url=base))
        with self.assertRaises(mineru_download.ResultPackError):
            mineru_download.validate_result_url("http://127.0.0.1:9999/zip", base_url=base)

    def test_download_markdown_rejects_bad_url_before_network(self) -> None:
        outcome = mineru_download.download_markdown("https://evil.example/a.zip")
        self.assertFalse(outcome["ok"])
        self.assertIn("白名单", outcome["detail"])

    def test_redirect_hop_is_revalidated(self) -> None:
        class _Response:
            status = 302
            reason = "Found"

            def getheader(self, name, default=None):
                return "https://evil.example/next.zip" if name == "Location" else default

            def read(self, _size=0):
                return b""

        class _Conn:
            def request(self, *_args, **_kwargs):
                pass

            def getresponse(self):
                return _Response()

            def close(self):
                pass

        attempt = mineru_download._Attempt(
            "https://cdn-mineru.openxlab.org.cn/a.zip", 1, 1, 0.0,
            lambda: 1.0, None, allowed_hosts=("aliyuncs.com", "openxlab.org.cn", "mineru.net"))
        with mock.patch.object(mineru_download, "_connection", return_value=_Conn()):
            with self.assertRaises(mineru_download.ResultPackError) as caught:
                mineru_download._fetch(attempt, "https://cdn-mineru.openxlab.org.cn/a.zip", 100.0)
        self.assertIn("白名单", str(caught.exception))


class ZipMemberGuardTest(unittest.TestCase):
    PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 16

    def test_rejects_traversal_absolute_and_backslash_members(self) -> None:
        for name in ("../evil.md", "/etc/passwd", "C:/evil.md"):
            blob = _zip({name: b"data"})
            with self.assertRaises(mineru_download.ResultPackError, msg=name):
                mineru_download.pick_package_full(blob)
        fake = mock.Mock()
        fake.infolist.return_value = [SimpleNamespace(
            filename="images\\a.png", flag_bits=0, external_attr=0, file_size=1)]
        with self.assertRaises(mineru_download.ResultPackError):
            mineru_download.validate_zip_members(fake)

    def test_rejects_symlink_and_encrypted_members(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            info = zipfile.ZipInfo("full.md")
            info.external_attr = 0o120777 << 16
            archive.writestr(info, "1. 甲")
        with self.assertRaises(mineru_download.ResultPackError):
            mineru_download.pick_package_full(buffer.getvalue())
        fake = mock.Mock()
        fake.infolist.return_value = [SimpleNamespace(
            filename="full.md", flag_bits=0x1, external_attr=0, file_size=1)]
        with self.assertRaises(mineru_download.ResultPackError):
            mineru_download.validate_zip_members(fake)

    def test_rejects_oversized_markdown(self) -> None:
        blob = _zip({"full.md": "1. " + "甲" * 500})
        with mock.patch.object(mineru_download, "MAX_MARKDOWN_BYTES", 100):
            with self.assertRaises(mineru_download.ResultPackError):
                mineru_download.pick_package_full(blob)

    def test_origin_member_must_be_unique(self) -> None:
        pdf = _pdf_pages([("white", "red")])
        blob = _zip({"full.md": "1. 甲", "_origin.pdf": pdf, "sub/_origin.pdf": pdf})
        package = mineru_download.pick_package_extended(blob)
        self.assertEqual(package["origin_status"], "invalid")
        self.assertIn("不唯一", package["origin_error"])
        single = mineru_download.pick_package_extended(
            _zip({"full.md": "1. 甲", "_origin.pdf": pdf}))
        self.assertEqual(single["origin_status"], "present")
        self.assertEqual(single["origin_pdf"], pdf)

    def test_origin_present_only_when_included(self) -> None:
        pdf = _pdf_pages([("white", "red")])
        blob = _zip({"full.md": "1. 甲", "_origin.pdf": pdf})
        self.assertIsNone(mineru_download.pick_package_extended(
            blob, include_origin=False)["origin_pdf"])
        self.assertEqual(mineru_download.pick_package_extended(blob)["origin_pdf"], pdf)


class OriginVerifyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.source = _pdf_pages([("white", "red"), ("white", "blue")])
        self.same = _pdf_pages([("white", "red"), ("white", "blue")])
        self.diff = _pdf_pages([("white", "black"), ("white", "green")])
        self.one_page = _pdf_pages([("white", "red")])

    def test_same_origin_matches(self) -> None:
        outcome = {"ok": True, "markdown": "1. 甲",
                   "origin_pdf": self.same, "origin_status": "present"}
        result = mineru_verify.validate_outcome_origin(outcome, self.source)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["pages_compared"], 2)

    def test_pixel_mismatch_and_page_count_mismatch(self) -> None:
        outcome = {"ok": True, "markdown": "1. 甲",
                   "origin_pdf": self.diff, "origin_status": "present"}
        result = mineru_verify.validate_outcome_origin(outcome, self.source)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "mismatch")
        self.assertGreater(result["mean_diff"], mineru_verify.MAX_MEAN_DIFF)

        outcome = {"ok": True, "markdown": "1. 甲",
                   "origin_pdf": self.one_page, "origin_status": "present"}
        result = mineru_verify.validate_outcome_origin(outcome, self.source)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "page_count_mismatch")

    def test_missing_origin_degrades_to_warning(self) -> None:
        outcome = {"ok": True, "markdown": "1. 甲"}
        result = mineru_verify.validate_outcome_origin(outcome, self.source)
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "missing")
        self.assertIn("warning", result)

    def test_invalid_or_corrupt_origin_is_untrusted(self) -> None:
        outcome = {"ok": True, "markdown": "1. 甲",
                   "origin_pdf": b"not a pdf", "origin_status": "present"}
        result = mineru_verify.validate_outcome_origin(outcome, self.source)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "error")
        outcome = {"ok": True, "markdown": "1. 甲",
                   "origin_status": "invalid", "origin_error": "体积超出上限"}
        result = mineru_verify.validate_outcome_origin(outcome, self.source)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "invalid")

    def test_fingerprint_tolerance_and_page_cap(self) -> None:
        values = bytes([128] * 48 * 48)
        page = {"page": 1, "width": 200, "height": 200, "grid_w": 48, "grid_h": 48}
        source = {"total_pages": 90, "pages": [dict(page, values=values) for _ in range(80)]}
        origin = {"total_pages": 90, "pages": [dict(page, values=values) for _ in range(80)]}
        result = mineru_verify.compare_fingerprints(source, origin, max_pages=80)
        self.assertTrue(result["ok"])
        self.assertEqual(result["pages_compared"], 80)
        noisy = bytes([128] * (48 * 48 - 20) + [200] * 20)
        origin["pages"][0] = dict(page, values=noisy)
        self.assertTrue(mineru_verify.compare_fingerprints(source, origin, max_pages=80)["ok"])
        bad = bytes([128] * (48 * 48 - 2000) + [255] * 2000)
        origin["pages"][0] = dict(page, values=bad)
        result = mineru_verify.compare_fingerprints(source, origin, max_pages=80)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "mismatch")


class BlockValidationTest(unittest.TestCase):
    def test_bad_blocks_mark_page_rejected(self) -> None:
        layout = [
            {"type": "text", "text": "1. 正常题干", "page_idx": 0, "bbox": [10, 10, 500, 100]},
            {"type": "weird_block", "text": "?" * 10, "page_idx": 0, "bbox": [10, 100, 200, 200]},
            {"type": "equation", "text": "   ", "page_idx": 0, "bbox": [10, 200, 200, 300]},
            {"type": "text", "text": "2. 题干", "page_idx": 0, "bbox": [0, 0, -5, 10]},
            {"type": "text", "text": "![](images/x.png)", "page_idx": 0, "bbox": [0, 0, 5, 5]},
            {"type": "text", "text": "3. 好页", "page_idx": 1, "bbox": [10, 10, 500, 100]},
        ]
        result = mineru_blocks.inspect_layout(layout)
        self.assertTrue(result["available"])
        self.assertEqual([row["page"] for row in result["rejected"]], [1])
        issues = set(result["rejected"][0]["issues"])
        for expected in ("unknown_type", "empty_text", "invalid_bbox", "asset_marker"):
            self.assertIn(expected, issues)
        self.assertTrue(result["pages"][1]["ok"])

    def test_middle_json_shape_and_oversize_page(self) -> None:
        middle = {"pdf_info": [{"page_idx": 2, "layout_dets": [
            {"type": "text", "bbox": [0, 0, 500, 500],
             "lines": [{"spans": [{"content": "x" * (mineru_blocks.MAX_BLOCK_TEXT_CHARS + 5)}]}]},
        ]}]}
        result = mineru_blocks.inspect_layout(middle)
        self.assertEqual(result["rejected"][0]["page"], 3)
        self.assertIn("block_oversize", result["rejected"][0]["issues"])
        self.assertEqual(mineru_blocks.head_numbers("12. 已知\n13、求\n12. 续\n")[:2], [12, 13])

    def test_package_extended_reports_page_checks(self) -> None:
        blob = _zip({
            "full.md": "1. 甲\n2. 乙",
            "content_list.json": json.dumps([
                {"type": "text", "text": "1. 甲", "page_idx": 0, "bbox": [0, 0, 500, 500]},
                {"type": "script", "text": "1. 乙", "page_idx": 1, "bbox": [0, 0, 500, 500]},
            ]),
        })
        package = mineru_download.pick_package_extended(blob)
        self.assertEqual([row["page"] for row in package["page_checks"]["rejected"]], [2])


class WholeOriginBindingTest(unittest.IsolatedAsyncioTestCase):
    async def test_mismatched_origin_fails_whole_and_keeps_placeholder(self) -> None:
        source = _pdf_pages([("white", "red")])
        diff = _pdf_pages([("white", "blue")])
        route: dict = {}
        saved: list = []

        def save(*args, **kwargs):
            saved.append(args)
            return True

        outcome = {"ok": True, "markdown": "1. 甲\n",
                   "origin_pdf": diff, "origin_status": "present"}
        with mock.patch.object(mineru_extract, "extract_batch", return_value=[outcome]), \
                mock.patch.object(mineru_whole.ai_backfill, "mode", return_value="rule"), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save):
            result = await mineru_whole._run_whole(
                "B-001", [_item(1)], [0], _binding(), route, None,
                {"ok": True, "name": "原卷.pdf", "data": source, "pages": 1})
        self.assertFalse(result["ok"])
        self.assertTrue(result["whole"])
        self.assertEqual(saved, [])
        self.assertFalse(route["mineru_bundle_validation"]["ok"])
        self.assertEqual(route["mineru_bundle_validation"]["status"], "mismatch")
        self.assertEqual(len(route["failures"]), 1)
        self.assertIn("原件绑定校验未通过", route["failures"][0]["reason"])

    async def test_missing_origin_warns_and_continues(self) -> None:
        source = _pdf_pages([("white", "red")])
        route: dict = {}
        saved: list = []

        def save(item, document, *_args, **_kwargs):
            saved.append(str((document.get("source") or {}).get("question_no")))
            return True

        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[{"ok": True, "markdown": "1. 甲\n"}]), \
                mock.patch.object(mineru_whole.ai_backfill, "mode", return_value="rule"), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save):
            result = await mineru_whole._run_whole(
                "B-001", [_item(1)], [0], _binding(), route, None,
                {"ok": True, "name": "原卷.pdf", "data": source, "pages": 1})
        self.assertTrue(result["ok"])
        self.assertEqual(saved, ["1"])
        self.assertEqual(route["mineru_bundle_validation"]["status"], "missing")
        self.assertEqual(route["mineru_bundle_validation"]["ok"], True)

    def test_chunk_origin_mismatch_fails_stitch(self) -> None:
        good = _pdf_pages([("white", "red")])
        bad = _pdf_pages([("white", "blue")])
        chunks = [{"data": good, "page_start": 1, "page_end": 1, "pages": 1},
                  {"data": good, "page_start": 2, "page_end": 2, "pages": 1}]
        outcomes = [
            {"ok": True, "markdown": "1. 甲", "origin_pdf": good, "origin_status": "present"},
            {"ok": True, "markdown": "2. 乙", "origin_pdf": bad, "origin_status": "present"},
        ]
        result = mineru_whole.stitch_outcomes(chunks, outcomes)
        self.assertFalse(result["ok"])
        self.assertIn("第 2/2 块", result["detail"])
        self.assertIn("原件绑定校验未通过", result["detail"])
        self.assertFalse(result["bundle_validation"]["ok"])


class BadPageFallbackTest(unittest.IsolatedAsyncioTestCase):
    MARKDOWN = "1. 已知 $x=1$。\n2. 坏页题干\n3. 已知 $z=3$。\n"

    def _checks(self) -> dict:
        return {
            "available": True,
            "pages": [
                {"page": 1, "page_idx": 0, "ok": True, "issues": [], "text": "1. 已知"},
                {"page": 2, "page_idx": 1, "ok": False,
                 "issues": ["unknown_type"], "text": "2. 坏页题干"},
                {"page": 3, "page_idx": 2, "ok": True, "issues": [], "text": "3. 已知"},
            ],
            "rejected": [{"page": 2, "page_idx": 1, "issues": ["unknown_type"]}],
            "warnings": [],
        }

    async def _run(self, fallback: dict, route: dict, saved: list) -> dict:
        def save(item, document, *_args, **_kwargs):
            number = str((document.get("source") or {}).get("question_no") or "")
            saved.append((item.get("id"), number, str(document.get("stem") or "")))
            return True

        outcome = {"ok": True, "markdown": self.MARKDOWN, "page_checks": self._checks()}
        with mock.patch.object(mineru_extract, "extract_batch", return_value=[outcome]), \
                mock.patch.object(mineru_whole.ai_backfill, "mode", return_value="rule"), \
                mock.patch.object(mineru_whole, "region_anchors", return_value={}), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save), \
                mock.patch.object(mineru_badpages, "transcribe_bad_pages",
                                  new=mock.AsyncMock(return_value=fallback)):
            return await mineru_whole._run_whole(
                "B-001", [_item(1), _item(2), _item(3)], [0, 1, 2], _binding(),
                route, None, {"ok": True, "name": "原卷.pdf",
                              "data": _pdf_pages([("white", "red")]), "pages": 3})

    async def test_bad_page_replaced_by_vision_fallback(self) -> None:
        route: dict = {}
        saved: list = []
        fallback = {"ok": True, "pages": [2], "markdown": "2. 回退题干\n", "failures": []}
        result = await self._run(fallback, route, saved)
        self.assertTrue(result["ok"], result)
        self.assertEqual(route["mineru_pages_rejected"][0]["page"], 2)
        self.assertEqual(route["mineru_pages_recovered"], [2])
        self.assertIn(2, [int(number) for _id, number, _stem in saved])
        row = next(entry for entry in saved if entry[1] == "2")
        self.assertIn("回退题干", row[2])
        self.assertNotIn("坏页题干", row[2])
        self.assertTrue(any(entry.get("code") == "mineru_bad_page"
                            for entry in route["failures"]))

    async def test_bad_page_dropped_when_fallback_unavailable(self) -> None:
        route: dict = {}
        saved: list = []
        fallback = {"ok": False, "pages": [], "markdown": "",
                    "reason": "未配置视觉识别(OCR)模型，坏页无法回退转写"}
        result = await self._run(fallback, route, saved)
        self.assertEqual(sorted(entry[1] for entry in saved), ["1", "3"])
        self.assertIn(2, route["missing_question_nos"])
        self.assertEqual(route["mineru_bad_question_nos"], [2])
        self.assertEqual(route["mineru_pages_fallback"]["ok"], False)
        self.assertTrue(any(entry.get("code") == "mineru_bad_page_fallback"
                            for entry in route["failures"]))

    def test_single_question_bad_page_not_trusted(self) -> None:
        from app.core.ingest import service as ingest_service

        binding = _binding()
        bad = {"ok": True, "markdown": "1. 甲",
               "page_checks": self._checks()}
        route: dict = {}
        with mock.patch.object(mineru_whole, "try_whole",
                               new=mock.AsyncMock(return_value=None)), \
                mock.patch.object(mineru.mineru_batching, "extract_in_batches",
                                  return_value=[bad]), \
                mock.patch.object(recognize_shared, "item_image_bytes",
                                  return_value=b"\x89PNG-fake"), \
                mock.patch.object(ingest_service, "build_documents") as build:
            result = asyncio.run(mineru.run("B-001", [_item(1)], [0], binding, route))
        self.assertEqual(result["filled"], 0)
        build.assert_not_called()
        detail = " ".join(str(entry.get("detail") or "") + str(entry.get("reason") or "")
                          for entry in route["failures"])
        self.assertIn("版面校验未过", detail)
        self.assertEqual(route["mineru_pages_rejected"][0]["page"], 2)


class FigureCropTest(unittest.IsolatedAsyncioTestCase):
    def _layout(self) -> list[dict]:
        return [{"path": "images/fig.png", "page_idx": 0,
                 "bbox": [0.1, 0.1, 0.6, 0.6]}]

    def test_placeholder_maps_to_layout_slot(self) -> None:
        stats: dict = {}
        text = mineru_figures.substitute_placeholders(
            "题干\n\n[插图待补: 图1]\n[插图待补: 图2]", self._layout(), stats)
        self.assertIn("![](images/fig.png)", text)
        self.assertIn("[插图待补: 图2]", text)
        self.assertEqual(stats, {"placeholders_resolved": 1, "placeholders_unmatched": 1})
        slots = mineru_figures.figure_slots(self._layout())
        self.assertEqual(slots[0]["slot"], "图1")
        self.assertEqual(slots[0]["page"], 1)

    def test_pdf_crop_session_uses_original_pdf_and_counts_fallback(self) -> None:
        pdf = _pdf_pages([("white", "red")])
        package = {"images/fig.png": b"OLD-PACKAGE-BYTES"}
        session = mineru_figures.PDFCropSession(pdf, self._layout(), package)
        session.apply(package, ["images/fig.png", "images/not-in-layout.png"])
        self.assertNotEqual(package["images/fig.png"], b"OLD-PACKAGE-BYTES")
        image = Image.open(io.BytesIO(package["images/fig.png"]))
        pixel = image.convert("RGB").getpixel((image.size[0] // 2, image.size[1] // 2))
        self.assertGreater(pixel[0], 150)
        self.assertLess(pixel[2], 100)
        diag = session.diagnostics(package)
        self.assertEqual(diag["cropped"], 1)
        self.assertEqual(diag["fallback"], 1)
        self.assertEqual(diag["invalid_bbox"], 1)

    def test_invalid_bbox_falls_back_to_package(self) -> None:
        pdf = _pdf_pages([("white", "red")])
        layout = [{"path": "images/fig.png", "page_idx": 0, "bbox": [0.5, 0.5, 1.5, 0.2]}]
        package = {"images/fig.png": b"ORIGINAL"}
        session = mineru_figures.PDFCropSession(pdf, layout, package)
        session.apply(package, ["images/fig.png"])
        self.assertEqual(package["images/fig.png"], b"ORIGINAL")
        self.assertEqual(session.diagnostics(package)["fallback"], 1)

    async def test_whole_path_crops_figure_from_uploaded_pdf(self) -> None:
        pdf = _pdf_pages([("white", "red")])
        markdown = "1. 如图，已知 $x=1$。\n\n![](images/fig.png)\n"
        outcome = {"ok": True, "markdown": markdown,
                   "images": {"images/fig.png": b"MinerU-OLD-IMAGE"},
                   "layout": self._layout()}
        route: dict = {}
        captured: dict = {}

        def save(_item, document, _batch_id, _origin, _failure=None, *, assets=None):
            captured["document"] = document
            captured["assets"] = list(assets or [])
            return True

        with mock.patch.object(mineru_extract, "extract_batch", return_value=[outcome]), \
                mock.patch.object(mineru_whole.ai_backfill, "mode", return_value="rule"), \
                mock.patch.object(mineru_whole, "region_anchors", return_value={}), \
                mock.patch.object(whole_anchor, "_stem_blacklisted", return_value=False), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save):
            result = await mineru_whole._run_whole(
                "B-001", [_item(1)], [0], _binding(), route, None,
                {"ok": True, "name": "原卷.pdf", "data": pdf, "pages": 1})
        self.assertTrue(result["ok"], result)
        diag = route["mineru_figure_crops"]
        self.assertEqual(diag["source"], "pdf")
        self.assertGreaterEqual(diag["cropped"], 1)
        self.assertEqual(diag["fallback"], 0)
        self.assertEqual(route["mineru_figure_slots"][0]["slot"], "图1")
        assets = captured["assets"]
        self.assertTrue(assets)
        raw = base64.b64decode(assets[0]["data_url"].split(",", 1)[1])
        self.assertNotEqual(raw, b"MinerU-OLD-IMAGE")
        image = Image.open(io.BytesIO(raw)).convert("RGB")
        pixel = image.getpixel((image.size[0] // 2, image.size[1] // 2))
        self.assertGreater(pixel[0], 150)
        self.assertLess(pixel[2], 100)
        corner = image.getpixel((0, 0))
        self.assertGreater(min(corner), 200,
                           "MinerU 配图同样要带白边留白（四周补边后角落应为白）")


if __name__ == "__main__":
    unittest.main()
