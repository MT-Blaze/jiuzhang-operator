"""自动切题「题号链」补洞的两处修补（#HEAD-CHAIN）单测。

判据：

- **孤块回补**：链头之上有题号正好接得上的孤块，就补回链头，页顶不再留洞；
- **乱序断链**：题号在 PDF 内容流里前后颠倒（Q2 的行排在 Q1 之前）时，链仍按
  纸面顺序补齐；号接不上的头绝不被拉进来；补回来的头必须真在链头之上；
- **同页两题一行**：保持现状（第二题被并进前一块，链在吞掉处断开），本轮不修，钉住不改；
- **双栏页**：分栏支路只按本栏行各自切块，左栏题号不会与右栏串成假链；
- **整行只有「4.」的题头**：必须照样认，别为躲分数碎片把行尾匹配收窄；
- **分数碎片「3．」**：它在链头与下一题之间也不许害得链头丢框。

运行：`.venv/Scripts/python.exe -m unittest tests.test_region_head_chain`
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

from app.core.ingest.render import cross, regions, twoup  # noqa: E402

PAGE_WIDTH = 1000.0
PAGE_HEIGHT = 800.0
PIXEL_WIDTH = 2000
PIXEL_HEIGHT = 1600


def _line(text: str, top: float, left: float = 60.0, right: float = 540.0) -> dict:
    """一条文本行（PDF 点坐标：top 越大越靠上）。"""
    return {"text": text, "left": left, "right": right,
            "top": top, "bottom": top - 15.0}


def _column(x0: float, x1: float, start_no: int, count: int) -> list[dict]:
    """一栏 count 道题，每题题号行＋两条正文行，纵向自上而下铺开。"""
    lines: list[dict] = []
    for index in range(count):
        base = 760.0 - index * 120.0
        number = start_no + index
        lines.append(_line(f"{number}．第 {number} 题题干", base, x0, x1))
        lines.append(_line("A．选项一 B．选项二", base - 20.0, x0, x1))
        lines.append(_line("C．选项三 D．选项四", base - 40.0, x0, x1))
    return lines


def _numbers(out: list[dict]) -> list[int]:
    return [region["no"] for region in out]


class OrphanHeadBackfillTestCase(unittest.TestCase):
    """① 卷首孤块回补。"""

    def test_orphan_above_chain_head_is_pulled_back(self) -> None:
        lines = [
            _line("8．题八", 700.0),          # 链头之上的孤块：号正好接得上
            _line("12．题十二", 660.0),       # 断链干扰项：号接不上，绝不能拉进来
            _line("9．题九", 620.0),
            _line("10．题十", 560.0),
            _line("11．题十一", 500.0),
        ]
        out = regions._question_regions(
            lines, PAGE_WIDTH, PAGE_HEIGHT, PIXEL_WIDTH, PIXEL_HEIGHT)
        self.assertEqual(_numbers(out), [8, 9, 10, 11])

    def test_orphan_below_chain_head_is_not_pulled(self) -> None:
        # 号接得上、但它在链头下方（纸面顺序错位）→ 不许回补，宁可不切。
        lines = [
            _line("9．题九", 700.0),
            _line("10．题十", 640.0),
            _line("8．题八", 400.0),
        ]
        out = regions._question_regions(
            lines, PAGE_WIDTH, PAGE_HEIGHT, PIXEL_WIDTH, PIXEL_HEIGHT)
        self.assertEqual(_numbers(out), [9, 10])


class ScrambledStreamChainTestCase(unittest.TestCase):
    """② 流序乱序断链：Q2 的行在内容流里排在 Q1 之前。"""

    def test_out_of_order_pair_is_restored_by_paper_order(self) -> None:
        lines = [
            _line("2．题二", 700.0),   # 流里排在最前，纸面上在题一之下
            _line("1．题一", 720.0),
            _line("3．题三", 640.0),
            _line("4．题四", 580.0),
            _line("5．题五", 520.0),
            _line("6．题六", 460.0),
            _line("9．题九", 400.0),   # 号接不上，不得被拉进来
        ]
        out = regions._question_regions(
            lines, PAGE_WIDTH, PAGE_HEIGHT, PIXEL_WIDTH, PIXEL_HEIGHT)
        self.assertEqual(_numbers(out), [1, 2, 3, 4, 5, 6])
        # 框也按纸面自上而下排：y 递增，页顶那道题排第一。
        tops = [region["y"] for region in out]
        self.assertEqual(tops, sorted(tops))


class SameLineTwoHeadsTestCase(unittest.TestCase):
    """③ 同页两题一行：已知缺陷，保持现状（第二题被并进前一块），本轮不修。"""

    def test_second_head_on_same_line_is_still_merged(self) -> None:
        lines = [
            _line("1．题干一", 760.0),
            _line("2．题干二 3．题干三", 700.0),
            _line("4．题干四", 640.0),
            _line("5．题干五", 580.0),
            _line("6．题干六", 520.0),
        ]
        out = regions._question_regions(
            lines, PAGE_WIDTH, PAGE_HEIGHT, PIXEL_WIDTH, PIXEL_HEIGHT)
        # 现状：同一行的「3．」没被认出来，链在 2→4 处断掉，「取最长」于是只留
        # 4,5,6——前三题连框带字一起丢。这是已知难题（行内按 x 二分），本轮不修。
        self.assertEqual(_numbers(out), [4, 5, 6])


class TwoUpUnaffectedTestCase(unittest.TestCase):
    """④ 双栏页：分栏支路逐字不受影响，左右栏不会串成假链。"""

    def test_two_up_page_keeps_per_column_chains(self) -> None:
        lines = _column(60.0, 460.0, 1, 4) + _column(540.0, 940.0, 5, 4)
        split = twoup.detect_two_up(lines, PAGE_WIDTH)
        self.assertIsNotNone(split)  # 走的是分栏支路，不是全页宽老路

        out = regions._question_regions(
            lines, PAGE_WIDTH, PAGE_HEIGHT, PIXEL_WIDTH, PIXEL_HEIGHT)
        self.assertEqual(_numbers(out), [1, 2, 3, 4, 5, 6, 7, 8])
        # 左栏框在左半、右栏框在右半，且每块只占本栏宽：8 块一个不少，
        # 没有出现「按 top 全局重排」那种掉到 2-3 块的症状。
        left = [region for region in out if region["no"] <= 4]
        right = [region for region in out if region["no"] >= 5]
        self.assertTrue(all(region["x"] < 1000 for region in left))
        self.assertTrue(all(region["x"] > 900 for region in right))
        self.assertTrue(all(region["w"] < 1200 for region in out))
        self.assertLess(max(region["x"] for region in left),
                        min(region["x"] for region in right))

    def test_column_head_is_not_backfilled_across_the_gutter(self) -> None:
        # 右栏的题号在编号上「接得上」左栏链尾，但两栏各自成链：不许串栏。
        lines = _column(60.0, 460.0, 1, 4) + _column(540.0, 940.0, 5, 4)
        split = twoup.detect_two_up(lines, PAGE_WIDTH)
        out = twoup.column_regions(lines, split, PAGE_WIDTH, PAGE_HEIGHT,
                                   PIXEL_WIDTH, PIXEL_HEIGHT)
        left = [region["no"] for region in out if region["x"] < 1000]
        right = [region["no"] for region in out if region["x"] > 1000]
        self.assertEqual(left, [1, 2, 3, 4])
        self.assertEqual(right, [5, 6, 7, 8])


class BareHeadLineTestCase(unittest.TestCase):
    """⑤ 整行只有「4.」的题头照样认：收窄行尾匹配会真丢题。"""

    def test_head_line_with_nothing_after_the_dot_is_kept(self) -> None:
        lines = [
            _line("1. 设", 760.0),
            _line("2. 已知命题", 700.0),
            _line("3. 对于函数", 640.0),
            _line("4.", 580.0),   # 题干是公式图：文字层就剩这一截
        ]
        out = regions._question_regions(
            lines, PAGE_WIDTH, PAGE_HEIGHT, PIXEL_WIDTH, PIXEL_HEIGHT)
        self.assertEqual(_numbers(out), [1, 2, 3, 4])


class FractionFragmentTestCase(unittest.TestCase):
    """⑥ 分数碎片「3．」夹在链头与下一题之间，也不许害链头丢框。

    真样本 I2（南京师大附中）第 2 页就是这个形状：题 15 的题头之后紧跟一行
    只剩「3 ．」的碎片，老实现只切出 16–19，题 15 整块消失。
    """

    def test_fragment_does_not_steal_the_chain_head(self) -> None:
        lines = [
            _line("15. (本小题满分13分 )", 760.0),
            _line("3 ．", 720.0),   # 正文里的分数碎片
            _line("16. (本小题满分15分 )", 680.0),
            _line("17. (本小题满分15分 )", 620.0),
        ]
        out = regions._question_regions(
            lines, PAGE_WIDTH, PAGE_HEIGHT, PIXEL_WIDTH, PIXEL_HEIGHT)
        self.assertEqual(_numbers(out), [15, 16, 17])


class SectionHeaderBoundaryTestCase(unittest.TestCase):
    """⑦ 分节标题/卷头是上一题的硬边界，且不进任何题块正文。"""

    def test_section_header_ends_previous_question(self) -> None:
        lines = [
            _line("15．题十五", 720.0),
            _line("16．题十六题干", 690.0),
            _line("的取值范围为____.", 675.0),
            _line("四、解答题：本大题共6小题，共70分.", 640.0),
            _line("17．题十七", 610.0),
            _line("（1）求 A；", 595.0),
            _line("（2）若 B⊆A，求 a.", 580.0),
            _line("18．题十八", 550.0),
        ]
        out = regions._question_regions(
            lines, PAGE_WIDTH, PAGE_HEIGHT, PIXEL_WIDTH, PIXEL_HEIGHT)
        self.assertEqual(_numbers(out), [15, 16, 17, 18])
        text = {region["no"]: region["text"] for region in out}
        self.assertIn("的取值范围为", text[16])
        self.assertNotIn("解答题", text[16])
        self.assertNotIn("四、", text[16])
        self.assertTrue(text[17].startswith("17．"))
        self.assertIn("（2）若 B⊆A", text[17])
        self.assertNotIn("解答题", text[17])

    def test_volume_header_ends_previous_question(self) -> None:
        lines = [
            _line("12．题十二", 720.0),
            _line("第Ⅱ卷（非选择题，共90分）", 690.0),
            _line("三、填空题：本题共4小题，共20分.", 660.0),
            _line("13．题十三", 630.0),
            _line("14．题十四", 600.0),
        ]
        out = regions._question_regions(
            lines, PAGE_WIDTH, PAGE_HEIGHT, PIXEL_WIDTH, PIXEL_HEIGHT)
        self.assertEqual(_numbers(out), [12, 13, 14])
        text = {region["no"]: region["text"] for region in out}
        self.assertNotIn("第Ⅱ卷", text[12])
        self.assertNotIn("填空题", text[12])
        self.assertTrue(text[13].startswith("13．"))


class RegionVerticalClampTestCase(unittest.TestCase):
    """相邻题框纵向叠压时，上一题裁到下一题框沿上方（B-001 Q13/Q14）。"""

    def test_upper_box_is_trimmed_to_next_top(self) -> None:
        boxes = [
            {"no": 13, "x": 100.0, "y": 1000.0, "w": 800.0, "h": 160.0},
            # 下一题的题头公式向上抬了 14px，压进上一题框里
            {"no": 14, "x": 100.0, "y": 1146.0, "w": 800.0, "h": 200.0},
        ]
        out = regions._clamp_vertical(boxes)
        self.assertEqual(out[0]["h"], 146.0)
        self.assertEqual(out[1]["h"], 200.0)

    def test_side_by_side_boxes_are_not_trimmed(self) -> None:
        boxes = [
            {"no": 1, "x": 0.0, "y": 100.0, "w": 400.0, "h": 300.0},
            {"no": 2, "x": 500.0, "y": 150.0, "w": 400.0, "h": 300.0},
        ]
        out = regions._clamp_vertical(boxes)
        self.assertEqual(out[0]["h"], 300.0)


class NumberAfterDotSpaceTestCase(unittest.TestCase):
    """题号点后先空格再正文（哈三中 Q6「6． 2 ( ) 2」）也必须成题头。

    旧口径 ``[.．、]\\s*(?!\\d)`` 先把空格吃掉、再用后一位字符判数字，导致这种
    写法整题消失；改成 ``[.．、](?!\\d)\\s*`` 后，小数碎片仍被拒。
    """

    def test_head_with_space_after_dot_is_recognized(self) -> None:
        self.assertTrue(regions._PDF_HEAD.match("6． 2 ( ) 2"))
        self.assertTrue(regions._PDF_EMBEDDED_HEAD.search("设 x。6． 2 ( ) 2"))
        self.assertTrue(regions._EMBEDDED_HEAD_ALL.search("设 x。6． 2 ( ) 2"))

    def test_decimal_fragments_are_still_rejected(self) -> None:
        for line in ("1.5 已知", "10.5 已知", "3.16×10"):
            self.assertIsNone(regions._PDF_HEAD.match(line), line)
            self.assertIsNone(regions._PDF_EMBEDDED_HEAD.search("。 " + line), line)

    def test_cross_page_first_line_is_the_new_question(self) -> None:
        # 跨页判断与题头共用 _PDF_HEAD：页 2 首行是第 6 题，不并入上一页末题。
        self.assertTrue(cross._boundary_text("6． 2 ( ) 2"))
        self.assertFalse(cross._boundary_text("2 ( ) 2 是上一题的续行"))

    def test_chain_keeps_number_after_dot_space(self) -> None:
        lines = [
            _line("5．题五", 700.0),
            _line("6． 2 ( ) 2", 640.0),
            _line("7．题七", 580.0),
        ]
        out = regions._question_regions(
            lines, PAGE_WIDTH, PAGE_HEIGHT, PIXEL_WIDTH, PIXEL_HEIGHT)
        self.assertEqual(_numbers(out), [5, 6, 7])


if __name__ == "__main__":
    unittest.main()
