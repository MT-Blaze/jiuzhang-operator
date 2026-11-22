"""2-up 拼版分栏判定与切块（#2UP-CUT）的合成行清单单测。

判据：

- 双峰＋明确栏缝 → 判出 split，左右各自切块、题号保持卷面真号、框只占本栏宽；
- 单栏卷（含横版单栏）正文长行铺满页中央 → 不判；
- 答案页左右两簇短行（宽行不足）→ 不判；
- 开关 ENABLE_TWO_UP=False → 逐字回到全页宽老路。

运行：``.venv/Scripts/python.exe -m unittest tests.test_twoup``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.ingest.render import regions  # noqa: E402
from app.core.ingest.render import twoup  # noqa: E402


def _line(left: float, right: float, top: float, text: str) -> dict:
    return {"left": left, "right": right, "top": top, "bottom": top - 15.0,
            "text": text}


def _column(x0: float, x1: float, start_no: int, count: int) -> list[dict]:
    """一栏 count 道题，每题题号行＋两条正文行，纵向自上而下铺开。"""
    lines: list[dict] = []
    for q in range(count):
        base = 760.0 - q * 120.0
        no = start_no + q
        lines.append(_line(x0, x1, base, f"{no}．第 {no} 题题干"))
        lines.append(_line(x0, x1, base - 20.0, "A．选项一 B．选项二"))
        lines.append(_line(x0, x1, base - 40.0, "C．选项三 D．选项四"))
    return lines


def _two_up_lines() -> list[dict]:
    # 左栏 x[60,460]、右栏 x[540,940]，栏缝 [460,540] 中心 500（页宽 1000）。
    return _column(60.0, 460.0, 1, 4) + _column(540.0, 940.0, 5, 4)


class DetectTwoUpTestCase(unittest.TestCase):
    def test_bimodal_fires(self) -> None:
        split = twoup.detect_two_up(_two_up_lines(), 1000.0)
        self.assertIsNotNone(split)
        self.assertAlmostEqual(split, 500.0, delta=40.0)

    def test_single_column_not_detected(self) -> None:
        lines = _column(60.0, 940.0, 1, 8)  # 长行铺满页中央
        self.assertIsNone(twoup.detect_two_up(lines, 1000.0))

    def test_landscape_single_column_not_detected(self) -> None:
        lines = _column(60.0, 1340.0, 1, 8)
        self.assertIsNone(twoup.detect_two_up(lines, 1400.0))

    def test_short_line_answer_page_not_detected(self) -> None:
        # 左右两簇短行（宽 140 < 0.28 页宽），宽行不足 → 不判。
        lines = _column(60.0, 200.0, 1, 4) + _column(800.0, 940.0, 5, 4)
        self.assertIsNone(twoup.detect_two_up(lines, 1000.0))

    def test_too_few_lines_not_detected(self) -> None:
        self.assertIsNone(twoup.detect_two_up(_column(60.0, 460.0, 1, 2), 1000.0))


class ColumnRegionsTestCase(unittest.TestCase):
    def test_column_chain_and_box_width(self) -> None:
        lines = _two_up_lines()
        split = twoup.detect_two_up(lines, 1000.0)
        out = twoup.column_regions(lines, split, 1000.0, 800.0, 2000, 1600)
        self.assertEqual([r["no"] for r in out], [1, 2, 3, 4, 5, 6, 7, 8])
        left = [r for r in out if r["no"] <= 4]
        right = [r for r in out if r["no"] >= 5]
        # 左栏框在左半、右栏框在右半，且都只占本栏宽（远小于全页 2000px）。
        self.assertTrue(all(r["x"] < 1000 for r in left))
        self.assertTrue(all(r["x"] > 900 for r in right))
        self.assertTrue(all(r["w"] < 1200 for r in out))
        self.assertLess(max(r["x"] for r in left), min(r["x"] for r in right))

    def test_dispatch_narrows_box_vs_full_width(self) -> None:
        lines = _two_up_lines()
        on = regions._question_regions(lines, 1000.0, 800.0, 2000, 1600)
        with mock.patch.object(twoup, "ENABLE_TWO_UP", False):
            off = regions._question_regions(lines, 1000.0, 800.0, 2000, 1600)
        # 老路全页宽：所有框同 x、宽接近全页；新路按栏收窄。
        self.assertEqual(len({r["x"] for r in off}), 1)
        self.assertGreater(off[0]["w"], 1700)
        self.assertGreater(len({r["x"] for r in on}), 1)
        self.assertTrue(all(r["w"] < 1200 for r in on))

    def test_stem_text_no_cross_column_mixing(self) -> None:
        lines = _two_up_lines()
        split = twoup.detect_two_up(lines, 1000.0)
        out = twoup.column_regions(lines, split, 1000.0, 800.0, 2000, 1600)
        by_no = {r["no"]: r["text"] for r in out}
        # 左栏题 1 的题干不含右栏题 5 的文字，反之亦然。
        self.assertIn("第 1 题题干", by_no[1])
        self.assertNotIn("第 5 题题干", by_no[1])
        self.assertIn("第 5 题题干", by_no[5])
        self.assertNotIn("第 1 题题干", by_no[5])


if __name__ == "__main__":
    unittest.main()