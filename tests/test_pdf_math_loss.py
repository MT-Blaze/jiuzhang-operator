# -*- coding: utf-8 -*-
"""PDF 数学缺字体检与文本直取／整页扫描双路的定向测试。

三条硬口径：
1. 458 缺字 / 15.5% / 12 行 → math_loss=True；干净文本 → False；
2. 边界：缺字 19/20、占比 4.9%/5.0%、缺字行 2/3 各自卡死；
3. 文本层可用（含数学缺字）→ scan_image＋text_layer=True，正文原文直取、
   缺字按坐标补；文本层不可用/乱码 → text_layer=False，整页交 OCR。

运行：``.venv/Scripts/python.exe -m unittest tests.test_pdf_math_loss``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import sys as _sys
import unittest
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

from app.core.ingest import route as ingest_route
from app.core.ingest.intake import boundaries, text as intake_text
from app.core.ingest.recognize import local as recognize_local
from app.core.ingest.render import pdf as page_pdf
from tests.catalog_fixture import CatalogIsolated


class MathLossThresholdTest(unittest.TestCase):
    def test_real_sim1_health_is_math_loss(self) -> None:
        health = {"text_chars": 2487, "missing_chars": 458, "missing_lines": 12}
        self.assertTrue(page_pdf.math_loss_of(health))

    def test_clean_text_is_not_math_loss(self) -> None:
        health = {"text_chars": 3000, "missing_chars": 0, "missing_lines": 0}
        self.assertFalse(page_pdf.math_loss_of(health))

    def test_missing_19_not_flagged(self) -> None:
        health = {"text_chars": 171, "missing_chars": 19, "missing_lines": 12}
        self.assertFalse(page_pdf.math_loss_of(health))

    def test_missing_20_flagged(self) -> None:
        health = {"text_chars": 180, "missing_chars": 20, "missing_lines": 12}
        self.assertTrue(page_pdf.math_loss_of(health))

    def test_ratio_4_9_percent_not_flagged(self) -> None:
        health = {"text_chars": 389, "missing_chars": 20, "missing_lines": 12}
        self.assertFalse(page_pdf.math_loss_of(health))

    def test_ratio_5_percent_flagged(self) -> None:
        health = {"text_chars": 380, "missing_chars": 20, "missing_lines": 12}
        self.assertTrue(page_pdf.math_loss_of(health))

    def test_two_missing_lines_not_flagged(self) -> None:
        health = {"text_chars": 180, "missing_chars": 20, "missing_lines": 2}
        self.assertFalse(page_pdf.math_loss_of(health))

    def test_three_missing_lines_flagged(self) -> None:
        health = {"text_chars": 180, "missing_chars": 20, "missing_lines": 3}
        self.assertTrue(page_pdf.math_loss_of(health))


class RouteGateTest(CatalogIsolated):
    def test_math_loss_with_text_layer_uses_direct_text(self) -> None:
        health = {"has_text_layer": True, "garbled": False,
                  "text_chars": 2487, "missing_chars": 458,
                  "missing_lines": 12, "math_loss": True}
        route = ingest_route.scan_route("auto", "auto", health, text_direct=True)
        self.assertTrue(route["math_loss"])
        self.assertTrue(route["text_layer"])
        self.assertEqual(route["channel"], "scan_image")
        self.assertIn("原文直取", route["note"])
        self.assertIn("缺字", route["note"])
        self.assertNotIn("不取文本层", route["note"])

    def test_clean_text_pdf_uses_direct_text(self) -> None:
        health = {"has_text_layer": True, "garbled": False,
                  "text_chars": 2487, "missing_chars": 0,
                  "missing_lines": 0, "math_loss": False}
        route = ingest_route.scan_route("auto", "auto", health, text_direct=True)
        self.assertEqual(route["channel"], "scan_image")
        self.assertTrue(route["text_layer"])
        self.assertIn("原文直取", route["note"])

    def test_explicit_scan_path_keeps_whole_page_ocr(self) -> None:
        health = {"has_text_layer": True, "garbled": False,
                  "text_chars": 2487, "missing_chars": 458,
                  "missing_lines": 12, "math_loss": True}
        route = ingest_route.scan_route("auto", "auto", health, text_direct=False)
        self.assertFalse(route["text_layer"])
        self.assertIn("统一按原卷扫描", route["note"])
        self.assertIn("不取文本层", route["note"])

    def test_route_payload_marks_math_loss(self) -> None:
        route = ingest_route.route_payload("scan_image", {
            "has_text_layer": True, "garbled": False, "math_loss": True,
            "text_chars": 2487, "missing_chars": 458, "missing_lines": 12,
        }, text_layer=False)
        self.assertTrue(route["math_loss"])
        self.assertEqual(route["missing_lines"], 12)
        self.assertIn("切图识别", route["note"])

    def test_route_payload_math_loss_with_text_layer_patches(self) -> None:
        route = ingest_route.route_payload("scan_image", {
            "has_text_layer": True, "garbled": False, "math_loss": True,
            "text_chars": 2487, "missing_chars": 458, "missing_lines": 12,
        }, text_layer=True)
        self.assertTrue(route["math_loss"])
        self.assertTrue(route["text_layer"])
        self.assertIn("正文先直取", route["note"])
        self.assertIn("补公式", route["note"])
        self.assertNotIn("已停用", route["note"])


class BoundaryTest(unittest.TestCase):
    PAPER = (
        "一、选择题\n"
        "1. 求 $x$ 的值\nA. 1\nB. 2\n"
        "数学试题第 1 页（共 4 页）\n"
        "2. 命题的否定是\nA. 甲\nB. 乙\n"
        "二、多选题\n"
        "3. 下列正确的是\n（1）子问甲\n（2）子问乙\n"
        "数学试题第 2 页（共 4 页）\n"
        "三、填空题\n"
        "4. 若 $a=1$，则 $b=$____\n"
    )

    def test_strip_furniture_removes_navigation_lines(self) -> None:
        stripped = boundaries.strip_furniture(self.PAPER)
        self.assertNotIn("数学试题第 1 页", stripped)
        self.assertNotIn("二、多选题", stripped)
        self.assertIn("1. 求 $x$ 的值", stripped)

    def test_subquestion_label_does_not_split(self) -> None:
        documents, _warnings = intake_text.build_documents(self.PAPER)
        numbers = [doc["source"]["question_no"] for doc in documents]
        self.assertEqual(numbers, ["1", "2", "3", "4"])
        third = documents[2]["stem"]
        self.assertIn("（1）子问甲", third)
        self.assertIn("（2）子问乙", third)

    def test_footer_and_section_never_enter_stem(self) -> None:
        documents, _warnings = intake_text.build_documents(self.PAPER)
        for document in documents:
            text = document["stem"] + "\n" + "\n".join(
                str(option.get("content") or "") for option in document.get("options") or [])
            for marker in ("第 1 页", "第 2 页", "一、选择题", "二、多选题", "三、填空题"):
                self.assertNotIn(marker, text, document["source"]["question_no"])


class PlaceholderShellTest(unittest.TestCase):
    def test_no_region_yields_explicit_placeholder(self) -> None:
        document = recognize_local.build_document(None, 3, "12", "img_auto_3_0", "模拟1")
        self.assertEqual(document["type"], "solution")
        self.assertIn("请对照题图录入", document["stem"])
        self.assertEqual(document["source"]["question_no"], "12")


if __name__ == "__main__":
    unittest.main()
