"""原卷页扫描规范化（B-057）：2-up 拼版/旋转页 → 正向单页。

判据：

- 双栏拼版（左右两页）无论原扫描旋转多少度，都按正确方向拆成两页、左页在前；
- 普通单页、空白页逐字节不动；旋转单页只转正并裁白边；
- 裁剪保留原像素分辨率（不缩放），去掉页边与中缝；
- 经完整 ``build_pages → pdf_worker → pending_assets`` 链路，页码连续且 URI 可用。

运行：``.venv/Scripts/python.exe -m unittest tests.test_page_normalize``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.ingest.render import page_normalize  # noqa: E402
from app.core.ingest.render import service as page_render  # noqa: E402
from app.core.pending import db as pending_db  # noqa: E402

RED = (200, 25, 25)
BLUE = (25, 25, 200)
INK = (20, 20, 20)


def _image_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _draw_text_lines(draw: ImageDraw.ImageDraw, x0: int, y0: int,
                     count: int = 7, *, step: int = 86) -> int:
    """画左对齐的「文字行」：左缘齐、右缘长短不一，便于判正向。"""
    lengths = [300, 230, 330, 260, 310, 240, 290, 270]
    y = y0
    for index in range(count):
        length = lengths[index % len(lengths)]
        draw.rectangle([x0, y, x0 + length, y + 15], fill=INK)
        draw.rectangle([x0, y + 28, x0 + 205, y + 38], fill=INK)
        y += step
    return y


def _single_page() -> Image.Image:
    """正向单页：左上红标、右下蓝标，正文左对齐。"""
    image = Image.new("RGB", (800, 1130), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle([70, 60, 270, 96], fill=RED)
    _draw_text_lines(draw, 70, 180, 8, step=92)
    draw.rectangle([620, 1030, 730, 1062], fill=BLUE)
    return image


def _spread(width: int = 1200, height: int = 848) -> Image.Image:
    """左右两页的 2-up 拼版：左页红标、右页蓝标，两页都左对齐。"""
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    for x0, color in ((90, RED), (690, BLUE)):
        draw.rectangle([x0 + 110, 46, x0 + 320, 78], fill=color)
        _draw_text_lines(draw, x0, 130, 7, step=84)
    return image


def _color_bbox(image: Image.Image, color: tuple[int, int, int]) -> tuple[int, int, int, int] | None:
    """找指定颜色像素的包围盒；用来判断页面方向与阅读顺序。"""
    arr = np.asarray(image.convert("RGB"))
    mask = ((arr[:, :, 0] > 140) & (arr[:, :, 1] < 100) & (arr[:, :, 2] < 100)) \
        if color == RED else ((arr[:, :, 2] > 140) & (arr[:, :, 0] < 100) & (arr[:, :, 1] < 100))
    ys, xs = np.where(mask)
    if not len(xs):
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


class NormalizeUnitTest(unittest.TestCase):
    def test_01_rotated_spread_splits_into_upright_pages_in_reading_order(self) -> None:
        spread = _spread()
        rotated = spread.rotate(90, expand=True)  # 与 B-057 一致：逆时针 90° 才正向
        outputs = page_normalize.normalize_png(_image_bytes(rotated))
        self.assertEqual(len(outputs), 2)
        self.assertTrue(all(item["changed"] for item in outputs))
        left = Image.open(io.BytesIO(outputs[0]["png"]))
        right = Image.open(io.BytesIO(outputs[1]["png"]))
        for page in (left, right):
            self.assertGreater(page.height, page.width, "拆分后的单页应为竖向")
            self.assertGreater(page.width, 220)
            self.assertGreater(page.height, 500)
        red_left = _color_bbox(left, RED)
        blue_left = _color_bbox(left, BLUE)
        red_right = _color_bbox(right, RED)
        blue_right = _color_bbox(right, BLUE)
        self.assertIsNotNone(red_left, "左页应排第一，带红色页首")
        self.assertIsNone(blue_left, "右页内容不能串进左页")
        self.assertIsNotNone(blue_right, "右页应排第二，带蓝色页首")
        self.assertIsNone(red_right, "左页内容不能串进右页")
        # 红标就在页首（正向）；且未缩放（原宽 210px 保持）。
        x0, y0, x1, y1 = red_left
        self.assertLess(y0, left.height * 0.2)
        self.assertAlmostEqual(x1 - x0 + 1, 210, delta=3)
        # 裁剪掉了外侧白边与中缝：每页宽度明显小于原拼版的一半（600px 以上）。
        self.assertLess(left.width, 500)
        self.assertLess(right.width, 500)

    def test_02_upright_spread_also_splits(self) -> None:
        outputs = page_normalize.normalize_png(_image_bytes(_spread()))
        self.assertEqual(len(outputs), 2)
        first = Image.open(io.BytesIO(outputs[0]["png"]))
        second = Image.open(io.BytesIO(outputs[1]["png"]))
        self.assertIsNotNone(_color_bbox(first, RED))
        self.assertIsNone(_color_bbox(first, BLUE))
        self.assertIsNotNone(_color_bbox(second, BLUE))
        self.assertIsNone(_color_bbox(second, RED))

    def test_03_plain_single_page_unchanged_byte_for_byte(self) -> None:
        raw = _image_bytes(_single_page())
        outputs = page_normalize.normalize_png(raw)
        self.assertEqual(len(outputs), 1)
        self.assertFalse(outputs[0]["changed"])
        self.assertEqual(outputs[0]["png"], raw)
        self.assertEqual((outputs[0]["width"], outputs[0]["height"]), (800, 1130))

    def test_04_blank_page_unchanged(self) -> None:
        raw = _image_bytes(Image.new("RGB", (800, 1130), "white"))
        outputs = page_normalize.normalize_png(raw)
        self.assertEqual(len(outputs), 1)
        self.assertFalse(outputs[0]["changed"])
        self.assertEqual(outputs[0]["png"], raw)

    def test_05_single_page_rotations_are_turned_upright_and_trimmed(self) -> None:
        base = _single_page()
        for turns in (1, 2, 3):
            with self.subTest(turns=turns):
                rotated = base.rotate(90 * turns, expand=True)
                outputs = page_normalize.normalize_png(_image_bytes(rotated))
                self.assertEqual(len(outputs), 1, "单页不能被拆成两页")
                self.assertTrue(outputs[0]["changed"] or turns == 0)
                page = Image.open(io.BytesIO(outputs[0]["png"]))
                red = _color_bbox(page, RED)
                blue = _color_bbox(page, BLUE)
                self.assertIsNotNone(red)
                self.assertIsNotNone(blue)
                self.assertLess(red[1], page.height * 0.25, "红标应回到页首")
                self.assertLess(red[0], page.width * 0.4, "红标应回到页首左侧")
                self.assertGreater(blue[1], page.height * 0.7, "蓝标应回到页尾")
                self.assertGreater(blue[0], page.width * 0.5, "蓝标应回到页尾右侧")
                self.assertLess(page.width, 760, "四周白边已裁掉")
                self.assertLess(page.height, 1100, "上下白边已裁掉")

    def test_06_stacked_two_page_spread_splits_top_bottom(self) -> None:
        canvas = Image.new("RGB", (800, 2260), "white")
        canvas.paste(_single_page(), (0, 0))
        bottom = Image.new("RGB", (800, 1130), "white")
        draw = ImageDraw.Draw(bottom)
        draw.rectangle([70, 60, 270, 96], fill=BLUE)
        _draw_text_lines(draw, 70, 180, 8, step=92)
        canvas.paste(bottom, (0, 1130))
        outputs = page_normalize.normalize_png(_image_bytes(canvas))
        self.assertEqual(len(outputs), 2)
        first = Image.open(io.BytesIO(outputs[0]["png"]))
        second = Image.open(io.BytesIO(outputs[1]["png"]))
        self.assertIsNotNone(_color_bbox(first, RED))
        self.assertIsNone(_color_bbox(first, BLUE))
        self.assertIsNotNone(_color_bbox(second, BLUE))
        self.assertIsNone(_color_bbox(second, RED))


class NormalizePipelineTest(unittest.TestCase):
    """走真实 PDF → pdf_worker → build_pages → pending_assets 链路。"""

    def setUp(self) -> None:
        if page_render._pdfium is None:
            self.skipTest("本机没装 pypdfium2")
        from app.core.config import settings

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"), settings.workspace_id)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        settings.workspace_id = None
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        from app.core.config import settings

        settings.workspace_id = self._saved[1]
        if self._saved[0] is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = self._saved[0]

    def _pdf_bytes(self, *images: Image.Image) -> bytes:
        path = Path(self.tmp.name) / "fixture.pdf"
        first, rest = images[0], list(images[1:])
        if rest:
            first.save(path, "PDF", resolution=200.0, save_all=True, append_images=rest)
        else:
            first.save(path, "PDF", resolution=200.0)
        raw = path.read_bytes()
        path.unlink()
        return raw

    def test_07_spread_pdf_becomes_two_ordered_assets(self) -> None:
        spread = _spread()
        data = self._pdf_bytes(spread.rotate(90, expand=True))
        entries, doc_pages, warnings = page_render.build_pages(
            "B-057样卷.pdf", "pdf", data, "", [])
        self.assertEqual(warnings, [])
        self.assertEqual(doc_pages, [])
        self.assertEqual([entry["page"] for entry in entries], [1, 2])
        created = []
        for entry in entries:
            self.assertTrue(entry["uri"].startswith("/static/pending/pimg_"))
            self.assertNotIn("regions", entry)
            path = pending_db.pending_assets_dir() / entry["name"]
            self.assertTrue(path.is_file(), f"规范化页图没有落盘：{entry['name']}")
            created.append(entry["name"])
            with Image.open(path) as image:
                self.assertEqual((image.width, image.height),
                                 (int(entry["width"]), int(entry["height"])))
                self.assertGreater(image.height, image.width)
        with Image.open(pending_db.pending_assets_dir() / created[0]) as first, \
                Image.open(pending_db.pending_assets_dir() / created[1]) as second:
            self.assertIsNotNone(_color_bbox(first, RED))
            self.assertIsNone(_color_bbox(first, BLUE))
            self.assertIsNotNone(_color_bbox(second, BLUE))
            self.assertIsNone(_color_bbox(second, RED))

    def test_08_plain_pdf_page_stays_full_size_and_unchanged(self) -> None:
        data = self._pdf_bytes(_single_page())
        entries, _doc_pages, warnings = page_render.build_pages(
            "普通卷.pdf", "pdf", data, "", [])
        self.assertEqual(warnings, [])
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["page"], 1)
        self.assertEqual((int(entries[0]["width"]), int(entries[0]["height"])),
                         (800, 1130), "普通单页不裁边、不缩放")
        path = pending_db.pending_assets_dir() / entries[0]["name"]
        raw = path.read_bytes()
        check = page_normalize.normalize_png(raw)
        self.assertEqual(len(check), 1)
        self.assertFalse(check[0]["changed"], "普通单页规范化后应原样交回")

    def test_09_mixed_pdf_keeps_continuous_page_numbers(self) -> None:
        spread = _spread().rotate(90, expand=True)
        second = _single_page().resize(spread.size)
        data = self._pdf_bytes(spread, second)
        entries, _doc_pages, warnings = page_render.build_pages(
            "混合卷.pdf", "pdf", data, "", [])
        self.assertEqual(warnings, [])
        self.assertEqual([entry["page"] for entry in entries], [1, 2, 3])
        self.assertTrue(all(entry.get("name") for entry in entries))
        for entry in entries:
            self.assertTrue((pending_db.pending_assets_dir() / entry["name"]).is_file())


if __name__ == "__main__":
    unittest.main()
