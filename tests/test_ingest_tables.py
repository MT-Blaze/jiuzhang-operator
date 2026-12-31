"""MinerU 表格 HTML → LaTeX tabular（2026-12-14 卡）单测。

覆盖：干净表、``<$td>``/``$ $`` 脏表、幂等、转换失败保原文，以及入库包裹
（``math_wrap.apply_document``）不会再把表格正文包成 ``$...$``。
另外覆盖单题识别链路的 Markdown 竖线表（表头＋分隔行＋列数一致才转）、
表格保护（stash/restore）与真实落库（save_draft → doc_json 只剩 tabular）。

样本形状取自 B-005 Q15（干净表）与 Q19（``<$td>`` 脏表），这里用等价的
只读字符串复刻，不读生产批次、不写库；落库用例走 tests 包默认的隔离临时库。
运行：``.venv/Scripts/python.exe -m unittest tests.test_ingest_tables``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys
    import pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import unittest

from app.core.ingest.intake import math_wrap, tables

# B-005 Q15 形状：两行两列，单元格里是普通文字与行内公式。
CLEAN = ("<table><tr><td>分组</td><td>频数</td></tr>"
         "<tr><td>$[0,10)$</td><td>12</td></tr></table>")
# B-005 Q19 形状：标签被污染成 <$td>，单元格首尾留着 $ $ / 落单美元。
DIRTY = ("<table><tr><$td>1</td><td>$ $</td></tr>"
         "<tr><td>2$</td><td>$3</td></tr></table>")
# 单题识别链路的 Markdown 竖线表形状：表头＋对齐分隔行＋两行数据。
MARKDOWN = ("| 分组 | 频数 $f_i$ |\n"
            "| :--- | ---: |\n"
            "| $[0,10)$ | 12 |\n"
            "| 合计 | 30 |")


class CleanTableTest(unittest.TestCase):
    def test_clean_table_becomes_tabular(self) -> None:
        out = tables.convert_html_tables(CLEAN)
        self.assertNotIn("<table", out)
        self.assertIn(r"\begin{tabular}", out)
        self.assertIn(r"\end{tabular}", out)
        self.assertIn("分组 & 频数", out)
        self.assertIn("$[0,10)$ & 12", out)
        self.assertIn(r"\\ \hline", out)

    def test_cell_ampersand_is_escaped(self) -> None:
        out = tables.convert_html_tables(
            "<table><tr><td>A &amp; B</td><td>C</td></tr></table>")
        self.assertIn(r"A \& B & C", out)

    def test_cell_inline_formula_is_kept_verbatim(self) -> None:
        out = tables.convert_html_tables(
            "<table><tr><td>$f(x)=x^2$</td><td>$\\dfrac{1}{2}$</td></tr></table>")
        self.assertIn(r"$f(x)=x^2$ & $\dfrac{1}{2}$", out)


class DirtyTableTest(unittest.TestCase):
    def test_polluted_tags_and_empty_math_are_cleaned(self) -> None:
        out = tables.convert_html_tables(DIRTY)
        self.assertNotIn("<", out)
        self.assertNotIn("$ $", out)
        self.assertIn("1 &", out)
        self.assertIn("2 & 3", out)

    def test_conversion_is_idempotent(self) -> None:
        once = tables.convert_html_tables(DIRTY)
        self.assertEqual(tables.convert_html_tables(once), once)

    def test_broken_table_keeps_original_text(self) -> None:
        broken = "<table><tr>没有单元格</tr></table>"
        self.assertEqual(tables.convert_html_tables(broken), broken)

    def test_text_without_table_is_untouched(self) -> None:
        text = "求 $x+1=2$ 的解。"
        self.assertEqual(tables.convert_html_tables(text), text)


# B-005 Q15 真实形状：MinerU 在真公式两侧又带一对空数学对（``$ $x$ $``）。
Q15_TABLE = (
    "<table>"
    r"<tr><td> $2x - \dfrac{\pi}{6}$ $</td><td>0</td><td></td><td></td><td></td>"
    r"<td>$ $2\pi$ $</td></tr>"
    r"<tr><td>$ $x$ $</td><td></td><td></td><td></td><td></td><td></td></tr>"
    r"<tr><td>$ $f(x)$ $</td><td></td><td></td><td></td><td></td><td></td></tr>"
    "</table>"
)


class PollutedMathBoundaryTest(unittest.TestCase):
    """空数学对贴着真公式时，摘掉的是污染，不是公式定界符。"""

    def test_q15_polluted_cells_keep_formula_delimiters(self) -> None:
        out = tables.convert_html_tables(Q15_TABLE)
        self.assertIn(r"$2x - \dfrac{\pi}{6}$", out)
        self.assertIn("$2\\pi$", out)
        self.assertIn("$x$", out)
        self.assertIn("$f(x)$", out)
        self.assertNotIn("$ $", out)

    def test_clean_cell_formula_is_not_mistaken_for_delimiters(self) -> None:
        out = tables.convert_html_tables(
            "<table><tr><td>$2x - \\dfrac{\\pi}{6}$</td><td>0</td></tr></table>")
        self.assertIn(r"$2x - \dfrac{\pi}{6}$ & 0", out)

    def test_legit_spaced_formula_is_kept(self) -> None:
        out = tables.convert_html_tables(
            "<table><tr><td>$ x $</td><td>频数 $f_i$ 人</td></tr></table>")
        self.assertIn("$ x $ & 频数 $f_i$ 人", out)

    def test_clean_table_with_interval_formula_is_unchanged(self) -> None:
        out = tables.convert_html_tables(CLEAN)
        self.assertIn("$[0,10)$ & 12", out)

    def test_dirty_table_result_is_unchanged(self) -> None:
        out = tables.convert_html_tables(DIRTY)
        self.assertIn("1 &", out)
        self.assertIn("2 & 3", out)
        self.assertNotIn("$ $", out)
        self.assertNotIn("<", out)

    def test_q15_table_shape_and_idempotence(self) -> None:
        out = tables.convert_html_tables(Q15_TABLE)
        self.assertIn(r"\begin{tabular}{|c|c|c|c|c|c|}", out)
        self.assertNotIn("<table", out)
        self.assertEqual(tables.convert_html_tables(out), out)


class SpanPreserveTest(unittest.TestCase):
    """rowspan/colspan 保留为 \\multirow/\\multicolumn，不展开成重复行。"""

    def test_rowspan_colspan_preserved_as_latex(self) -> None:
        html = (
            '<table><tr><td>行政区</td><td>门类</td><td>个数</td></tr>'
            '<tr><td rowspan="2">东城区</td><td>A: 革命遗址</td><td>3</td></tr>'
            '<tr><td>C: 古建筑</td><td>5</td></tr>'
            '<tr><td colspan="2">合计</td><td>8</td></tr></table>')
        out = tables.convert_html_tables(html)
        self.assertIn(r"\multirow{2}{*}{东城区}", out)
        self.assertIn(r"\multicolumn{2}{c}{合计}", out)
        self.assertEqual(out.count("东城区"), 1, "合并单元格不许展开成重复行")
        self.assertNotIn("<table", out)
        self.assertEqual(tables.convert_html_tables(out), out)


class WrapProtectionTest(unittest.TestCase):
    def test_apply_document_converts_stem_options_and_solution(self) -> None:
        document = {
            "stem": CLEAN,
            "options": [{"key": "A", "content": DIRTY}],
            "solution": DIRTY,
        }
        math_wrap.apply_document(document)
        for field in (document["stem"],
                      document["options"][0]["content"],
                      document["solution"]):
            self.assertNotIn("<table", field)
            self.assertIn(r"\begin{tabular}", field)

    def test_tabular_is_not_wrapped_again(self) -> None:
        tabular = tables.convert_html_tables(CLEAN)
        self.assertEqual(math_wrap.wrap_text(tabular), tabular)
        self.assertEqual(math_wrap.wrap_math_text(tabular), tabular)

    def test_failed_html_table_is_protected_from_wrapping(self) -> None:
        broken = "题干前<table><tr>没有单元格</tr></table>题干后"
        self.assertEqual(math_wrap.wrap_text(broken), broken)


class MarkdownTableTest(unittest.TestCase):
    """Markdown 竖线表 → tabular：只认表头＋分隔行＋列数一致的块，其余一字不动。"""

    def test_markdown_table_becomes_tabular(self) -> None:
        out = tables.convert_markdown_tables(MARKDOWN)
        self.assertNotIn("| :---", out)
        self.assertNotIn("| 分组", out)
        self.assertIn(r"\begin{tabular}{|c|c|}", out)
        self.assertIn(r"\end{tabular}", out)
        self.assertIn("分组 & 频数 $f_i$", out)
        self.assertIn("$[0,10)$ & 12", out)
        self.assertIn("合计 & 30", out)
        self.assertEqual(out.count(r"\\ \hline"), 3, "表头 + 两行数据共三行")
        self.assertIn(r"\hline", out.split("\n")[1])

    def test_alignment_colons_are_decorations_not_content(self) -> None:
        out = tables.convert_markdown_tables(
            "| a | b | c |\n| :--- | :---: | ---: |\n| 1 | 2 | 3 |")
        self.assertNotIn("---", out)
        self.assertNotIn(":", out)
        self.assertIn("a & b & c", out)
        self.assertIn("1 & 2 & 3", out)

    def test_cell_formula_and_text_are_kept_verbatim(self) -> None:
        out = tables.convert_markdown_tables(
            "| 项目 | 表达式 |\n| --- | --- |\n| 甲 | $x^{2}+\\dfrac{1}{2}$ |")
        self.assertIn(r"甲 & $x^{2}+\dfrac{1}{2}$", out)

    def test_ampersand_is_escaped_and_escaped_pipe_is_one_cell(self) -> None:
        out = tables.convert_markdown_tables(
            "| A & B | a \\| b |\n| --- | --- |\n| 1 | 2 |")
        self.assertIn(r"A \& B & a | b", out)
        self.assertIn("1 & 2", out)

    def test_column_mismatch_keeps_original_text(self) -> None:
        broken = "题干\n| a | b |\n| --- | --- |\n| 1 | 2 | 3 |\n题干后"
        self.assertEqual(tables.convert_markdown_tables(broken), broken)

    def test_separator_without_header_is_not_a_table(self) -> None:
        text = "| --- | --- |\n| 1 | 2 |"
        self.assertEqual(tables.convert_markdown_tables(text), text)

    def test_math_pipe_is_not_mistaken_for_a_table(self) -> None:
        for text in ("$|x|$", "绝对值 $|x|$ 的定义。", "求 $\\left|x-1\\right|$ 的最小值。"):
            with self.subTest(text=text):
                self.assertEqual(tables.convert_markdown_tables(text), text)

    def test_text_without_table_is_untouched(self) -> None:
        text = "求 $x+1=2$ 的解。"
        self.assertEqual(tables.convert_markdown_tables(text), text)

    def test_markdown_conversion_is_idempotent(self) -> None:
        once = tables.convert_markdown_tables(MARKDOWN)
        self.assertEqual(tables.convert_markdown_tables(once), once)

    def test_collapsed_single_line_table_becomes_tabular(self) -> None:
        # B-191 第 18 题「附：临界值表」形状：三行被并成一行，行间只剩 ||。
        collapsed = MARKDOWN.replace("\n", "")
        self.assertIn("||", collapsed)
        out = tables.convert_markdown_tables(collapsed)
        self.assertNotIn("| ---", out)
        self.assertIn(r"\begin{tabular}{|c|c|}", out)
        self.assertIn("分组 & 频数 $f_i$", out)
        self.assertIn("$[0,10)$ & 12", out)
        self.assertIn("合计 & 30", out)
        self.assertEqual(out.count(r"\\ \hline"), 3)

    def test_b191_alpha_table_collapsed_becomes_tabular(self) -> None:
        text = ("附：\n\n| $\\alpha$ | 0.10 | 0.05 | 0.010 | 0.005 | 0.001 |"
                "| --- | --- | --- | --- | --- | --- |"
                "| $x_\\alpha$ | 2.706 | 3.841 | 6.635 | 7.879 | 10.828 |")
        out = tables.convert_markdown_tables(text)
        self.assertIn(r"\begin{tabular}{|c|c|c|c|c|c|}", out)
        self.assertIn("$\\alpha$ & 0.10", out)
        self.assertIn("$x_\\alpha$ & 2.706", out)
        self.assertNotIn("| ---", out)

    def test_double_pipe_without_separator_is_not_a_table(self) -> None:
        text = "| a || b |"
        self.assertEqual(tables.convert_markdown_tables(text), text)

    def test_pipe_inside_math_cell_is_not_a_separator(self) -> None:
        out = tables.convert_markdown_tables(
            "| $|x|$ | $y$ |\n| --- | --- |\n| 1 | 2 |")
        self.assertIn("$|x|$ & $y$", out)

    def test_convert_fields_covers_markdown_in_every_field(self) -> None:
        document = {
            "stem": MARKDOWN,
            "options": [{"key": "A", "content": MARKDOWN}],
            "solution": MARKDOWN,
            "answer": {"content": MARKDOWN, "final": MARKDOWN},
        }
        tables.convert_fields(document)
        fields = [document["stem"], document["options"][0]["content"],
                  document["solution"], document["answer"]["content"],
                  document["answer"]["final"]]
        for field in fields:
            self.assertIn(r"\begin{tabular}", field)
            self.assertNotIn("| ---", field)


class StashTableTest(unittest.TestCase):
    """表格保护：本地 VLM 记号归一期间表格不许被包成公式。"""

    def test_stash_and_restore_round_trip_html(self) -> None:
        text = "前\n" + tables.convert_html_tables(CLEAN) + "\n后"
        stashed, blocks = tables.stash_tables(text)
        self.assertEqual(len(blocks), 1)
        self.assertNotIn(r"\begin{tabular}", stashed)
        self.assertIn("\u0000TAB0\u0000", stashed)
        self.assertEqual(tables.restore_tables(stashed, blocks), text)

    def test_markdown_is_converted_before_stashing(self) -> None:
        stashed, blocks = tables.stash_tables("前\n" + MARKDOWN + "\n后")
        self.assertNotIn("| ---", stashed)
        self.assertEqual(len(blocks), 1)
        self.assertIn(r"\begin{tabular}", blocks[0])
        self.assertIn(r"\begin{tabular}", tables.restore_tables(stashed, blocks))

    def test_no_table_is_zero_change(self) -> None:
        text = "求 $x+1=2$ 的解。"
        stashed, blocks = tables.stash_tables(text)
        self.assertEqual((stashed, blocks), (text, []))
        self.assertEqual(tables.restore_tables(text, []), text)


class SaveDraftTableTest(unittest.TestCase):
    """真实落库：save_draft 进池子后 doc_json 里只许有 tabular，不许留 <table>。

    走 tests 包默认的隔离临时库（不设 ``JZO_ALLOW_REAL_DATA``），不碰生产 data/。
    """

    def setUp(self) -> None:
        from app.core import wire  # noqa: F401 - 确认别名已装好，再取服务
        from app.core.pending import service
        from tests import data_isolation

        self.service = service
        self.wire = wire
        self.root = data_isolation.current_root()
        self.assertIsNotNone(self.root, "测试进程必须走默认隔离临时目录")
        self.addCleanup(self._settle_dedupe_threads)

    def _settle_dedupe_threads(self, timeout: float = 20.0) -> None:
        import threading
        import time

        stragglers = [thread for thread in threading.enumerate()
                      if getattr(thread, "name", "") == "jzo-dedupe-warm"]
        deadline = time.monotonic() + timeout
        for thread in stragglers:
            thread.join(max(0.1, deadline - time.monotonic()))
        alive = [thread.name for thread in stragglers if thread.is_alive()]
        self.assertFalse(alive, "后台初查线程没收口：" + str(alive))

    def _stored(self, pending_id: str) -> dict:
        import sqlite3
        from pathlib import Path

        con = sqlite3.connect(str(Path(self.root) / "pending.db"))
        con.row_factory = sqlite3.Row
        try:
            row = con.execute("SELECT doc_json FROM pending_questions WHERE id = ?",
                              (pending_id,)).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, "池子里没有这条：" + pending_id)
        return self.wire.loads(row["doc_json"])

    def test_html_table_becomes_tabular_in_doc_json(self) -> None:
        item = {"question": {
            "type": "solution",
            "stem": "统计如下：\n" + CLEAN + "\n求平均数。",
            "answer": {"kind": "text", "content": "12"},
            "solution": "见下表\n" + CLEAN + "\n得 $12$。",
            "difficulty": "L2",
        }, "page_no": 1}
        saved = self.service.save_draft([item])
        stored = self._stored(saved["saved_ids"][0])
        for field in (stored["stem"], stored["solution"]):
            self.assertNotIn("<table", field)
            self.assertIn(r"\begin{tabular}", field)
            self.assertIn(r"\end{tabular}", field)
        self.assertIn("分组 & 频数", stored["stem"])
        self.assertIn("$[0,10)$ & 12", stored["solution"])


if __name__ == "__main__":
    unittest.main()
