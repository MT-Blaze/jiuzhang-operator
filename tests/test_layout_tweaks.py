# -*- coding: utf-8 -*-
"""版式小刀卡（2026-12-07）：排序 / 筛选钮贴身标题、两栏分栏拖动、重新识别图标。

真机口径（分栏拖动、上下限、比例持久化、误触文件框、图标外观）由
tests/layout_tweak_probe.py 在隔离底座里取证；这里只钉可静态判定的部分。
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


class BatchSplitTest(unittest.TestCase):
    """「批次列表 | 收集筐」之间的分栏拖动：两栏互补、比例落草稿、双击复位。"""

    def test_01_the_divider_sits_between_the_two_columns(self) -> None:
        html = read("index.html")
        self.assertIn('id="edBatchesBody"', html)
        self.assertIn('id="edBatchCol"', html)
        self.assertIn('id="edBasketCol"', html)
        self.assertIn('<script src="ui_batch_split.js"></script>', html,
                      "分栏模块必须真的被加载")
        self.assertLess(html.index('id="edBatchCol"'), html.index('id="edBatchSplit"'))
        self.assertLess(html.index('id="edBatchSplit"'), html.index('id="edBasketCol"'),
                        "分隔条必须夹在两栏之间")
        split = html[html.index('id="edBatchSplit"'):html.index("</div>", html.index('id="edBatchSplit"'))]
        self.assertIn('role="separator"', split)
        self.assertIn('aria-orientation="vertical"', split)
        self.assertIn('tabindex="0"', split, "分隔条要能键盘调宽")
        self.assertNotIn("edBasketGrip", html, "筐右缘的旧把手必须退场")
        self.assertNotIn("ed-basket-grip", html)

    def test_02_drag_changes_both_columns_and_stores_the_ratio(self) -> None:
        js = read("ui_batch_split.js")
        self.assertIn('var PERSIST_KEY = "editor:v2:batch_split";', js)
        self.assertIn("var DEFAULT_RATIO = 0.618;", js, "默认回到现有黄金分割")
        self.assertIn("var MIN_LEFT = 260;", js)
        self.assertIn("var MIN_RIGHT = 240;", js)
        self.assertIn('bodyEl.style.gridTemplateColumns = left + "px " + right + "px";', js,
                      "拖动改的是整条栅格，两栏之和恒等于可用宽度")
        self.assertIn("var right = total - left;", js, "收集筐永远吃掉右栏剩余宽度")
        self.assertIn('hostCall("draft.save", { key: PERSIST_KEY, value: { ratio: ratio } })', js,
                      "存比例而不是像素")
        self.assertIn('hostCall("draft.load", { key: PERSIST_KEY })', js)
        self.assertIn("event.clientX - drag.startX", js)
        self.assertIn('window.addEventListener("resize"', js,
                      "窗口变化按比例还原")
        self.assertIn("applyRatio(DEFAULT_RATIO)", js, "双击 / Home 复位")
        self.assertIn("setPointerCapture", js)
        self.assertIn("if (batchSplit) batchSplit.wire();", read("ui_intake.js"))
        self.assertNotIn("ed-basket-grip", read("ui_intake.js"))

    def test_03_the_basket_fills_the_right_column_and_the_divider_is_thin(self) -> None:
        css = read("layout.css")
        body = css_rule(css, ".ed-batches-body")
        self.assertIn("position: relative", body, "分隔条 absolute 在两栏缝隙正中")
        self.assertIn("grid-template-columns: 1.618fr 1fr", body,
                      "JS 未介入时的默认比例仍是黄金分割")
        basket = css_rule(css, ".ed-basket")
        self.assertIn("width: 100%", basket, "筐必须铺满右栏，不再自带定宽")
        self.assertNotIn("--ed-basket-w", basket)
        split = css_rule(css, ".ed-batch-split")
        self.assertIn("cursor: col-resize", split)
        self.assertIn("top: 0", split, "贯穿整个内容高度")
        self.assertIn("bottom: 0", split)
        line = css_rule(css, ".ed-batch-split::before")
        self.assertIn("width: 1px", line, "默认只留一条 1px 分隔线")
        self.assertNotIn(".ed-basket-grip", css, "旧把手样式必须退场")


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
