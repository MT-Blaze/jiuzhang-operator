# -*- coding: utf-8 -*-
"""版式小刀卡（2026-12-07）：排序 / 筛选钮贴身标题、收集筐可拖宽、重新识别图标。

真机口径（拖动、持久化、误触文件框、图标外观）由 tests/layout_tweak_probe.py
在隔离底座里取证；这里只钉可静态判定的部分。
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
    """三颗排序 / 筛选钮紧贴「待审核批次」右侧，配置入口仍钉在行尾。"""

    def test_01_sort_group_is_inserted_between_title_and_actions(self) -> None:
        js = read("ui_batch_view.js")
        self.assertIn('var actions = head.querySelector(".ed-batches-actions");', js)
        self.assertIn("if (actions) head.insertBefore(group, actions);", js,
                      "三颗钮必须插在标题与右侧配置组之间，不能接在配置组后面")
        self.assertIn("else head.appendChild(group);", js,
                      "只有找不到配置组时才退回行尾追加")
        css = read("layout.css")
        group = css_rule(css, ".ed-batch-sort-group")
        self.assertIn("align-self: center", group, "三颗钮与标题垂直居中")
        self.assertIn("margin-left: 2px", group,
                      "标题行有 12px gap，再补 2px≈14px；不许拉满整行")
        self.assertIn("flex: none", group)


class BasketWidthTest(unittest.TestCase):
    """收集筐：默认半列宽、右侧把手拖动、草稿代持、双击复位。"""

    def test_01_markup_has_a_separator_handle_inside_the_basket(self) -> None:
        html = read("index.html")
        start = html.index('class="ed-basket" id="edBasket"')
        end = html.index("</div>", html.index('id="edBasketGrip"'))
        basket = html[start:end]
        self.assertIn('id="edBasketGrip"', basket, "把手必须长在收集筐里")
        self.assertIn('role="separator"', basket)
        self.assertIn('aria-orientation="vertical"', basket)
        self.assertIn('tabindex="0"', basket, "把手要能键盘调宽")
        self.assertIn("双击恢复默认", basket, "双击复位写进 aria-label/title")

    def test_02_width_is_dragged_and_stored_through_the_host_draft(self) -> None:
        js = read("ui_basket_resize.js")
        self.assertIn('<script src="ui_basket_resize.js"></script>', read("index.html"),
                      "把手模块必须真的被加载")
        self.assertIn('var BASKET_WIDTH_KEY = "editor:v2:basket_width";', js)
        self.assertIn("var BASKET_MIN_W = 240;", js, "下限 240px，不能拖成一条线")
        self.assertIn("var BASKET_DEFAULT_RATIO = 0.5;", js, "首开取列宽一半")
        self.assertIn('hostCall("draft.save", { key: BASKET_WIDTH_KEY,', js,
                      "与排序选择同一套宿主草稿存取")
        self.assertIn('hostCall("draft.load", { key: BASKET_WIDTH_KEY })', js)
        self.assertIn("basketEl.style.width = width + \"px\";", js)
        self.assertIn("setPointerCapture", js)
        self.assertIn("event.clientX - drag.startX", js, "横向拖动改宽")
        intake = read("ui_intake.js")
        self.assertIn('".ed-basket-x, .ed-basket-go, .ed-basket-grip"', intake,
                      "点把手不许冒泡成「点筐选文件」")
        self.assertIn("if (event.target === basketGripEl) return;", intake,
                      "把手的 Enter / Space 归它自己，不弹文件框")
        self.assertIn("if (basketResize) basketResize.wire();", intake)
        self.assertIn("event.key === \"ArrowLeft\"", js)
        self.assertIn("basketDefaultWidth()", js, "双击 / Home 回到默认宽度")

    def test_03_css_defaults_and_limits_do_not_overflow(self) -> None:
        css = read("layout.css")
        basket = css_rule(css, ".ed-basket")
        self.assertIn("width: var(--ed-basket-w, 50%)", basket,
                      "首开半列宽；实际像素由脚本夹在 [240, 列宽] 后写内联")
        self.assertIn("max-width: 100%", basket, "窗口变窄也不许溢出中栏")
        grip = css_rule(css, ".ed-basket-grip")
        self.assertIn("cursor: col-resize", grip, "悬停是横向缩放光标")
        self.assertIn("touch-action: none", grip, "触屏拖动不带着页面滚")
        self.assertIn("body.ed-basket-resizing", css)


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
