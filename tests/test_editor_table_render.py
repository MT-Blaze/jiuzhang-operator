# -*- coding: utf-8 -*-
"""AI 识题表格 → tabular → 编辑器真渲染（Playwright）单测。

病根：单题识别的表格从来没换成 tabular，编辑器只认 tabular，预览阶段看不到表。
本模块在真 Chromium 里加载**真实的** ``dist/core_rich.js``，用识别链路实际产出的
tabular 字符串调 ``appendRich``，读真实 DOM：必须画出 ``table.ed-table``、行数正确、
单元格公式进 ``.ed-math``，且源码串不许原样露在正文里。

表格两种来源都验：HTML 表格（模型按新契约吐的）与 Markdown 竖线表（模型照旧吐的），
另外再验一遍「被折行合并过的 tabular」——识别链路的 ``clean_recognized_text``
会把 tabular 的行并成一行，这种形状也必须照样渲染成两行表。

不启动宿主服务，只加载静态 dist；起不来 Chromium 就 Skip（不算绿）。
运行：``.venv/Scripts/python.exe -m unittest tests.test_editor_table_render``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys
    import pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402
from app.core.content import question_text  # noqa: E402
from app.core.ingest.intake import tables  # noqa: E402

DIST = (plugin_source_root() or (ROOT / "plugins")) / "org.jiuzhang.editor" / "dist"

# 与 test_ai_recognize 同形状：两行两列，单元格里带行内公式。
TABLE_HTML = ("<table><tr><td>分组</td><td>频数 $f_i$</td></tr>"
              "<tr><td>$[0,10)$</td><td>12</td></tr></table>")
TABLE_MARKDOWN = ("| 分组 | 频数 $f_i$ |\n"
                  "| :--- | ---: |\n"
                  "| $[0,10)$ | 12 |")
SPAN_TABLE_HTML = (
    '<table><tr><td>行政区</td><td>门类</td><td>个数</td></tr>'
    '<tr><td rowspan="2">东城区</td><td>A: 革命遗址及革命纪念建筑物</td><td>3</td></tr>'
    '<tr><td>C: 古建筑及历史纪念建筑物</td><td>5</td></tr>'
    '<tr><td colspan="2">合计</td><td>8</td></tr></table>'
)


class EditorTableRenderTest(unittest.TestCase):
    """真浏览器渲染：tabular 必须画成表格，公式进 .ed-math。"""

    @classmethod
    def setUpClass(cls) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as error:  # pragma: no cover - 环境缺 playwright
            raise unittest.SkipTest("没装 playwright：" + str(error))
        # Chromium 起 profile 要 mkdtemp：临时目录钉在本仓库里，跑完还回去，
        # 不能把进程级 tempfile.tempdir 留给后面的测试模块。
        cls._tmp = Path(__file__).resolve().parent / ".editor_table_tmp"
        if cls._tmp.exists():
            shutil.rmtree(cls._tmp, ignore_errors=True)
        cls._tmp.mkdir(parents=True, exist_ok=True)
        cls._old_tempdir = tempfile.tempdir
        cls._old_env = {key: os.environ.get(key) for key in ("TEMP", "TMP")}
        for key in ("TEMP", "TMP"):
            os.environ[key] = str(cls._tmp)
        tempfile.tempdir = str(cls._tmp)
        cls._player = sync_playwright().start()
        try:
            cls._browser = cls._player.chromium.launch()
        except Exception as error:  # pragma: no cover - 环境缺浏览器
            cls._player.stop()
            cls._restore_temp()
            shutil.rmtree(cls._tmp, ignore_errors=True)
            raise unittest.SkipTest("Chromium 起不来：" + str(error))

    @classmethod
    def _restore_temp(cls) -> None:
        tempfile.tempdir = cls._old_tempdir
        for key, value in cls._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    @classmethod
    def tearDownClass(cls) -> None:
        cls._browser.close()
        cls._player.stop()
        cls._restore_temp()
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def render(self, text: str, entry: str = "appendRich") -> dict:
        page = self._browser.new_page()
        try:
            page.set_content('<!doctype html><meta charset="utf-8"><body></body>')
            page.add_script_tag(path=str(DIST / "core_rich.js"))
            return page.evaluate(
                """([text, entry]) => {
                  const rich = window.JzoEditorRich.create({});
                  const host = document.createElement('div');
                  document.body.appendChild(host);
                  rich[entry](host, text);
                  const out = {
                    tables: host.querySelectorAll('table.ed-table').length,
                    rows: host.querySelectorAll('table.ed-table tr').length,
                    heads: host.querySelectorAll('table.ed-table th').length,
                    cells: host.querySelectorAll('table.ed-table td').length,
                    math: [...host.querySelectorAll('.ed-math')].map((n) => n.textContent),
                    cellMath: host.querySelectorAll('table.ed-table .ed-math').length,
                    firstCell: (host.querySelector('table.ed-table td') || {textContent: ''}).textContent,
                    cellSpans: [...host.querySelectorAll('table.ed-table td')].map((td) => ({
                      rowspan: td.getAttribute('rowspan'),
                      colspan: td.getAttribute('colspan'),
                      textAlign: getComputedStyle(td).textAlign,
                      verticalAlign: getComputedStyle(td).verticalAlign,
                      text: td.textContent,
                    })),
                    text: host.innerText,
                    innerHTML: host.innerHTML,
                  };
                  host.remove();
                  return out;
                }""", [text, entry])
        finally:
            page.close()

    def test_01_html_table_tabular_renders_a_real_table(self) -> None:
        tabular = tables.convert_tables(TABLE_HTML)
        row = self.render(tabular)
        self.assertEqual(row["tables"], 1, "tabular 必须画成 table.ed-table")
        self.assertEqual(row["rows"], 2, "两行数据共两行")
        self.assertEqual(row["heads"], 0, "tabular 没有表头语义，首行不许自动走 th 加粗")
        self.assertEqual(row["cells"], 4, "两行四格全部走 td")
        self.assertEqual(len(row["math"]), 2, "两个单元格公式都要进 .ed-math")
        self.assertIn("分组", row["text"])
        self.assertIn("12", row["text"])

    def test_02_markdown_table_tabular_renders_the_same_shape(self) -> None:
        tabular = tables.convert_tables(TABLE_MARKDOWN)
        row = self.render(tabular)
        self.assertEqual((row["tables"], row["rows"], row["heads"], row["cells"]),
                         (1, 2, 0, 4))
        self.assertEqual(len(row["math"]), 2)
        self.assertIn("12", row["text"])
        self.assertNotIn("| ---", row["text"])

    def test_03_line_merged_tabular_still_renders(self) -> None:
        """识别链路的折行合并会把 tabular 并成一行：这种形状也得画成表。"""
        merged = question_text.clean_recognized_text(
            tables.convert_tables(TABLE_HTML), "", "题干")["text"]
        self.assertNotIn("\n\\hline", merged, "样本必须先真的被合并过，否则用例无效")
        row = self.render(merged)
        self.assertEqual(row["tables"], 1)
        self.assertEqual(row["rows"], 2)
        self.assertEqual(len(row["math"]), 2)

    def test_04_editor_body_entry_renders_tabular_without_leaking_source(self) -> None:
        """画布正文走 appendBody：表格独自成块，列定义与 tabular 源码都不许露出来。"""
        tabular = tables.convert_tables(TABLE_HTML)
        row = self.render(tabular, "appendBody")
        self.assertEqual(row["tables"], 1)
        self.assertEqual(row["rows"], 2)
        self.assertEqual(len(row["math"]), 2)
        self.assertNotIn("tabular", row["text"], "tabular 源码不许露在正文里")
        self.assertNotIn("c|", row["text"], "列定义不许漏进单元格")

    def test_05_option_entry_keeps_column_spec_out_of_first_cell(self) -> None:
        """选项正文走 appendRich：整段 tabular 是单个 token，列定义不许粘进首格。

        病根：旧代码拿 ``token.indexOf("}")`` 当表体起点，那个 ``}`` 是
        ``\\begin{tabular}`` 环境名自己的闭合括号，``{|c|c|}`` 于是漏进首格。
        """
        tabular = tables.convert_tables(TABLE_HTML)
        self.assertTrue(tabular.startswith("\\begin{tabular}"), "样本必须是 tabular 单 token")
        self.assertIn("{|c|c|}", tabular, "样本必须带列定义，否则用例验不到病灶")
        row = self.render(tabular)
        self.assertEqual(row["tables"], 1, "选项里的 tabular 必须画成 table.ed-table")
        self.assertEqual(row["rows"], 2, "两行数据共两行")
        self.assertEqual(row["heads"], 0, "tabular 没有表头语义，首行不许自动走 th 加粗")
        self.assertEqual(row["cells"], 4, "两行四格全部走 td")
        self.assertNotIn("{|c|c|}", row["firstCell"], "列定义不许粘在首格文字前面")
        self.assertNotIn("tabular", row["firstCell"], "tabular 源码不许进首格")
        self.assertEqual(row["firstCell"].strip(), "分组", "首行首格只该剩真实内容")
        self.assertNotIn("{|c|c|}", row["text"])
        self.assertNotIn("tabular", row["text"])
        self.assertGreaterEqual(row["cellMath"], 1, "单元格公式仍要进 .ed-math")
        self.assertEqual(row["cellMath"], 2, "两个单元格公式都要渲染出来")

    def test_06_merged_cells_render_as_td_spans_and_center(self) -> None:
        """rowspan/colspan 保留为真合并单元格，且居中（含合并格）。"""
        tabular = tables.convert_tables(SPAN_TABLE_HTML)
        self.assertIn(r"\multirow{2}{*}{东城区}", tabular)
        self.assertIn(r"\multicolumn{2}{c}{合计}", tabular)
        row = self.render(tabular)
        self.assertEqual(row["tables"], 1)
        self.assertEqual(row["rows"], 4)
        self.assertEqual(row["cells"], 10, "合并格不重复：3+3+2+2=10 个 td")
        first = row["cellSpans"][3]
        self.assertEqual(first["text"], "东城区")
        self.assertEqual(first["rowspan"], "2")
        self.assertIsNone(first["colspan"])
        total = [c for c in row["cellSpans"] if c["text"] == "合计"][0]
        self.assertEqual(total["colspan"], "2")
        self.assertIsNone(total["rowspan"])
        self.assertEqual(row["cellSpans"].count(next(
            c for c in row["cellSpans"] if c["text"] == "东城区")), 1,
            "合并格文字只出现一次")
        for cell in row["cellSpans"]:
            self.assertEqual(cell["textAlign"], "center", cell["text"])
            self.assertEqual(cell["verticalAlign"], "middle", cell["text"])


if __name__ == "__main__":
    unittest.main()
