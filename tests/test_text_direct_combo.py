# -*- coding: utf-8 -*-
"""文字卷原文直取组合路：只补缺字/位图公式，补不动整题兜底。

口径：
1. 无公式题保持原文直取，不送公式座；
2. 行内位图/缺字补回原位后才算 filled；
3. 公式座未就绪只标待核；公式转写失败或回填缺锚点进整题兜底；
4. ``fill_scan_batch(text_direct=True)`` 必须走组合路，不得回落整页 OCR。
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import unittest
from unittest import mock

from app.core.pending import service
from app.core.ingest import route as ingest_route
from app.core.ingest import registry
from app.core.ingest.recognize import (
    combo as recognize_combo, formula as recognize_formula,
    local as recognize_local, router as recognize_router,
    shared as recognize_shared,
)


def item(number: int, pending_id: str = "p1") -> dict:
    return {
        "id": pending_id,
        "question": {
            "type": "solution",
            "stem": "已知 的值",
            "options": [],
            "source": {"question_no": str(number)},
        },
        "assets": [],
    }


def fake_upscale(png: bytes, factor: int = 2) -> bytes:
    return b"png2x" if factor == 2 else b"png%dx" % factor


READY = {"id": "mineru_local", "name": "MinerU·本地",
         "state": "ready", "enabled": True}
SPAN = {"bbox": [0, 0, 10, 10], "origin": "inline_bitmap"}


class ComboFillTest(unittest.IsolatedAsyncioTestCase):
    async def _run(self, items: list[dict], spans_for, dispatch_result=None,
                   seat=None, replace_result=None, dispatch_side_effect=None) -> dict:
        seat = seat or READY
        route = {}
        replacements = []

        def capture(pending, document, batch_id, origin):
            replacements.append(document)
            return True

        dispatch_new = (
            mock.AsyncMock(side_effect=dispatch_side_effect)
            if dispatch_side_effect is not None
            else mock.AsyncMock(return_value=dispatch_result or {"ok": True, "latex": "x^2"}))
        with mock.patch.object(registry, "auto_seats", return_value={
                "auto_image_seat": "mineru_local",
                "auto_formula_seat": "mineru_local"}), \
                mock.patch.object(registry, "entry_state", return_value=seat), \
                mock.patch.object(recognize_local, "probe",
                                  return_value={"bad_indexes": []}), \
                mock.patch.object(recognize_formula, "batch_context",
                                  return_value=([], b"%PDF")), \
                mock.patch.object(recognize_formula, "discover_missing_spans",
                                  side_effect=lambda entry, _pages, _pdf: spans_for(entry)), \
                mock.patch.object(recognize_formula, "crop_png",
                                  return_value=b"png"), \
                mock.patch.object(recognize_formula, "upscale_png",
                                  side_effect=fake_upscale) as upscale, \
                mock.patch.object(recognize_shared, "item_image_bytes",
                                  return_value=b"png"), \
                mock.patch.object(recognize_formula, "dispatch",
                                  new=dispatch_new) as dispatch, \
                mock.patch.object(recognize_formula, "mark_pending",
                                  return_value=True) as mark, \
                mock.patch.object(recognize_combo.missing_math_images,
                                  "replace_fraction", return_value=replace_result
                                  ) as replace_fraction, \
                mock.patch.object(recognize_combo.inline_backfill, "apply",
                                  return_value=("新题干", [], 1)) as inline, \
                mock.patch.object(recognize_shared, "save_back",
                                  side_effect=capture):
            result = await recognize_router.fill_text_batch(
                "B-001", items, "auto", {"bad_indexes": []}, route)
        return {"route": result, "saved": replacements, "dispatch": dispatch,
                "mark": mark, "replace_fraction": replace_fraction,
                "inline": inline, "upscale": upscale}

    async def test_no_formula_question_stays_direct_text(self) -> None:
        outcome = await self._run([item(1)], lambda _item: [])
        self.assertEqual(outcome["route"]["mode"], "auto_combo")
        self.assertIn("原文直取正文", outcome["route"]["note"])
        outcome["dispatch"].assert_not_called()
        self.assertEqual(outcome["saved"], [])

    async def test_inline_formula_backfills_in_place(self) -> None:
        outcome = await self._run([item(1)], lambda _item: [SPAN])
        self.assertEqual(outcome["route"]["backfill"]["filled"], 1)
        self.assertIn("1 道原位回填", outcome["route"]["note"])
        outcome["dispatch"].assert_awaited_once()
        outcome["inline"].assert_called_once()
        self.assertEqual(outcome["saved"][0]["stem"], "新题干")

    async def test_fraction_cluster_uses_cluster_replace(self) -> None:
        span = {"bbox": [0, 0, 10, 10], "origin": "missing_math",
                "fraction_lines": ["a", "b"]}
        outcome = await self._run([item(1)], lambda _item: [span],
                                  replace_result="分数簇题干")
        self.assertEqual(outcome["route"]["backfill"]["filled"], 1)
        outcome["replace_fraction"].assert_called_once()
        outcome["inline"].assert_not_called()
        self.assertEqual(outcome["saved"][0]["stem"], "分数簇题干")

    async def test_missing_math_empty_then_upscaled_retry_backfills(self) -> None:
        span = {"bbox": [0, 0, 10, 10], "origin": "missing_math"}
        outcome = await self._run(
            [item(1)], lambda _item: [span],
            dispatch_side_effect=[{"ok": False, "detail": "空回"},
                                  {"ok": True, "latex": "A"}])
        self.assertEqual(outcome["route"]["backfill"]["filled"], 1)
        self.assertEqual(outcome["dispatch"].await_count, 2)
        outcome["upscale"].assert_called_once_with(b"png", 2)
        self.assertEqual(outcome["dispatch"].await_args_list[1].args[1], b"png2x")
        self.assertEqual(outcome["saved"][0]["stem"], "新题干")

    async def test_missing_math_all_retries_empty_falls_back(self) -> None:
        span = {"bbox": [0, 0, 10, 10], "origin": "missing_math"}
        with mock.patch.object(recognize_router, "_auto_image",
                               new=mock.AsyncMock(return_value={})) as fallback:
            outcome = await self._run(
                [item(1)], lambda _item: [span],
                dispatch_side_effect=[{"ok": False, "detail": "空一回"},
                                      {"ok": False, "detail": "空二回"},
                                      {"ok": False, "detail": "空三回"}])
        self.assertEqual(outcome["dispatch"].await_count, 3)
        self.assertEqual(outcome["upscale"].call_args_list,
                         [mock.call(b"png", 2), mock.call(b"png", 4)])
        self.assertEqual(outcome["dispatch"].await_args_list[2].args[1], b"png4x")
        fallback.assert_awaited_once()
        self.assertEqual(outcome["saved"], [])
        self.assertIn("整题识别兜底", outcome["route"]["note"])
        self.assertEqual(outcome["route"]["failures"][0]["detail"], "空三回")

    async def test_bitmap_span_empty_does_not_retry(self) -> None:
        span = {"bbox": [0, 0, 10, 10], "origin": "inline_bitmap"}
        with mock.patch.object(recognize_router, "_auto_image",
                               new=mock.AsyncMock(return_value={})) as fallback:
            outcome = await self._run(
                [item(1)], lambda _item: [span],
                dispatch_side_effect=[{"ok": False, "detail": "空回"}])
        self.assertEqual(outcome["dispatch"].await_count, 1)
        outcome["upscale"].assert_not_called()
        fallback.assert_awaited_once()
        self.assertEqual(outcome["saved"], [])

    async def test_failed_formula_falls_back_to_whole_question(self) -> None:
        with mock.patch.object(recognize_router, "_auto_image",
                               new=mock.AsyncMock(return_value={})) as fallback:
            outcome = await self._run([item(1)], lambda _item: [SPAN],
                                      dispatch_result={"ok": False, "detail": "转写失败"})
        fallback.assert_awaited_once()
        self.assertEqual(fallback.await_args.kwargs["indexes"], [0])
        self.assertIn("整题识别兜底", outcome["route"]["note"])
        self.assertEqual(outcome["saved"], [])

    async def test_unready_seat_marks_formula_pending_without_fallback(self) -> None:
        degraded = {"id": "mineru_local", "name": "MinerU·本地",
                    "state": "degraded", "enabled": True, "detail": "未安装"}
        with mock.patch.object(recognize_router, "_auto_image",
                               new=mock.AsyncMock()) as fallback:
            outcome = await self._run([item(1)], lambda _item: [SPAN], seat=degraded)
        outcome["mark"].assert_called_once()
        outcome["dispatch"].assert_not_called()
        fallback.assert_not_called()
        self.assertIn("标待核", outcome["route"]["note"])


class DispatchPieceRetryTest(unittest.IsolatedAsyncioTestCase):
    """dispatch_piece 分级重试：缺字块 2× → 4×（最多 3 次），位图块 1 次。"""

    async def _piece(self, origin: str, results: list[dict]) -> tuple[dict, mock.AsyncMock, mock.MagicMock]:
        dispatch_new = mock.AsyncMock(side_effect=results)
        with mock.patch.object(recognize_formula, "dispatch", new=dispatch_new), \
                mock.patch.object(recognize_formula, "upscale_png",
                                  side_effect=fake_upscale) as upscale:
            outcome = await recognize_formula.dispatch_piece(
                READY, b"png", origin, item(1))
        return outcome, dispatch_new, upscale

    async def test_four_x_retry_backfills_after_two_empties(self) -> None:
        outcome, dispatch, upscale = await self._piece("missing_math", [
            {"ok": False, "detail": "空一回"},
            {"ok": False, "detail": "空二回"},
            {"ok": True, "latex": "A"}])
        self.assertEqual(outcome, {"ok": True, "latex": "A"})
        self.assertEqual(dispatch.await_count, 3)
        self.assertEqual([call.args[1] for call in dispatch.await_args_list],
                         [b"png", b"png2x", b"png4x"])
        self.assertEqual(upscale.call_args_list,
                         [mock.call(b"png", 2), mock.call(b"png", 4)])

    async def test_two_x_hit_skips_four_x(self) -> None:
        outcome, dispatch, upscale = await self._piece("missing_math", [
            {"ok": False, "detail": "空回"},
            {"ok": True, "latex": "x"}])
        self.assertEqual(outcome, {"ok": True, "latex": "x"})
        self.assertEqual(dispatch.await_count, 2)
        upscale.assert_called_once_with(b"png", 2)

    async def test_bitmap_block_single_attempt(self) -> None:
        outcome, dispatch, upscale = await self._piece(
            "inline_bitmap", [{"ok": False, "detail": "位图空回"}])
        self.assertEqual(outcome, {"ok": False, "detail": "位图空回"})
        dispatch.assert_awaited_once()
        upscale.assert_not_called()

    async def test_all_retries_empty_returns_last_outcome(self) -> None:
        outcome, dispatch, _upscale = await self._piece("missing_math", [
            {"ok": False, "detail": "空一回"},
            {"ok": False, "detail": "空二回"},
            {"ok": False, "detail": "空三回"}])
        self.assertEqual(outcome, {"ok": False, "detail": "空三回"})
        self.assertEqual(dispatch.await_count, 3)


class FillScanBatchRouteTest(unittest.IsolatedAsyncioTestCase):
    async def test_text_direct_dispatches_to_combo_fill(self) -> None:
        with mock.patch.object(service, "list_batch_questions",
                               return_value={"items": [item(1)]}), \
                mock.patch.object(ingest_route, "scan_route", return_value={}), \
                mock.patch.object(recognize_router, "fill_text_batch",
                                  new=mock.AsyncMock(return_value={"note": "组合路"}),
                                  ) as fill_text, \
                mock.patch.object(recognize_router, "fill_batch",
                                  new=mock.AsyncMock()) as fill_scan:
            await ingest_route.fill_scan_batch(
                "B-001", "auto", {"has_text_layer": True}, text_direct=True)
        fill_text.assert_awaited_once()
        fill_scan.assert_not_called()

    async def test_scan_path_keeps_whole_page_fill(self) -> None:
        with mock.patch.object(service, "list_batch_questions",
                               return_value={"items": [item(1)]}), \
                mock.patch.object(ingest_route, "scan_route", return_value={}), \
                mock.patch.object(recognize_router, "fill_text_batch",
                                  new=mock.AsyncMock()) as fill_text, \
                mock.patch.object(recognize_router, "fill_batch",
                                  new=mock.AsyncMock(return_value={"note": "扫描路"}),
                                  ) as fill_scan:
            await ingest_route.fill_scan_batch(
                "B-001", "auto", {"has_text_layer": False}, text_direct=False)
        fill_scan.assert_awaited_once()
        fill_text.assert_not_called()


if __name__ == "__main__":
    unittest.main()
