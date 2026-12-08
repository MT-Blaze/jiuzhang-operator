"""整页跳过判定（判据 24）：封面/目录/答题卡/空白页逐页点名，纯图页不动。

运行：``.venv/Scripts/python.exe -m unittest tests.test_page_skip``

前五个用例只判 ``furniture.skipped_pages`` 这一层：它只认文字层证据，页图由渲染层
原样保留。钉住四类页与三条保守边界：

- 没有文字层的页（纯图卷）永远不当空白页；
- 全卷文字不足 100 字时整卷不判（短卷、纯图卷不误伤）；
- 封面必须有「绝密/启用前/注意事项/考试时间」这类硬标记，普通首页不跳。

后四个用例钉密度闸的分母（2026-12-08 B-014 事故）：分母是「参与切题的页数」
（总页数扣掉题号链判定的答案/解析页与整页跳过的空白/封面页），不是总页数；
阈值仍为 1.0，真没切出来的假卷必须照样被拦。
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

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.ingest.recognize import guards  # noqa: E402
from app.core.ingest.render import furniture  # noqa: E402


def _line(text: str) -> dict:
    return {"text": text, "top": 100.0, "bottom": 90.0,
            "left": 50.0, "right": 500.0}


def _page(*texts: str) -> dict:
    return {"width": 600.0, "height": 800.0,
            "lines": [_line(text) for text in texts]}


_CONTENT = _page("1. 已知函数 $f(x)=x^2-5x+6$，求它的零点个数（　　）。",
                 "A. 1 B. 2 C. 3 D. 4",
                 "2. 设集合 $A=\\{1,2,3\\}$，$B=\\{2,3,4\\}$，则 $A\\cap B$ 的子集个数为（　　）。",
                 "A. 2 B. 3 C. 4 D. 8")


class SkipPageTest(unittest.TestCase):
    def _reasons(self, pages: list[dict]) -> list[tuple[int, str]]:
        return [(entry["page"], entry["reason"])
                for entry in furniture.skipped_pages(pages)]

    def test_01_four_page_classes_are_named(self) -> None:
        pages = [
            _page("绝密★启用前", "2027 届高三数学试题", "考试时间 120 分钟"),
            _CONTENT,
            _page("目录", "第一章 函数 ……………… 1",
                  "第二章 导数 ……………… 5", "第三章 数列 ……………… 9"),
            _page("答题卡", "姓名：______ 准考证号：______",
                  "填涂说明：用 2B 铅笔", "条形码粘贴处"),
            _page("7"),
            {"width": 600.0, "height": 800.0, "lines": []},
        ]
        self.assertEqual(self._reasons(pages), [
            (1, "封面页"), (3, "目录页"), (4, "答题卡页"), (5, "空白页")])

    def test_02_no_text_layer_page_is_never_blank(self) -> None:
        pages = [_CONTENT, {"width": 600.0, "height": 800.0, "lines": []}]
        self.assertEqual(self._reasons(pages), [])

    def test_03_short_document_is_not_classified(self) -> None:
        pages = [_page("模拟卷"), _page("5")]
        self.assertEqual(self._reasons(pages), [])

    def test_04_plain_first_page_is_not_a_cover(self) -> None:
        pages = [_page("2027 届高三 11 月期中质量检测 数学", "第 1 页 共 4 页"),
                 _CONTENT]
        self.assertEqual(self._reasons(pages), [])

    def test_05_page_with_real_question_text_is_not_blank(self) -> None:
        pages = [_CONTENT,
                 _page("（ⅱ）若比赛不限制局数，记“甲赢得比赛”为事件 M，证明：P(M)=2α/(α+β)。")]
        self.assertEqual(self._reasons(pages), [])


def _region(no: int) -> dict:
    return {"no": no, "x": 10.0, "y": 10.0, "w": 100.0, "h": 20.0}


def _page_entry(page: int, *nos: int) -> dict:
    return {"page": page, "width": 600.0, "height": 800.0,
            "regions": [_region(no) for no in nos]}


class DensityDenominatorTest(unittest.TestCase):
    """密度闸分母＝参与切题的页数（B-014：18 块 / 19 页被误拒，分母应为 11）。"""

    def _b014(self) -> list[dict]:
        paper = [(1, (2, 3, 4, 5, 6, 7)), (2, (8, 9, 10, 11, 12, 13, 14)),
                 (3, (15, 16)), (4, ())]
        answers = [(5, (1, 2, 3)), (6, (4, 5)), (7, (6, 7, 8)), (8, (9, 10)),
                   (9, (11,)), (10, (12, 13)), (11, (14, 15)), (12, (16,))]
        tail = [(13, (17,)), (14, (18,)), (15, (19,))]
        blank = [(16, ()), (17, ()), (18, ()), (19, ())]
        return [_page_entry(page, *nos) for page, nos in paper + answers + tail + blank]

    def test_06_answer_pages_do_not_dilute_density(self) -> None:
        entries = self._b014()
        stats: dict = {}
        notes = guards.apply_chain_guards(entries, stats=stats)
        self.assertEqual(notes, [])
        self.assertEqual(stats["blocks"], 18)
        self.assertEqual(stats["pages"], 19)
        self.assertEqual(stats["content_pages"], 11)
        self.assertEqual(stats["excluded_pages"], [5, 6, 7, 8, 9, 10, 11, 12])
        self.assertGreaterEqual(18 / stats["content_pages"], guards.MIN_QUESTION_DENSITY)
        # 旧口径（分母用总页数）正是把这份好卷拒掉的那条：18 / 19 = 0.95。
        self.assertLess(18 / 19, guards.MIN_QUESTION_DENSITY)
        alive = [region["no"] for entry in entries for region in entry["regions"]]
        self.assertEqual(alive, list(range(2, 20)))

    def test_07_fake_two_blocks_over_nineteen_pages_is_still_blocked(self) -> None:
        entries = [_page_entry(1, 1, 2)] + [_page_entry(page) for page in range(2, 20)]
        stats: dict = {}
        notes = guards.apply_chain_guards(entries, stats=stats)
        self.assertEqual(len(notes), 1)
        self.assertIn("密度", notes[0])
        self.assertIn("2 块 / 19 题干页", notes[0])
        self.assertTrue(all(not entry["regions"] for entry in entries))
        self.assertEqual(stats["content_pages"], 19)

    def test_08_blank_and_cover_pages_drop_out_of_the_denominator(self) -> None:
        entries = [_page_entry(1), _page_entry(2), _page_entry(3, 1, 2),
                   _page_entry(4, 3)]
        lines = {
            1: [_line("绝密★启用前"), _line("2027 届高三数学试题"),
                _line("考试时间 120 分钟，满分 150 分")],
            2: [_line("12")],
            3: [_line("1. 已知函数 $f(x)=x^2-5x+6$，求它的零点个数（　　）。"),
                _line("A. 1 B. 2 C. 3 D. 4")],
            4: [_line("2. 设集合 $A=\\{1,2,3\\}$，$B=\\{2,3,4\\}$，求 $A\\cap B$ 的子集个数。")],
        }
        stats: dict = {}
        notes = guards.apply_chain_guards(entries, lines_by_page=lines, stats=stats)
        self.assertEqual(notes, [])
        self.assertEqual(stats["content_pages"], 2)
        # 旧口径 3 块 / 4 页 = 0.75 会被拒；扣掉封面与空白页后 3 / 2 = 1.5。
        self.assertLess(3 / 4, guards.MIN_QUESTION_DENSITY)
        self.assertEqual([r["no"] for e in entries for r in e["regions"]], [1, 2, 3])

    def test_09_page_with_blocks_is_never_dropped_by_text_classification(self) -> None:
        """文字像封面但确实切出了题块：留在分母里，不靠分母凑密度。"""
        entries = [_page_entry(1, 1), _page_entry(2)]
        lines = {
            1: [_line("绝密★启用前"), _line("2027 届高三数学试题"),
                _line("注意事项：1.答题前，考生务必将自己的姓名填写在答题卡上。")],
            2: [_line("（2）求 f(x)/x 的最小值，并说明取到最小值时 x 的取值。"),
                _line("本页为解答题续页，没有新的题号，原卷正文见上一页。")],
        }
        stats: dict = {}
        notes = guards.apply_chain_guards(entries, lines_by_page=lines, stats=stats)
        self.assertEqual(stats["content_pages"], 2)
        self.assertEqual(len(notes), 1)
        self.assertIn("1 块 / 2 题干页", notes[0])


if __name__ == "__main__":
    unittest.main()
