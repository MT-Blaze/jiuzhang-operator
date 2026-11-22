# -*- coding: utf-8 -*-
"""自动分流（T6 §1＋#SCAN-ONLY）：自动一律走默认扫整题座，不再按卷型分流。

覆盖：旧 text_layer 旗标也走扫描座／prefs 改座真生效（真实 catalog＋model_prefs
落盘）／默认座缺失/未就绪/已停用都显性引导且不偷换／具体档不受分流影响选谁只走谁。
外部引擎全 mock，绝不触真服务。
运行：``.venv/Scripts/python.exe -m unittest tests.test_auto_split``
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

from app.core.ingest import model_prefs, registry
from app.core.ingest.recognize import router as recognize_router
from tests.catalog_fixture import EDITOR, CatalogIsolated

READY = {"ok": True, "base_url": "http://127.0.0.1:43210", "token": "tok",
         "detail": "本地 MinerU 服务已就绪"}
SEATS = {"auto_image_seat": "mineru_local"}


def _items(count: int = 3) -> list[dict]:
    return [{"id": "p_test%02d" % index, "page_no": 1,
             "question": {"type": "solution", "stem": "求 $x+1=2$ 的解。",
                          "source": {"question_no": str(index + 1)},
                          "images": [{"id": "img%d" % index, "role": "stem",
                                      "uri": "/static/pending/p_test%02d.png" % index}]},
             "assets": [{"name": "p_test%02d.png" % index}]}
            for index in range(count)]


def _report(bad: list[int], total: int = 3) -> dict:
    return {"total": total, "bad": len(bad),
            "rate": len(bad) / total if total else 0.0, "bad_indexes": bad}


def _seat_entry(state: str = "ready", enabled: bool = True) -> dict:
    return {"id": "mineru_local", "name": "MinerU·本地", "state": state,
            "enabled": enabled, "detail": "" if state == "ready" else "未安装"}


class SplitDecisionTest(unittest.IsolatedAsyncioTestCase):
    async def test_auto_always_goes_to_scan_seat(self) -> None:
        local = mock.AsyncMock(return_value={
            "ok": True, "attempted": 3, "filled": 3,
            "filled_indexes": [0, 1, 2], "detail": ""})
        with mock.patch.object(registry, "auto_seats", return_value=dict(SEATS)), \
                mock.patch.object(registry, "entry_state",
                                  return_value=_seat_entry()), \
                mock.patch.object(recognize_router.mineru_service, "ensure_ready",
                                  return_value=READY), \
                mock.patch.object(recognize_router.recognize_mineru_local, "run_pages", local):
            text_route = await recognize_router.fill_batch(
                "B-001", _items(), "auto", _report([]), {"text_layer": True})
            image_route = await recognize_router.fill_batch(
                "B-001", _items(), "auto", _report([]), {})
        for route in (text_route, image_route):
            self.assertEqual(route["mode"], "mineru_local")
            self.assertIn("原卷扫描", route["note"])
        self.assertEqual(local.await_count, 2,
                         "带 text_layer 的旧路由也走扫描识别，不再进组合路")

    async def test_missing_default_seat_is_explicit_failure(self) -> None:
        empty = {"auto_image_seat": ""}
        ai = mock.AsyncMock()
        with mock.patch.object(registry, "auto_seats", return_value=empty), \
                mock.patch.object(recognize_router.recognize_ai, "run", ai):
            route = await recognize_router.fill_batch(
                "B-001", _items(), "auto", _report([]), {})
        self.assertIn("缺失", route["note"])
        self.assertIn("模型配置", route["note"])
        self.assertEqual(route["failures"][0]["step"], "识别·自动分流")
        ai.assert_not_called()

    async def test_unready_default_seat_never_swaps_engine(self) -> None:
        ai = mock.AsyncMock()
        mineru = mock.AsyncMock()
        with mock.patch.object(registry, "auto_seats", return_value=dict(SEATS)), \
                mock.patch.object(registry, "entry_state",
                                  return_value=_seat_entry("degraded")), \
                mock.patch.object(recognize_router.recognize_ai, "run", ai), \
                mock.patch.object(recognize_router.recognize_mineru, "run", mineru):
            route = await recognize_router.fill_batch(
                "B-001", _items(), "auto", _report([]), {})
        self.assertIn("未就绪", route["note"])
        self.assertIn("不偷换", route["note"])
        ai.assert_not_called()
        mineru.assert_not_called()

    async def test_disabled_default_seat_is_explicit_too(self) -> None:
        local = mock.AsyncMock()
        with mock.patch.object(registry, "auto_seats", return_value=dict(SEATS)), \
                mock.patch.object(registry, "entry_state",
                                  return_value=_seat_entry("ready", enabled=False)), \
                mock.patch.object(recognize_router.mineru_service, "ensure_ready",
                                  return_value=READY), \
                mock.patch.object(recognize_router.recognize_mineru_local, "run", local):
            route = await recognize_router.fill_batch(
                "B-001", _items(), "auto", _report([]), {})
        self.assertIn("不偷换", route["note"])
        local.assert_not_called()

    async def test_concrete_engine_ignores_the_split(self) -> None:
        ai = mock.AsyncMock(return_value={
            "ok": True, "attempted": 3, "filled": 3,
            "filled_indexes": [0, 1, 2], "detail": ""})
        with mock.patch.object(recognize_router.recognize_ai, "run", ai):
            route = await recognize_router.fill_batch(
                "B-001", _items(), "cloud_vision", _report([]), {"text_layer": True})
        self.assertEqual(route["mode"], "cloud_vision")
        ai.assert_awaited_once()


class PrefsOverrideTest(CatalogIsolated, unittest.IsolatedAsyncioTestCase):
    """真实 catalog＋prefs 落盘：改座真生效，未就绪照念不偷换。"""

    def setUp(self) -> None:
        super().setUp()
        # 体检与硬件全 mock：本测只钉 prefs→目录→分流的接线，不触真引擎。
        missing = {"ok": False, "state": "missing", "version": "", "message": "未安装"}
        for patcher in (
            mock.patch.object(registry.hardware, "probe",
                              return_value={"vram_gb": 16.0, "vram_label": "16G",
                                            "detail": ""}),
            mock.patch.object(registry.mineru_setup, "status",
                              return_value={"state": "idle"}),
            mock.patch.object(registry.mineru_setup, "health",
                              return_value=dict(missing)),
            mock.patch.object(registry.vlm_setup, "status",
                              return_value={"state": "idle"}),
            mock.patch.object(registry.vlm_setup, "health",
                              return_value=dict(missing)),
            mock.patch.object(registry.vlm_setup, "weights_ready",
                              return_value=False),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _ids(self) -> list[str]:
        return [str(item["id"]) for item in registry.catalog()]

    async def test_catalog_defaults_then_prefs_override_image_seat(self) -> None:
        seats = registry.auto_seats()
        self.assertEqual(seats["auto_image_seat"], "mineru_local")
        self.assertEqual(seats["auto_formula_seat"], "cloud_vision")
        model_prefs.save({"auto_image_seat": "cloud_vision"}, self._ids(), EDITOR)
        self.assertEqual(registry.auto_seats()["auto_image_seat"], "cloud_vision")
        ai = mock.AsyncMock()
        with mock.patch.object(recognize_router.recognize_ai, "run", ai):
            route = await recognize_router.fill_batch(
                "B-001", _items(), "auto", _report([]), {})
        # 本机没有云账号：cloud_vision 三态未就绪 → 显性失败，绝不偷换回 MinerU。
        self.assertEqual(route["auto_image_seat"], "cloud_vision")
        self.assertIn("未就绪", route["note"])
        self.assertIn("不偷换", route["note"])
        ai.assert_not_called()

    async def test_override_back_to_auto_restores_catalog_default(self) -> None:
        model_prefs.save({"auto_image_seat": "cloud_vision"}, self._ids(), EDITOR)
        model_prefs.save({"auto_image_seat": "auto"}, self._ids(), EDITOR)
        self.assertEqual(registry.auto_seats()["auto_image_seat"], "mineru_local")


if __name__ == "__main__":
    unittest.main()