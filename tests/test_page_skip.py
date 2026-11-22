"""整页跳过判定（判据 24）：封面/目录/答题卡/空白页逐页点名，纯图页不动。

运行：``.venv/Scripts/python.exe -m unittest tests.test_page_skip``

只判 ``furniture.skipped_pages`` 这一层：它只认文字层证据，页图由渲染层
原样保留。钉住四类页与三条保守边界：

- 没有文字层的页（纯图卷）永远不当空白页；
- 全卷文字不足 100 字时整卷不判（短卷、纯图卷不误伤）；
- 封面必须有「绝密/启用前/注意事项/考试时间」这类硬标记，普通首页不跳。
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


if __name__ == "__main__":
    unittest.main()
