"""云端 AI OCR 整页配图：bbox 标记 → 原卷页图裁图 → 题卡挂图（B-191 第 8 题病根）。

云端整页转写只给文字时，题图（几何图/统计图）没有可落盘资产，题卡只剩 [图: …] 文本；
现在转写约定在 `![图: 描述](bbox:x0,y0,x1,y1)` 里带页内框，回填前从原卷页图裁出
并走与 MinerU 路径同一套 `attach_stem_images` 挂图件。
运行：``.venv/Scripts/python.exe -m unittest tests.test_vision_whole_figures``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:
    import sys as _sys
    import pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import io
import unittest
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from app.core.ingest.recognize import (page_verify, vision_whole, whole_anchor,
                                       shared as recognize_shared)


def _page_png() -> bytes:
    """400×600 白页，中间画一个 160×180 的黑色方框当几何配图。"""
    image = Image.new("RGB", (400, 600), "white")
    for x in range(80, 240):
        image.putpixel((x, 120), (0, 0, 0))
        image.putpixel((x, 299), (0, 0, 0))
    for y in range(120, 300):
        image.putpixel((80, y), (0, 0, 0))
        image.putpixel((239, y), (0, 0, 0))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class BBoxRefTest(unittest.TestCase):
    def test_parse_plain_and_page_stamped_refs(self) -> None:
        self.assertEqual(vision_whole._parse_box_ref("bbox:200,300,600,700"),
                         (0, (0.2, 0.3, 0.6, 0.7)))
        self.assertEqual(vision_whole._parse_box_ref("bbox:2:200,300,600,700"),
                         (2, (0.2, 0.3, 0.6, 0.7)))

    def test_float_coordinates_and_reversed_corners_are_tolerated(self) -> None:
        self.assertEqual(vision_whole._parse_box_ref("bbox:3:0.6,0.7,0.2,0.3"),
                         (3, (0.2, 0.3, 0.6, 0.7)))

    def test_bad_boxes_are_rejected(self) -> None:
        for ref in ("", "bbox:100,200,300", "bbox:2000,0,3000,3000",
                    "bbox:100,100,105,105", "bbox:0,0,1000,1000"):
            with self.subTest(ref=ref):
                self.assertIsNone(vision_whole._parse_box_ref(ref))

    def test_page_of_ref_finds_the_page_that_mentions_it(self) -> None:
        ref = "bbox:200,200,600,500"
        pages = [(1, "7. 题干"), (3, "8. 如图\n![图: 正方体](%s)" % ref)]
        self.assertEqual(vision_whole._page_of_ref(ref, pages), 3)
        self.assertEqual(vision_whole._page_of_ref("bbox:1,1,2,2", pages), 0)


class CropFigureTest(unittest.TestCase):
    def test_crop_returns_smaller_png_inside_box(self) -> None:
        raw = vision_whole._crop_figure_bytes(_page_png(), (0.2, 0.2, 0.6, 0.5))
        self.assertTrue(raw.startswith(b"\x89PNG"))
        crop = Image.open(io.BytesIO(raw))
        self.assertLess(crop.size[0], 300)
        self.assertLess(crop.size[1], 260)
        self.assertGreaterEqual(crop.size[0], 150)
        self.assertGreaterEqual(crop.size[1], 170)

    def test_tiny_or_empty_input_returns_empty(self) -> None:
        self.assertEqual(vision_whole._crop_figure_bytes(b"", (0.2, 0.2, 0.6, 0.5)), b"")
        self.assertEqual(
            vision_whole._crop_figure_bytes(_page_png(), (0.5, 0.5, 0.51, 0.51)), b"")


class PadFigureTest(unittest.TestCase):
    """配图留白扩边：紧贴墨迹的裁图补白边；已有留白的幂等跳过。"""

    def test_tight_crop_gets_white_border_and_is_idempotent(self) -> None:
        tight = Image.new("RGB", (100, 80), (30, 120, 200))
        buffer = io.BytesIO()
        tight.save(buffer, format="PNG")
        padded = whole_anchor.pad_figure_bytes(buffer.getvalue())
        image = Image.open(io.BytesIO(padded)).convert("RGB")
        self.assertEqual(image.size, (120, 100), "四周各补 10px 白边")
        self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))
        self.assertEqual(image.getpixel((119, 99)), (255, 255, 255))
        self.assertEqual(image.getpixel((60, 50)), (30, 120, 200))
        self.assertEqual(whole_anchor.pad_figure_bytes(padded), padded,
                         "已有 ≥10px 留白后再次调用必须原样返回")

    def test_already_padded_image_is_untouched(self) -> None:
        canvas = Image.new("RGB", (100, 80), (255, 255, 255))
        for x in range(20, 80):
            for y in range(20, 60):
                canvas.putpixel((x, y), (20, 20, 20))
        buffer = io.BytesIO()
        canvas.save(buffer, format="PNG")
        raw = buffer.getvalue()
        self.assertEqual(whole_anchor.pad_figure_bytes(raw), raw)


class VisionWholeFigureAttachTest(unittest.IsolatedAsyncioTestCase):
    ITEM = {
        "paper_question_no": "8",
        "question_type": "single_choice",
        "stem": ("如图,在棱长为 2 的正方体 $ABCD-A_1B_1C_1D_1$ 中,"
                 "则点 $Q$ 的轨迹长度为（ ）\n\n"
                 "![图: 正方体](bbox:2:200,200,600,500)"),
        "options": ["$\\dfrac{\\pi}{2}$", "$\\pi$", "$2\\pi$", "$3\\pi$"],
        "answer": "C", "analysis": "",
        "score": 5, "figures": ["正方体"], "continues_next": False,
    }

    async def test_bbox_figure_is_cropped_and_attached_before_save(self) -> None:
        page_png = _page_png()
        saved: list[tuple[dict, list]] = []

        async def fake_pages(*_args, **_kwargs):
            return [(2, [self.ITEM])], []

        async def fake_verify(prepared, *_args, **_kwargs):
            return {"pass": len(prepared), "corrected": 0, "uncertain": 0,
                    "mismatch": 0, "skipped": 0, "error": 0, "not_confirmed": 0}

        def fake_save(_item, document, _batch_id, _origin, _failure=None, *, assets=None):
            saved.append((document, list(assets or [])))
            return True

        binding = SimpleNamespace(is_configured=True, api_key="k",
                                  base_url="http://x", model="m", name="测试")
        route: dict = {}
        page_images = [{"page": 2, "name": "p2.png",
                        "uri": "/static/pending/p2.png",
                        "width": 400, "height": 600}]
        with mock.patch.object(vision_whole.ai_center, "resolve_task",
                               return_value=binding), \
                mock.patch.object(vision_whole, "recognize_pages",
                                  side_effect=fake_pages), \
                mock.patch.object(vision_whole, "_page_raw", return_value=page_png), \
                mock.patch.object(page_verify, "verify_many", side_effect=fake_verify), \
                mock.patch.object(recognize_shared, "save_back", side_effect=fake_save):
            outcome = await vision_whole.run(
                "B-FIG", "原卷.pdf", b"%PDF", page_images, route)
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(route["ai_whole"]["figures"], 1)
        document, assets = saved[0]
        stem = document["stem"]
        self.assertIn("![](asset://img_fig_stem_8_0)", stem)
        self.assertNotIn("@@JZOIMG", stem)
        self.assertNotIn("bbox:", stem)
        self.assertIn({"id": "img_fig_stem_8_0", "role": "stem", "uri": ""},
                      document.get("images") or [])
        self.assertEqual([row["id"] for row in assets], ["img_fig_stem_8_0"])
        self.assertTrue(assets[0]["data_url"].startswith("data:image/png;base64,"))


if __name__ == "__main__":
    unittest.main()
