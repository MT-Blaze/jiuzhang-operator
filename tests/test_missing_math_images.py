# -*- coding: utf-8 -*-
"""缺字公式图检测与回填（#PDF-MATH-LOSS-01 刀 B）。

覆盖：缺字框记录与纯缺字行、同行连续缺字合并、上下分数簇配对与拒绝、
分数簇整簇替换、单行缺字走行内回填。PDF 自动解析不再走组合路；
本模块只保留纯逻辑单测。
运行：``.venv/Scripts/python.exe -m unittest tests.test_missing_math_images``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import unittest

from app.core.content import scan_text
from app.core.ingest.recognize import inline_backfill as ib, missing_math_images as mm
from app.core.ingest.render import regions

PAGE_W, PAGE_H = 600.0, 800.0
NEWLINE = ("\n", (0.0, 0.0, 0.0, 0.0))


class FakeTextpage:
    def __init__(self, chars):
        self.chars = chars

    def count_chars(self) -> int:
        return len(self.chars)

    def get_text_range(self, index: int, count: int = 1) -> str:
        return "".join(char for char, _box in self.chars[index:index + count])

    def get_charbox(self, index: int):
        return self.chars[index][1]

    def close(self) -> None:
        pass


class FakePage:
    def __init__(self, chars):
        self.chars = chars

    def get_size(self):
        return PAGE_W, PAGE_H

    def get_textpage(self):
        return FakeTextpage(self.chars)

    def close(self) -> None:
        pass


def _q4_chars():
    """仿真 Q4：两个上下堆叠分数＋行内缺变量 x；坐标取自真实卷第 1 页。"""
    chars = [
        ("4", (77.9, 261.0, 83.0, 276.3)),
        (".", (84.0, 261.0, 87.0, 276.3)),
        (" ", (88.0, 261.0, 93.0, 276.3)),
        ("已", (94.0, 261.0, 104.0, 276.3)),
        ("知", (105.0, 261.0, 115.0, 276.3)),
        ("", (116.9, 262.9, 122.0, 267.7)),
        (" ", (122.1, 262.9, 126.0, 267.7)),
        ("∈", (126.0, 261.0, 136.0, 276.3)),
        (" ", (137.0, 261.0, 142.0, 276.3)),
        ("(", (143.0, 261.0, 147.0, 276.3)),
        ("0", (148.0, 261.0, 153.0, 276.3)),
        (",", (154.0, 261.0, 157.0, 276.3)),
        (" ", (158.0, 261.0, 163.0, 276.3)),
        ("1", (164.0, 261.0, 169.0, 276.3)),
        (")", (170.0, 261.0, 174.0, 276.3)),
        ("，", (175.0, 261.0, 180.0, 276.3)),
        ("则", (180.5, 261.0, 181.5, 276.3)),
        (" ", (181.6, 261.0, 182.4, 276.3)),
        ("1", (182.4, 261.0, 186.5, 276.3)),
        NEWLINE,
        ("", (182.4, 255.6, 187.5, 260.4)),
        NEWLINE,
        ("+", (191.9, 262.6, 198.1, 268.9)),
        NEWLINE,
        ("2", (211.3, 269.1, 215.9, 276.3)),
        NEWLINE,
        ("1", (203.3, 255.6, 208.0, 262.9)),
        (" ", (209.0, 255.6, 210.0, 262.9)),
        ("−", (219.6, 255.6, 224.6, 262.9)),
        ("", (224.6, 255.6, 229.6, 262.9)),
        NEWLINE,
        ("的", (229.8, 255.6, 239.0, 268.0)),
        ("最", (240.0, 255.6, 250.0, 268.0)),
        NEWLINE,
    ]
    return chars


def _detect(chars=None, existing=None):
    page = FakePage(chars or _q4_chars())
    return mm.detect(page, {"x": 0.0, "y": 0.0, "w": PAGE_W, "h": PAGE_H},
                     PAGE_W, PAGE_H, PAGE_W, PAGE_H, existing or [])


class TextLinesMissingBoxesTest(unittest.TestCase):
    def test_want_boxes_keeps_missing_boxes(self) -> None:
        lines = regions._pdf_text_lines(FakePage(_q4_chars()), want_boxes=True)
        first = lines[0]
        self.assertEqual(first["text"], "4. 已知 ∈ (0, 1)，则 1")
        self.assertEqual(first["missing_boxes"], [(116.9, 262.9, 122.0, 267.7)])
        denom = next(line for line in lines if line["text"] == "")
        self.assertEqual(denom["missing_boxes"], [(182.4, 255.6, 187.5, 260.4)])

    def test_default_mode_still_hides_missing_only_lines(self) -> None:
        lines = regions._pdf_text_lines(FakePage(_q4_chars()))
        self.assertTrue(all(line["text"] for line in lines))


class MergeRunsTest(unittest.TestCase):
    def test_adjacent_boxes_merge(self) -> None:
        runs = mm.merge_runs([(10.0, 0.0, 20.0, 10.0), (22.0, 0.0, 30.0, 10.0)])
        self.assertEqual(runs, [(10.0, 0.0, 30.0, 10.0)])

    def test_far_boxes_stay_apart(self) -> None:
        runs = mm.merge_runs([(10.0, 0.0, 20.0, 10.0), (30.0, 0.0, 40.0, 10.0)])
        self.assertEqual(len(runs), 2)


class FractionPairTest(unittest.TestCase):
    def test_q4_pairs_two_fractions(self) -> None:
        lines = regions._pdf_text_lines(FakePage(_q4_chars()), want_boxes=True)
        pairs = mm.fraction_pairs(lines)
        self.assertEqual(len(pairs), 2)
        self.assertAlmostEqual(pairs[0]["x0"], 182.4, places=1)
        self.assertAlmostEqual(pairs[1]["x0"], 203.3, places=1)

    def test_rows_too_far_do_not_pair(self) -> None:
        lines = [
            {"text": "2", "left": 10.0, "bottom": 100.0, "right": 14.0, "top": 110.0,
             "missing_boxes": []},
            {"text": "1", "left": 10.0, "bottom": 70.0, "right": 20.0, "top": 80.0,
             "missing_boxes": [(10.0, 70.0, 12.0, 80.0)]},
        ]
        self.assertEqual(mm.fraction_pairs(lines), [])

    def test_no_overlap_do_not_pair(self) -> None:
        lines = [
            {"text": "2", "left": 10.0, "bottom": 100.0, "right": 14.0, "top": 110.0,
             "missing_boxes": []},
            {"text": "1", "left": 40.0, "bottom": 95.0, "right": 50.0, "top": 105.0,
             "missing_boxes": [(40.0, 95.0, 42.0, 105.0)]},
        ]
        self.assertEqual(mm.fraction_pairs(lines), [])

    def test_option_label_line_do_not_pair(self) -> None:
        lines = [
            {"text": "C. +", "left": 10.0, "bottom": 100.0, "right": 30.0, "top": 110.0,
             "missing_boxes": []},
            {"text": "+", "left": 10.0, "bottom": 95.0, "right": 20.0, "top": 105.0,
             "missing_boxes": [(10.0, 95.0, 12.0, 105.0)]},
        ]
        self.assertEqual(mm.fraction_pairs(lines), [])


class DetectTest(unittest.TestCase):
    def test_span_shape_and_order(self) -> None:
        spans = _detect()
        self.assertEqual(len(spans), 3)
        self.assertEqual(spans[0]["origin"], "missing_math")
        self.assertEqual(spans[0]["page_box"], [182.4, 255.6, 187.5, 276.3])
        self.assertEqual([p["target"] for p in spans[0]["fraction_lines"]], ["1"])
        self.assertEqual([p["target"] for p in spans[1]["fraction_lines"]], ["2", "1 −"])
        self.assertEqual(spans[2]["page_box"], [116.9, 262.9, 122.0, 267.7])
        self.assertNotIn("fraction_lines", spans[2])
        self.assertEqual(spans[0]["text"], "")
        self.assertEqual(spans[0]["latex"], "")

    def test_region_outside_rejects(self) -> None:
        page = FakePage(_q4_chars())
        spans = mm.detect(page, {"x": 0.0, "y": 0.0, "w": 50.0, "h": 50.0},
                          PAGE_W, PAGE_H, PAGE_W, PAGE_H)
        self.assertEqual(spans, [])

    def test_existing_span_deduplicates(self) -> None:
        existing = [{"bbox": [0.0, 0.0, 3000.0, 3000.0], "origin": "textlayer"}]
        self.assertEqual(_detect(existing=existing), [])


class ReplaceFractionTest(unittest.TestCase):
    STEM = "4. 已知 ∈ (0, 1)，则 1\n+\n2\n1 −\n的最小值为（ ）"

    def test_both_fractions_replaced(self) -> None:
        first, second, _single = _detect()
        stem = mm.replace_fraction(self.STEM, first, r"\frac{1}{x}")
        self.assertEqual(stem, "4. 已知 ∈ (0, 1)，则 $\\frac{1}{x}$\n+\n2\n1 −\n的最小值为（ ）")
        stem = mm.replace_fraction(stem, second, r"\frac{2}{1-x}")
        self.assertEqual(
            stem,
            "4. 已知 ∈ (0, 1)，则 $\\frac{1}{x}$\n+\n$\\frac{2}{1-x}$\n的最小值为（ ）")

    def test_ambiguous_target_rejected(self) -> None:
        first, _second, _single = _detect()
        stem = self.STEM + "\n4. 已知 ∈ (0, 1)，则 1\n+\n2\n1 −"
        self.assertIsNone(mm.replace_fraction(stem, first, "X"))

    def test_missing_target_rejected(self) -> None:
        _first, second, _single = _detect()
        self.assertIsNone(mm.replace_fraction("别的题干", second, "X"))

    def test_empty_latex_rejected(self) -> None:
        first, _second, _single = _detect()
        self.assertIsNone(mm.replace_fraction(self.STEM, first, " "))

    def test_normalized_stem_after_single_variable(self) -> None:
        # 产品口径题干已 scan_text 归一且先回填了行内变量 x，分数簇仍能定位。
        stem = scan_text.parse_scan_text(self.STEM)["stem"]
        stem, filled = ib.backfill_stem(
            stem, [{"line_text": self.STEM.split("\n")[0],
                    "inserts": [(5, 6, "x")]}])
        self.assertEqual(filled, 1)
        first, second, _single = _detect()
        stem = mm.replace_fraction(stem, first, r"\frac{1}{x}")
        self.assertIsNotNone(stem)
        stem = mm.replace_fraction(stem, second, r"\frac{2}{1-x}")
        self.assertEqual(
            stem,
            "已知 $x$ $\\in (0, 1)$，则 $\\frac{1}{x}$\n$+$\n$\\frac{2}{1-x}$\n"
            "的最小值为（ ）")


if __name__ == "__main__":
    unittest.main()
