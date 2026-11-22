# -*- coding: utf-8 -*-
"""公式块重认（T6 §4）：坐标→同张题图裁块→送整题座→原位替换。

覆盖：裁块像素边界（太小/越界/坏图不编图）／MinerU 归一化 bbox→像素／
无坐标＝空交整题兜底／席位按 catalog 步骤名分派（云 VLM/本地 VLM/MinerU）／
原位替换两条匹配。PDF 自动解析不走这里；公式专科与组合路已下架。
运行：``.venv/Scripts/python.exe -m unittest tests.test_formula_route``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import io
import unittest
import urllib.error
from unittest import mock

from PIL import Image

from app.core.ai.platform import center as ai_center
from app.core.ingest import registry
from app.core.ingest.recognize import formula


def _png(width: int = 100, height: int = 80) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(out, "PNG")
    return out.getvalue()


def _item(stem: str = "已知 x+1=2，求值。", boxes: list | None = None,
          pending: bool = False) -> dict:
    editor: dict = {}
    if boxes is not None:
        editor["formula_boxes"] = boxes
    if pending:
        editor["formula_pending"] = True
    document: dict = {"type": "solution", "stem": stem,
                      "source": {"question_no": "1"},
                      "images": [{"id": "img1", "role": "stem",
                                  "uri": "/static/pending/p_test0001.png"}]}
    if editor:
        document["extensions"] = {formula.EDITOR_NS: editor}
    return {"id": "p_test0001", "batch_id": "B-001", "page_no": 1,
            "question": document, "assets": [{"name": "p_test0001.png"}]}


def _binding(configured: bool = True) -> ai_center.TaskBinding:
    return ai_center.TaskBinding(
        task="ocr", account_id="acc_0000000001" if configured else "",
        name="测试" if configured else "",
        base_url="https://api.test/v1" if configured else "",
        api_key="fixture" if configured else "",
        model="vision" if configured else "")


class CropTest(unittest.TestCase):
    def test_crop_returns_exact_pixel_block(self) -> None:
        out = formula.crop_png(_png(), [10, 10, 40, 30])
        with Image.open(io.BytesIO(out)) as image:
            self.assertEqual(image.size, (40, 30))

    def test_tiny_or_garbage_crop_is_empty_never_fabricated(self) -> None:
        self.assertEqual(formula.crop_png(_png(), [10, 10, 4, 4]), b"")
        self.assertEqual(formula.crop_png(b"not a png", [0, 0, 50, 50]), b"")

    def test_out_of_bounds_bbox_is_clamped(self) -> None:
        out = formula.crop_png(_png(), [90, 70, 500, 500])
        with Image.open(io.BytesIO(out)) as image:
            self.assertEqual(image.size, (10, 10))


class SpanTest(unittest.TestCase):
    def test_mineru_normalized_bbox_becomes_question_pixels(self) -> None:
        item = _item(boxes=[{"bbox": [0.1, 0.2, 0.5, 0.4], "latex": "x^2"}])
        with mock.patch.object(formula.recognize_shared, "item_image_bytes",
                               return_value=_png()):
            spans = formula.discover_spans(item)
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0]["origin"], "mineru")
        self.assertEqual(spans[0]["bbox"], [10.0, 16.0, 40.0, 16.0])
        self.assertEqual(spans[0]["latex"], "x^2")

    def test_mineru_boxes_win_over_textlayer(self) -> None:
        item = _item(boxes=[{"bbox": [0.1, 0.2, 0.5, 0.4]}])
        with mock.patch.object(formula.recognize_shared, "item_image_bytes",
                               return_value=_png()), \
                mock.patch.object(formula, "_textlayer_spans") as textlayer:
            spans = formula.discover_spans(item, [{"page": 1}], b"%PDF-fake")
        self.assertEqual(spans[0]["origin"], "mineru")
        textlayer.assert_not_called()

    def test_no_coords_means_empty_for_whole_question_fallback(self) -> None:
        with mock.patch.object(formula.recognize_shared, "item_image_bytes",
                               return_value=_png()):
            self.assertEqual(formula.discover_spans(_item()), [])
            self.assertEqual(formula.discover_spans(_item(), [], b""), [])

    def test_no_image_means_no_spans(self) -> None:
        with mock.patch.object(formula.recognize_shared, "item_image_bytes",
                               return_value=b""):
            self.assertEqual(formula.discover_spans(_item()), [])

    def test_span_count_is_capped(self) -> None:
        boxes = [{"bbox": [0.1, 0.1, 0.3, 0.3]} for _ in range(40)]
        with mock.patch.object(formula.recognize_shared, "item_image_bytes",
                               return_value=_png()):
            spans = formula.discover_spans(_item(boxes=boxes))
        self.assertEqual(len(spans), formula.MAX_SPANS)


class DispatchTest(unittest.IsolatedAsyncioTestCase):
    async def test_empty_crop_is_explicit_failure(self) -> None:
        outcome = await formula.dispatch({"plan_recognize": ["ai"]}, b"", _item())
        self.assertFalse(outcome["ok"])
        self.assertIn("裁不出来", outcome["detail"])

    async def test_unknown_seat_is_explicit_not_fake_button(self) -> None:
        entry = {"plan_recognize": ["unknown_seat"], "detail": "该席位暂不支持公式重认。"}
        outcome = await formula.dispatch(entry, b"png", _item())
        self.assertFalse(outcome["ok"])
        self.assertIn("暂不支持", outcome["detail"])
        bare = await formula.dispatch({}, b"png", _item())
        self.assertIn("没有可用的公式重认通道", bare["detail"])

    async def test_cloud_vlm_without_assignment_is_explicit(self) -> None:
        with mock.patch.object(formula.ai_center, "resolve_task",
                               return_value=_binding(False)):
            outcome = await formula.dispatch({"plan_recognize": ["ai"]}, b"png", _item())
        self.assertFalse(outcome["ok"])
        self.assertIn("还没指派", outcome["detail"])

    async def test_cloud_vlm_success_strips_dollars(self) -> None:
        recognize = mock.AsyncMock(return_value={
            "ok": True, "question": {"stem": "$$x^2$$"}})
        with mock.patch.object(formula.ai_center, "resolve_task",
                               return_value=_binding()), \
                mock.patch.object(formula.ai_recognize, "recognize", recognize):
            outcome = await formula.dispatch({"plan_recognize": ["ai"]}, b"png", _item())
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["latex"], "x^2")
        self.assertEqual(recognize.await_args.kwargs["task"], "ocr")

    async def test_cloud_vlm_exception_is_explicit(self) -> None:
        with mock.patch.object(formula.ai_center, "resolve_task",
                               return_value=_binding()), \
                mock.patch.object(formula.ai_recognize, "recognize",
                                  mock.AsyncMock(side_effect=RuntimeError("出网断了"))):
            outcome = await formula.dispatch({"plan_recognize": ["ai"]}, b"png", _item())
        self.assertFalse(outcome["ok"])
        self.assertIn("云端 AI OCR 公式识别失败", outcome["detail"])

    async def test_local_vlm_seat_reuses_single_image_ability(self) -> None:
        ready = {"ok": True, "base_url": "http://127.0.0.1:43210", "token": "tok"}
        with mock.patch.object(formula.vlm_service, "ensure_ready",
                               return_value=ready), \
                mock.patch.object(formula.vlm_local, "recognize_image",
                                  return_value={"ok": True, "latex": "x^3"}) as recognize:
            outcome = await formula.dispatch({"plan_recognize": ["vlm_local"]},
                                             b"png", _item())
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["latex"], "x^3")
        self.assertEqual(recognize.call_args.kwargs["kind"], "formula")

    async def test_local_vlm_unready_is_explicit(self) -> None:
        with mock.patch.object(formula.vlm_service, "ensure_ready",
                               return_value={"ok": False, "detail": "未安装，请点安装"}):
            outcome = await formula.dispatch({"plan_recognize": ["vlm_local"]},
                                             b"png", _item())
        self.assertFalse(outcome["ok"])
        self.assertIn("请点安装", outcome["detail"])

    async def test_mineru_cloud_without_account_is_explicit(self) -> None:
        with mock.patch.object(formula.ai_center, "find_mineru", return_value=None):
            outcome = await formula.dispatch({"plan_recognize": ["mineru"]},
                                             b"png", _item())
        self.assertFalse(outcome["ok"])
        self.assertIn("没有可用的账号", outcome["detail"])

    async def test_mineru_cloud_dispatches_real_channel(self) -> None:
        binding = _binding()
        extract = mock.Mock(return_value={"ok": True, "markdown": "## A=123456,"})
        with mock.patch.object(formula.ai_center, "find_mineru", return_value=binding), \
                mock.patch.object(formula.mineru_extract, "extract", extract):
            outcome = await formula.dispatch({"plan_recognize": ["mineru"]},
                                             b"png", _item())
        self.assertTrue(outcome["ok"])
        self.assertIn("A=123456", outcome["latex"])
        self.assertEqual(extract.call_args.args[2], binding.base_url)

    async def test_mineru_rate_limit_is_explicit(self) -> None:
        error = urllib.error.HTTPError(
            "https://api.test/api/v4/file-urls/batch", 429, "Too Many Requests", None, None)
        with mock.patch.object(formula.ai_center, "find_mineru", return_value=_binding()), \
                mock.patch.object(formula.mineru_extract, "_request", side_effect=error):
            outcome = await formula.dispatch({"plan_recognize": ["mineru"]},
                                             b"png", _item())
        self.assertFalse(outcome["ok"])
        self.assertIn("MinerU", outcome["detail"])
        self.assertIn("429", outcome["detail"])

    async def test_mineru_local_success_strips_dollars(self) -> None:
        ready = {"ok": True, "base_url": "http://127.0.0.1:43211", "token": "tok"}
        with mock.patch.object(formula.mineru_service, "ensure_ready",
                               return_value=ready), \
                mock.patch.object(formula.mineru_local, "parse_image",
                                  return_value={"ok": True, "markdown": "$x^2$"}):
            outcome = await formula.dispatch({"plan_recognize": ["mineru_local"]},
                                             b"png", _item())
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["latex"], "x^2")

class ReplaceTest(unittest.TestCase):
    def test_textlayer_replaces_original_run_in_place(self) -> None:
        span = {"text": "x+1=2", "latex": "", "origin": "textlayer"}
        out = formula.replace_fragment("已知 x+1=2，求值。", span, "x^3")
        self.assertEqual(out, "已知 $x^3$，求值。")

    def test_mineru_matches_known_latex_ignoring_spaces(self) -> None:
        span = {"text": "", "latex": "x^2", "origin": "mineru"}
        out = formula.replace_fragment("已知 $ x^2 $，求值。", span, "x^3")
        self.assertEqual(out, "已知 $x^3$，求值。")

    def test_no_match_returns_none_never_blind_concat(self) -> None:
        span = {"text": "y+2", "latex": "y^2", "origin": "mineru"}
        self.assertIsNone(formula.replace_fragment("已知 $x^2$，求值。", span, "x^3"))

    def test_textlayer_normalized_stem_matches_derived_known(self) -> None:
        # 文字直取已把强数学串归一包 $...$：原串不在题面里，按同规则推已知片段匹配。
        span = {"text": " x > 0", "latex": "", "origin": "textlayer"}
        out = formula.replace_fragment("已知 $x > 0$，求值。", span, "x^3")
        self.assertEqual(out, "已知 $x^3$，求值。")

    def test_textlayer_roundtrip_with_scan_text_normalization(self) -> None:
        from app.core.content import scan_text
        stem = scan_text.text_to_latex("已知 x∈R，求值。")
        span = {"text": "x∈R", "latex": "", "origin": "textlayer"}
        out = formula.replace_fragment(stem, span, "x^3")
        self.assertEqual(out, "已知 $x^3$，求值。")

    def test_textlayer_mismatch_still_returns_none(self) -> None:
        span = {"text": "y+2", "latex": "", "origin": "textlayer"}
        self.assertIsNone(formula.replace_fragment("已知 $x^2$，求值。", span, "x^3"))


if __name__ == "__main__":
    unittest.main()