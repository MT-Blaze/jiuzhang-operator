# -*- coding: utf-8 -*-
"""Word 公式图直送识别：#WORD-IMG-OCR 取图、转 PNG、占位回填与选座失败口径。

钉住：
- B 类 inline 图片按 ``[公式图:N]`` 精确回填；顺序、失败、空 latex、无座都只动自己那一处；
- ``w:object`` 双 rel 必须取 VML 预览（EMF），不取 OLE embeddings；
- 浮动图、OLE 无预览、超限、转 PNG 失败、识别失败一律保留占位并显性告警；
- C 类整页扫描与 D 类复杂排版不送公式图 OCR。

分派全 mock，绝不触真服务。
运行：``.venv/Scripts/python.exe -m unittest tests.test_docx_formula``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import io
import struct
import unittest
import zipfile
import zlib
from unittest import mock

from app.core.ingest.intake import docx_formula
from app.core.ingest.intake import media as intake_media
from app.core.ingest.intake.docx_classify import GraphicObject
from app.core.ingest.intake.text import MAX_IMAGE_BYTES, extract_docx_document_full

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
V = "urn:schemas-microsoft-com:vml"
O = "urn:schemas-microsoft-com:office:office"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def document(body: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="%s" xmlns:m="%s" xmlns:r="%s" xmlns:wp="%s"'
        ' xmlns:a="%s" xmlns:v="%s" xmlns:o="%s"><w:body>%s</w:body></w:document>'
        % (W, M, R, WP, A, V, O, body)
    )


def rels(mapping: dict[str, str]) -> str:
    items = "".join(
        '<Relationship Id="%s"'
        ' Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"'
        ' Target="%s"/>' % (rel_id, target)
        for rel_id, target in mapping.items())
    return '<Relationships xmlns="%s">%s</Relationships>' % (REL_NS, items)


def png_header(width: int, height: int) -> bytes:
    """只带 IHDR 的 PNG 头；分拣只读尺寸，不解码像素。"""
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
            + struct.pack(">II", width, height) + b"\x08\x02\x00\x00\x00"
            + b"\x00\x00\x00\x00")


def real_png(width: int = 2, height: int = 2) -> bytes:
    """真实可解码的 24 位 PNG（Pillow/图像库都能打开）。"""
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


def bmp_1x1() -> bytes:
    """真实可解码的 24 位 BMP，用来钉 Pillow 转 PNG。"""
    row = b"\x00\x00\xff\x00"
    dib = struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 24, 0, 4, 2835, 2835, 0, 0)
    size = 14 + len(dib) + len(row)
    return b"BM" + struct.pack("<IHHI", size, 0, 0, 54) + dib + row


def fake_emf() -> bytes:
    return b"\x01\x00\x00\x00" + b" EMF" + b"\x00" * 100


def docx(body: str, media: dict[str, bytes] | None = None,
         rel_xml: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document(body))
        for name, payload in (media or {}).items():
            archive.writestr(name, payload)
        if rel_xml is not None:
            archive.writestr("word/_rels/document.xml.rels", rel_xml)
    return buffer.getvalue()


def drawing(rel_id: str) -> str:
    return '<w:r><w:drawing><a:blip r:embed="%s"/></w:drawing></w:r>' % rel_id


def object_dual(preview_id: str, ole_id: str) -> str:
    return ('<w:r><w:object><v:shape><v:imagedata r:id="%s"/></v:shape>'
            '<o:OLEObject Type="Embed" ProgID="Equation.DSMT4" r:id="%s"/>'
            '</w:object></w:r>' % (preview_id, ole_id))


def graphic(index: int, **overrides) -> GraphicObject:
    values = dict(index=index, tag="drawing", inline=True, paragraph=1,
                  has_image=True, rel_id="rId%d" % index,
                  media="word/media/image%d.png" % index,
                  width_px=20, height_px=10)
    values.update(overrides)
    return GraphicObject(**values)


class DocxExtractTest(unittest.TestCase):
    def test_b_class_inline_png_is_collected_by_index(self) -> None:
        payload = real_png()
        body = ('<w:p><w:r><w:t>已知函数 f(x)=</w:t></w:r>%s'
                '<w:r><w:t>，求它的值。</w:t></w:r></w:p>' % drawing("rId5"))
        extracted = extract_docx_document_full(
            docx(body, {"word/media/image1.png": payload},
                 rels({"rId5": "media/image1.png"})))
        self.assertIn("[公式图:1]", extracted.text)
        self.assertTrue(extracted.graphics[0].has_image)
        self.assertEqual(extracted.media_by_index[1], payload)
        self.assertTrue(any("图片" in note for note in extracted.warnings))

    def test_object_dual_rel_prefers_vml_preview_over_ole(self) -> None:
        preview = fake_emf()
        ole = b"\xd0\xcf\x11\xe0OLE"
        body = ('<w:p><w:r><w:t>公式</w:t></w:r>%s</w:p>'
                % object_dual("rIdPreview", "rIdOle"))
        extracted = extract_docx_document_full(docx(
            body,
            {"word/media/image1.emf": preview,
             "word/embeddings/oleObject1.bin": ole},
            rels({"rIdPreview": "media/image1.emf",
                  "rIdOle": "embeddings/oleObject1.bin"})))
        item = extracted.graphics[0]
        self.assertEqual(item.rel_id, "rIdPreview")
        self.assertEqual(item.media, "word/media/image1.emf")
        self.assertTrue(item.has_image)
        self.assertEqual(extracted.media_by_index[1], preview)
        self.assertFalse(any("OLE 对象" in note for note in extracted.warnings))

    def test_ole_only_object_is_not_an_image(self) -> None:
        ole = b"\xd0\xcf\x11\xe0OLE"
        body = ('<w:p><w:r><w:t>公式</w:t></w:r><w:r><w:object>'
                '<o:OLEObject Type="Embed" ProgID="Equation.DSMT4" r:id="rIdOle"/>'
                '</w:object></w:r></w:p>')
        extracted = extract_docx_document_full(docx(
            body, {"word/embeddings/oleObject1.bin": ole},
            rels({"rIdOle": "embeddings/oleObject1.bin"})))
        item = extracted.graphics[0]
        self.assertFalse(item.has_image)
        self.assertEqual(item.media, "word/embeddings/oleObject1.bin")
        self.assertEqual(extracted.media_by_index, {})
        self.assertTrue(any("OLE 对象，没有图片预览" in note
                            for note in extracted.warnings))

    def test_scan_and_complex_docx_offer_no_media(self) -> None:
        scan_body = ('<w:p><w:r><w:t>1</w:t></w:r>%s</w:p>'
                     % drawing("rId7"))
        scan = extract_docx_document_full(docx(
            scan_body, {"word/media/image1.png": png_header(1240, 1754)},
            rels({"rId7": "media/image1.png"})))
        self.assertTrue(scan.page_only)
        self.assertEqual(scan.media_by_index, {})

        anchor_body = ('<w:p><w:r><w:t>这是一段足够长的正文，用来证明文字层是好的。</w:t></w:r>'
                       '<w:r><w:drawing><wp:anchor><a:blip r:embed="rId9"/></wp:anchor>'
                       '</w:drawing></w:r></w:p>')
        anchor = extract_docx_document_full(docx(
            anchor_body, {"word/media/image1.png": png_header(80, 30)},
            rels({"rId9": "media/image1.png"})))
        self.assertFalse(anchor.page_only)
        self.assertEqual(anchor.media_by_index, {})
        self.assertNotIn("[公式图:", anchor.text)
        self.assertTrue(any("排版复杂" in note for note in anchor.warnings))


class ToPngTest(unittest.TestCase):
    def test_png_passes_through_unchanged(self) -> None:
        payload = real_png()
        out, reason = docx_formula.to_png(payload)
        self.assertEqual(out, payload)
        self.assertEqual(reason, "")

    def test_bmp_is_converted_to_png(self) -> None:
        out, reason = docx_formula.to_png(bmp_1x1())
        self.assertIsNotNone(out, reason)
        self.assertTrue(out.startswith(b"\x89PNG"))

    def test_emf_failure_returns_reason(self) -> None:
        out, reason = docx_formula.to_png(fake_emf())
        self.assertIsNone(out)
        self.assertTrue(reason)


class FillFormulaImagesTest(unittest.IsolatedAsyncioTestCase):
    async def _fill(self, text: str, graphics: list[GraphicObject],
                    media: dict[int, bytes], entry: dict | None,
                    reason: str = "") -> tuple[str, list[str], dict[str, int]]:
        return await docx_formula.fill_formula_images(
            text, graphics, media, entry, reason)

    async def test_success_fills_in_document_order(self) -> None:
        from app.core.ingest.recognize import formula as formula_recognize

        dispatch = mock.AsyncMock(side_effect=[
            {"ok": True, "latex": "x^2"}, {"ok": True, "latex": "$y_1$"}])
        with mock.patch.object(formula_recognize, "dispatch", new=dispatch):
            text, notes, stats = await self._fill(
                "设 $f(x)=$[公式图:1]，且[公式图:2]。",
                [graphic(1), graphic(2)],
                {1: real_png(), 2: real_png()},
                {"id": "mineru_local", "name": "MinerU 本地", "plan_recognize": ["mineru_local"]})
        self.assertEqual(text, "设 $f(x)=$$x^2$，且$y_1$。")
        self.assertEqual(stats, {"ok": 2, "fail": 0})
        self.assertTrue(any("MinerU" in note and "成功 2 张" in note for note in notes))
        self.assertEqual(dispatch.await_count, 2)

    async def test_ai_seat_caps_at_three_and_replaces_by_index(self) -> None:
        import asyncio

        from app.core.ingest.recognize import formula as formula_recognize

        media = {index: real_png(index + 1, 2) for index in range(1, 6)}
        by_png = {payload: index for index, payload in media.items()}
        active = {"now": 0, "max": 0}

        async def dispatch(_entry, png, _item):
            index = by_png[png]
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
            try:
                await asyncio.sleep(0.03 if index % 2 else 0.01)
                if index == 2:
                    return {"ok": False, "detail": "本张失败"}
                return {"ok": True, "latex": "f_%d" % index}
            finally:
                active["now"] -= 1

        with mock.patch.object(formula_recognize, "dispatch", new=dispatch):
            text, notes, stats = await self._fill(
                "A[公式图:1]B[公式图:2]C[公式图:3]D[公式图:4]E[公式图:5]。",
                [graphic(index) for index in range(1, 6)], media,
                {"id": "cloud_vision", "name": "云 AI OCR",
                 "plan_recognize": ["ai"]})
        self.assertEqual(active["max"], 3, "云 AI 座最多 3 并发")
        self.assertEqual(text, "A$f_1$B[公式图:2]C$f_3$D$f_4$E$f_5$。",
                         "先并发取结果，再按 graphic.index 顺序替换，失败不串位")
        self.assertEqual(stats, {"ok": 4, "fail": 1})
        self.assertTrue(any("第 2 处公式识别失败：本张失败" in note for note in notes))

    async def test_local_vlm_seat_stays_serial(self) -> None:
        import asyncio

        from app.core.ingest.recognize import formula as formula_recognize

        active = {"now": 0, "max": 0}

        async def dispatch(_entry, _png, _item):
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
            try:
                await asyncio.sleep(0.01)
                return {"ok": True, "latex": "x"}
            finally:
                active["now"] -= 1

        with mock.patch.object(formula_recognize, "dispatch", new=dispatch):
            text, _notes, stats = await self._fill(
                "A[公式图:1]B[公式图:2]C[公式图:3]。",
                [graphic(index) for index in range(1, 4)],
                {index: real_png() for index in range(1, 4)},
                {"id": "mineru_local", "name": "本地 MinerU", "plan_recognize": ["mineru_local"]})
        self.assertEqual(active["max"], 1, "本地 MinerU 仍串行单活座")
        self.assertEqual(text, "A$x$B$x$C$x$。")
        self.assertEqual(stats, {"ok": 3, "fail": 0})

    async def test_vector_image_keeps_clarity_warning(self) -> None:
        from app.core.ingest.recognize import formula as formula_recognize

        dispatch = mock.AsyncMock(return_value={"ok": True, "latex": "x"})
        with mock.patch.object(docx_formula, "to_png",
                               return_value=(real_png(), "")), \
                mock.patch.object(formula_recognize, "dispatch", new=dispatch):
            text, notes, stats = await self._fill(
                "求 [公式图:1]。", [graphic(1, media="word/media/image1.wmf")],
                {1: b"\xd7\xcd\xc6\x9a" + b"\x00" * 32},
                {"id": "cloud_vision", "name": "云 AI OCR",
                 "plan_recognize": ["ai"]})
        self.assertEqual(text, "求 $x$。")
        self.assertEqual(stats, {"ok": 1, "fail": 0})
        self.assertTrue(any("600dpi" in note and "粘连" in note for note in notes))
        self.assertTrue(any("已回填 1 张，均待抽检" in note for note in notes))

    async def test_markdown_page_is_rejected_not_stuffed_into_stem(self) -> None:
        from app.core.ingest.recognize import formula as formula_recognize

        dispatch = mock.AsyncMock(side_effect=[
            {"ok": True, "latex": "## A=123456,"},
            {"ok": True, "latex": "```latex\nx^2\n```"},
            {"ok": True, "latex": "![图](https://cdn.test/x.png)"},
            {"ok": True, "latex": "第一行\n第二行"},
            {"ok": True, "latex": "\\begin{equation}x^2\\end{equation}"}])
        with mock.patch.object(formula_recognize, "dispatch", new=dispatch):
            text, notes, stats = await self._fill(
                "求 [公式图:1] [公式图:2] [公式图:3] [公式图:4] [公式图:5]。",
                [graphic(1), graphic(2), graphic(3), graphic(4), graphic(5)],
                {1: real_png(), 2: real_png(), 3: real_png(), 4: real_png(),
                 5: real_png()},
                {"id": "mineru", "name": "MinerU·云端"})
        for index in (1, 2, 3, 4, 5):
            self.assertIn("[公式图:%d]" % index, text)
        self.assertNotIn("##", text)
        self.assertNotIn("```", text)
        self.assertNotIn("https://", text)
        self.assertEqual(stats, {"ok": 0, "fail": 5})
        self.assertTrue(any("Markdown 标题" in note for note in notes))
        self.assertTrue(any("代码围栏" in note for note in notes))
        self.assertTrue(any("图片链接或网址" in note for note in notes))
        self.assertTrue(any("不是单行公式片段" in note for note in notes))
        self.assertTrue(any("整段公式环境" in note for note in notes))

    async def test_dollar_wrapped_single_line_formula_is_accepted(self) -> None:
        from app.core.ingest.recognize import formula as formula_recognize

        dispatch = mock.AsyncMock(return_value={"ok": True, "latex": "$$\\frac{1}{2}$$"})
        with mock.patch.object(formula_recognize, "dispatch", new=dispatch):
            text, notes, stats = await self._fill(
                "求 [公式图:1]。", [graphic(1)], {1: real_png()},
                {"id": "cloud_vision", "name": "云端视觉"})
        self.assertEqual(text, "求 $\\frac{1}{2}$。")
        self.assertEqual(stats, {"ok": 1, "fail": 0})

    async def test_failed_recognition_keeps_placeholder(self) -> None:
        from app.core.ingest.recognize import formula as formula_recognize

        dispatch = mock.AsyncMock(return_value={
            "ok": False, "latex": "", "detail": "显存不足"})
        with mock.patch.object(formula_recognize, "dispatch", new=dispatch):
            text, notes, stats = await self._fill(
                "求 [公式图:1] 的值。", [graphic(1)], {1: real_png()},
                {"id": "mineru_local", "name": "MinerU 本地", "plan_recognize": ["mineru_local"]})
        self.assertIn("[公式图:1]", text)
        self.assertEqual(stats, {"ok": 0, "fail": 1})
        self.assertTrue(any("第 1 处公式识别失败：显存不足" in note for note in notes))

    async def test_empty_latex_is_failure(self) -> None:
        from app.core.ingest.recognize import formula as formula_recognize

        dispatch = mock.AsyncMock(return_value={"ok": True, "latex": "  "})
        with mock.patch.object(formula_recognize, "dispatch", new=dispatch):
            text, notes, stats = await self._fill(
                "求 [公式图:1]。", [graphic(1)], {1: real_png()},
                {"id": "cloud_vision", "name": "云端视觉"})
        self.assertIn("[公式图:1]", text)
        self.assertEqual(stats, {"ok": 0, "fail": 1})
        self.assertTrue(any("识别结果为空" in note for note in notes))

    async def test_no_seat_reports_reason_and_sends_nothing(self) -> None:
        from app.core.ingest.recognize import formula as formula_recognize

        dispatch = mock.AsyncMock()
        with mock.patch.object(formula_recognize, "dispatch", new=dispatch):
            text, notes, stats = await self._fill(
                "求 [公式图:1] 与 [公式图:2]。", [graphic(1), graphic(2)],
                {1: real_png(), 2: real_png()}, None,
                "公式图识别座「mineru_local」未就绪（未安装）")
        self.assertIn("[公式图:1]", text)
        self.assertIn("[公式图:2]", text)
        self.assertEqual(stats, {"ok": 0, "fail": 2})
        self.assertTrue(any("未就绪（未安装）" in note and "2 处保留占位" in note
                            for note in notes))
        dispatch.assert_not_awaited()

    async def test_float_image_is_not_sent(self) -> None:
        from app.core.ingest.recognize import formula as formula_recognize

        dispatch = mock.AsyncMock()
        with mock.patch.object(formula_recognize, "dispatch", new=dispatch):
            text, notes, stats = await self._fill(
                "求 [公式图:1]。", [graphic(1, inline=False)],
                {1: real_png()}, {"id": "mineru_local", "name": "MinerU 本地", "plan_recognize": ["mineru_local"]})
        self.assertIn("[公式图:1]", text)
        self.assertEqual(stats, {"ok": 0, "fail": 1})
        self.assertTrue(any("浮动图片" in note for note in notes))
        dispatch.assert_not_awaited()

    async def test_ole_keeps_placeholder_without_duplicate_warning(self) -> None:
        from app.core.ingest.recognize import formula as formula_recognize

        dispatch = mock.AsyncMock()
        with mock.patch.object(formula_recognize, "dispatch", new=dispatch):
            text, notes, stats = await self._fill(
                "求 [公式图:1]。",
                [graphic(1, has_image=False, media="word/embeddings/oleObject1.bin")],
                {}, {"id": "mineru_local", "name": "MinerU 本地", "plan_recognize": ["mineru_local"]})
        self.assertIn("[公式图:1]", text)
        self.assertEqual(stats, {"ok": 0, "fail": 1})
        self.assertFalse(any("OLE" in note for note in notes),
                         "OLE 警告由分拣给出，这里不重复")
        self.assertTrue(any("失败 1 张" in note for note in notes))
        dispatch.assert_not_awaited()

    async def test_emf_conversion_failure_keeps_placeholder(self) -> None:
        from app.core.ingest.recognize import formula as formula_recognize

        dispatch = mock.AsyncMock()
        with mock.patch.object(formula_recognize, "dispatch", new=dispatch):
            text, notes, stats = await self._fill(
                "求 [公式图:1]。", [graphic(1, media="word/media/image1.emf")],
                {1: fake_emf()}, {"id": "mineru_local", "name": "MinerU 本地", "plan_recognize": ["mineru_local"]})
        self.assertIn("[公式图:1]", text)
        self.assertEqual(stats, {"ok": 0, "fail": 1})
        self.assertTrue(any("EMF 转 PNG 失败" in note for note in notes))
        dispatch.assert_not_awaited()

    async def test_oversize_and_missing_bytes_are_skipped(self) -> None:
        from app.core.ingest.recognize import formula as formula_recognize

        dispatch = mock.AsyncMock()
        big = b"\x89PNG\r\n\x1a\n" + b"\x00" * MAX_IMAGE_BYTES
        with mock.patch.object(formula_recognize, "dispatch", new=dispatch):
            text, notes, stats = await self._fill(
                "求 [公式图:1] 与 [公式图:2]。", [graphic(1), graphic(2)],
                {1: big}, {"id": "mineru_local", "name": "MinerU 本地", "plan_recognize": ["mineru_local"]})
        self.assertIn("[公式图:1]", text)
        self.assertIn("[公式图:2]", text)
        self.assertEqual(stats, {"ok": 0, "fail": 2})
        self.assertTrue(any("超过 8 MiB" in note for note in notes))
        self.assertTrue(any("图片字节缺失" in note for note in notes))
        dispatch.assert_not_awaited()


class IntakePipelineTest(unittest.IsolatedAsyncioTestCase):
    async def test_b_docx_feeds_images_through_dispatch(self) -> None:
        from app.core.ingest.recognize import formula as formula_recognize

        body = ('<w:p><w:r><w:t>1. 已知函数 f(x)=</w:t></w:r>%s'
                '<w:r><w:t>，求它的最小值。</w:t></w:r></w:p>' % drawing("rId5"))
        data = docx(body, {"word/media/image1.png": real_png()},
                    rels({"rId5": "media/image1.png"}))
        dispatch = mock.AsyncMock(return_value={"ok": True, "latex": "x^2"})
        with mock.patch.object(formula_recognize, "dispatch", new=dispatch):
            documents, warnings, kind, text, page_only = \
                await intake_media._items_from_file(
                    "卷.docx", data, {"id": "mineru_local", "name": "MinerU 本地", "plan_recognize": ["mineru_local"]})
        self.assertEqual(kind, "docx")
        self.assertFalse(page_only)
        self.assertIn("$x^2$", text)
        self.assertNotIn("[公式图:", text)
        self.assertTrue(documents)
        self.assertTrue(any("成功 1 张，失败 0 张" in note for note in warnings))
        self.assertTrue(any("已回填 1 张，均待抽检" in note for note in warnings))
        for document in documents:
            editor = (document.get("extensions") or {}).get(docx_formula.EDITOR_NS) or {}
            self.assertTrue(editor.get("formula_pending"),
                            "自动回填成功的 Word 公式统一挂待抽检标记")

    async def test_c_class_never_calls_formula_ocr(self) -> None:
        body = ('<w:p><w:r><w:t>1</w:t></w:r>%s</w:p>' % drawing("rId7"))
        data = docx(body, {"word/media/image1.png": png_header(1240, 1754)},
                    rels({"rId7": "media/image1.png"}))
        fill = mock.AsyncMock()
        with mock.patch.object(docx_formula, "fill_formula_images", new=fill):
            documents, warnings, kind, text, _ = \
                await intake_media._items_from_file("扫描.docx", data)
        fill.assert_not_awaited()
        self.assertEqual(kind, "docx")
        self.assertEqual(text, "")
        self.assertTrue(any("整页扫描件" in str(doc.get("stem")) for doc in documents))

    async def test_d_class_never_calls_formula_ocr(self) -> None:
        body = ('<w:p><w:r><w:t>这是一段足够长的正文，用来证明文字层是好的。</w:t></w:r>'
                '<w:r><w:drawing><wp:anchor><a:blip r:embed="rId9"/></wp:anchor>'
                '</w:drawing></w:r></w:p>')
        data = docx(body, {"word/media/image1.png": real_png()},
                    rels({"rId9": "media/image1.png"}))
        fill = mock.AsyncMock()
        with mock.patch.object(docx_formula, "fill_formula_images", new=fill):
            documents, warnings, kind, text, _ = \
                await intake_media._items_from_file("复杂.docx", data)
        fill.assert_not_awaited()
        self.assertEqual(kind, "docx")
        self.assertNotIn("[公式图:", text)
        self.assertTrue(any("排版复杂" in note for note in warnings))


if __name__ == "__main__":
    unittest.main()
