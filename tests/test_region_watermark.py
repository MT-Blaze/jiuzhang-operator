"""题头上沿不许被跨题大块（斜排水印）抬上去（#WM-HEAD）的单测。

真卷页脚常印斜排的「龙考网」水印，PDFium 把整段水印读成**一条很高的行**
（纵向跨半页）。老实现「同视觉行取最高 top」只判纵向重叠，水印于是成了
题头上沿：B-001（大庆实验 2023-2024）第 1 页 Q3/Q4/Q5 的 y 全被拉到 831，
框里多吞了上一题的选项行。

判据：

- **水印不抬轿**：跨半页的水印行不许改任何一题的 y，五道题的 y 各自按题号行算；
- **两行页**：一页只有「一条正文 + 一整块水印」时，中位数不被水印自己抬走；
- **真同行照旧**：行高不算离谱、或占不到页高一成的同行公式堆叠，仍许把上沿抬起；
- **只筛大块**：普通行高的兄弟行哪怕只擦着一点，也照老规矩算，别顺手改行为。

运行：`.venv/Scripts/python.exe -m unittest tests.test_region_watermark`
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    sys.path.insert(0, str(ROOT))
    from tests import editor_v2_support  # noqa: F401

from app.core.ingest.render import regions, twoup  # noqa: E402

PAGE_WIDTH = 1000.0
PAGE_HEIGHT = 800.0
PIXEL_WIDTH = 2000
PIXEL_HEIGHT = 1600
# 页面图 2000×1600 对 1000×800 点：横竖比例都是 2 像素/点。
SCALE = 2.0


def _line(text: str, top: float, left: float = 60.0, right: float = 540.0,
          height: float = 15.0) -> dict:
    """一条文本行（PDF 点坐标：top 越大越靠上）。"""
    return {"text": text, "left": left, "right": right,
            "top": top, "bottom": top - height}


def _page(number: int, top: float) -> list[dict]:
    """一道题：题号行＋两条正文行。"""
    return [_line("%d．第 %d 题" % (number, number), top),
            _line("A．选项一 B．选项二", top - 20.0),
            _line("C．选项三 D．选项四", top - 40.0)]


def _expected_y(head_top: float) -> float:
    """没有墨迹时框顶 = (页高 - (题号行 top + 呼吸位)) × 比例。"""
    return round((PAGE_HEIGHT - (head_top + regions._HEAD_PAD_PT)) * SCALE, 1)


def _numbers(out: list[dict]) -> list[int]:
    return [region["no"] for region in out]


def _run(lines: list[dict]) -> list[dict]:
    return regions._question_regions(
        lines, PAGE_WIDTH, PAGE_HEIGHT, PIXEL_WIDTH, PIXEL_HEIGHT)


class WatermarkDoesNotLiftHeadTestCase(unittest.TestCase):
    """斜排水印纵向跨半页：不许把任何题的上沿拉到水印上。"""

    def _page_with_watermark(self) -> list[dict]:
        lines: list[dict] = []
        for index, top in enumerate((760.0, 700.0, 640.0, 580.0, 520.0)):
            lines.extend(_page(index + 1, top))
        # 「龙考网」：斜排竖着跨 Q3–Q5 的半页大块，横向居中。
        lines.append(_line("龙 考 网", 690.0, left=300.0, right=700.0, height=250.0))
        return lines

    def test_each_question_keeps_its_own_top(self) -> None:
        out = _run(self._page_with_watermark())
        self.assertEqual(_numbers(out), [1, 2, 3, 4, 5])
        tops = [760.0, 700.0, 640.0, 580.0, 520.0]
        self.assertEqual([region["y"] for region in out],
                         [_expected_y(top) for top in tops])
        # 修复前的症状：Q3/Q4/Q5 的 y 全被水印拉到同一条线上（217.0）。
        self.assertEqual(len({region["y"] for region in out[2:]}), 3)

    def test_boxes_stay_apart(self) -> None:
        out = _run(self._page_with_watermark())
        for previous, following in zip(out, out[1:]):
            self.assertLessEqual(previous["y"] + previous["h"], following["y"],
                                 "相邻两题的框不许叠在一起")

    def test_two_line_page_is_not_fooled(self) -> None:
        # 一页只有「一条正文 + 一整块水印」：中位数取靠下的那个，水印不参与。
        # 水印上沿比题号行还高，老实现会把这一题的 y 一路拉到水印上。
        lines = [_line("1．唯一一道题", 600.0),
                 _line("龙 考 网", 700.0, left=300.0, right=700.0, height=250.0)]
        out = _run(lines)
        self.assertEqual(_numbers(out), [1])
        self.assertEqual(out[0]["y"], _expected_y(600.0))


class SameRowSiblingStillCountsTestCase(unittest.TestCase):
    """真同行的兄弟行照旧把上沿抬起，别把修复扩大成「只认题号行」。"""

    def test_tall_sibling_that_share_the_row_stays(self) -> None:
        # 题号行本身被公式撑高（30pt），同行公式块 35pt：行高越过中位行高两倍，
        # 但只占页高 4.4%（< 一成），是「又高又真同排」的公式堆叠，不许筛掉，
        # 公式上沿必须留在框内。
        lines = [
            _line("1．题一", 760.0),
            _line("2．题二", 700.0),
            _line("3．设 f(x)=ax²+bx+c", 640.0, height=30.0),
            _line("4．题四", 580.0),
            _line("5．题五", 520.0),
            _line("分式上半截", 650.0, left=240.0, right=420.0, height=35.0),
        ]
        out = _run(lines)
        self.assertEqual(_numbers(out), [1, 2, 3, 4, 5])
        self.assertEqual(out[2]["y"], _expected_y(650.0))

    def test_ordinary_sibling_keeps_legacy_behavior(self) -> None:
        # 20pt 的行连中位行高两倍都不到：哪怕只擦着 2pt，也照老规矩抬上沿。
        lines = [
            _line("1．题一", 760.0),
            _line("2．题二", 700.0),
            _line("3．题三", 640.0),
            _line("4．题四", 580.0),
            _line("5．题五", 520.0),
            _line("公式碎片", 647.0, left=80.0, right=280.0, height=20.0),
        ]
        out = _run(lines)
        self.assertEqual(out[2]["y"], _expected_y(647.0))


class TwoUpBranchStaysOnItsBaselineTestCase(unittest.TestCase):
    """2-up 分栏支路的框几何是 #2UP-CUT 的验收基线：水印判据不参与。

    拼版页的坐标已经被上一张卡钉成证据（docs/handoff/receipts/2up-cut.md），
    本轮只治整页单栏路；这里把「分栏支路仍按分栏前口径取题头上沿」钉住，
    免得日后顺手改判据时把 2-up 的验收基线一起动了。
    """

    def test_column_geometry_ignores_the_watermark_guard(self) -> None:
        lines: list[dict] = []
        for start in (1, 5):
            for index in range(4):
                top = 760.0 - index * 120.0
                number = start + index
                lines.append(_line("%d．第 %d 题" % (number, number), top,
                                   left=60.0 if start == 1 else 540.0,
                                   right=460.0 if start == 1 else 940.0))
                lines.append(_line("A．选项一 B．选项二", top - 20.0,
                                   left=60.0 if start == 1 else 540.0,
                                   right=460.0 if start == 1 else 940.0))
                lines.append(_line("C．选项三 D．选项四", top - 40.0,
                                   left=60.0 if start == 1 else 540.0,
                                   right=460.0 if start == 1 else 940.0))
        # 左栏里一整条装饰章：高度过半页，正是分栏前会被当成题头上沿的那种块。
        lines.append(_line("装饰章", 700.0, left=200.0, right=280.0, height=560.0))
        self.assertIsNotNone(twoup.detect_two_up(lines, PAGE_WIDTH))
        out = _run(lines)
        self.assertEqual(_numbers(out), list(range(1, 9)))
        # 分栏支路仍按分栏前口径：Q2/Q3/Q4 的上沿被装饰章抬到 700pt。
        self.assertEqual([region["y"] for region in out[:4]],
                         [_expected_y(760.0), _expected_y(700.0),
                          _expected_y(700.0), _expected_y(700.0)])


if __name__ == "__main__":
    unittest.main()
