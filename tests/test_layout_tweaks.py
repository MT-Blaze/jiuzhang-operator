# -*- coding: utf-8 -*-
"""版式小刀卡（2026-12-07）：排序 / 筛选钮贴身标题、重新识别图标。

真机口径由 tests/layout_tweak_probe.py 在隔离底座里取证；这里只钉可静态判定的部分。
（两栏分栏拖动已停用，ui_batch_split.js 已删除，对应静态判据一并移除。）
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

import re
import unittest
from pathlib import Path

from app.core.config import plugin_source_root

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
DIST = PLUGIN_SOURCE_DIR / "org.jiuzhang.editor" / "dist"


def read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def css_rule(css: str, selector: str) -> str:
    at = css.index("\n" + selector + " {") + 1
    return css[at:css.index("}", at)]


class BatchHeadLayoutTest(unittest.TestCase):
    """三颗排序 / 筛选钮紧贴「待审核批次」右侧；右端工具组（引擎下拉 + 配置入口）钉在行尾。"""

    def test_01_sort_group_is_inserted_between_title_and_actions(self) -> None:
        js = read("ui_batch_view.js")
        self.assertIn('var anchor = head.querySelector(".ed-batches-tools")', js)
        self.assertIn('|| head.querySelector(".ed-batches-actions");', js)
        self.assertIn("if (anchor) head.insertBefore(group, anchor);", js,
                      "三颗钮必须插在标题与右侧工具组之间，不能接在工具组后面")
        self.assertIn("else head.appendChild(group);", js,
                      "只有找不到工具组时才退回行尾追加")
        css = read("layout.css")
        group = css_rule(css, ".ed-batch-sort-group")
        self.assertIn("align-self: center", group, "三颗钮与标题垂直居中")
        self.assertIn("margin-left: 2px", group,
                      "标题行有 12px gap，再补 2px≈14px；不许拉满整行")
        self.assertIn("flex: none", group)

    def test_02_engine_selects_ride_the_head_row_left_of_the_buttons(self) -> None:
        """2026-12-07：两颗引擎下拉从收集筐上方搬到标题行，排在配置按钮左侧。"""
        tools = css_rule(read("layout.css"), ".ed-batches-tools")
        self.assertIn("margin-left: auto", tools, "工具组整组贴右")
        self.assertIn("justify-content: flex-end", tools,
                      "窄窗换行后按钮仍靠最右")
        self.assertIn("gap: 8px", tools, "引擎组与按钮组间距统一 8px")
        self.assertIn("flex-wrap: wrap", tools, "窄窗允许整组换行，不横向溢出")
        engines = css_rule(read("layout.css"), ".ed-basket-engines")
        self.assertIn("gap: 8px", engines, "两个下拉块间距统一 8px")
        self.assertIn("flex: 0 1 auto", engines, "窄窗可收缩，不撑破标题行")
        engine = css_rule(read("layout.css"), ".ed-engine")
        self.assertIn("flex: 1 1 0", engine, "两块等宽，标签与下拉同排不拆开")
        self.assertIn("min-width: 150px", engine, "极窄时才整块换行")
        html = read("index.html")
        head = html[html.index('class="ed-batches-head"'):html.index('class="ed-batches-body"')]
        self.assertLess(head.index('id="edLayoutEngine"'),
                        head.index('class="ed-batches-actions"'),
                        "版面下拉排在配置按钮左侧")
        self.assertLess(head.index('id="edRecognizeEngine"'),
                        head.index('class="ed-batches-actions"'),
                        "识别下拉排在配置按钮左侧")
        basket = html[html.index('class="ed-basket-col"'):]
        self.assertNotIn('id="edLayoutEngine"', basket,
                         "收集筐那一栏不再摆引擎下拉，才能整体上移")


class RefreshIconTest(unittest.TestCase):
    """【重新识别】改成浏览器刷新那种「圆环 + 顺时针三角箭头」。"""

    def test_01_return_icon_is_a_near_full_ring_with_a_triangle(self) -> None:
        js = read("ui_batch_view.js")
        hit = re.search(r'return: "(M[^"]+)"', js)
        self.assertIsNotNone(hit, "ICON_PATHS.return 必须是手写路径")
        path = hit.group(1)
        self.assertIn("A8 8 0 1 1", path, "近乎整圈的大弧")
        self.assertTrue(path.rstrip().endswith("Z"), "箭头是一个闭合三角")
        self.assertNotIn("M3 12", path, "旧的钩形弧箭头必须退场")
        self.assertGreaterEqual(path.count("L"), 2, "三角箭头有两条斜边")
        self.assertNotIn("<img", js)
        self.assertNotIn("cdn.", js.lower())


if __name__ == "__main__":
    unittest.main()
