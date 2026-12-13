# -*- coding: utf-8 -*-
"""关系不等号按记号标准字典收敛（写路/比对态/回填链同一口径）。

字典里 ``关系不等`` 每组的默认变体是唯一目标：命令变体（``\\geq``）、裸符号
（``>`` ``>=``）、Unicode（``≥``）都收成当前默认。老师改默认后目标立即跟随；
不往闭集种子里加变体、不碰 ``\\text{}`` 与数学段外正文、不改语义。

运行：``.venv/Scripts/python.exe -m unittest tests.test_latex_relation_symbols``
隔离：``JZO_DATA_DIR`` 指临时目录，整机库全在副本里，不碰用户 ``data/``。
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

try:  # 录题后端已迁入插件：把模块名挂回历史路径供回填链断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import pathlib as _path
    import sys as _sys
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

from app.core.content import latex_norm, question_text
from app.core.ingest.intake import notation


class RelationSymbolTestBase(unittest.TestCase):
    """每个用例一份临时整机库＋全量种子（含关系不等 19 组）。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()
        self._old = os.environ.get("JZO_DATA_DIR")
        os.environ["JZO_DATA_DIR"] = str(self.data)
        latex_norm.import_seed()

    def tearDown(self) -> None:
        if self._old is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = self._old
        self.tmp.cleanup()

    def _variant_id(self, entry_key: str, code: str) -> int:
        entry = latex_norm.get_entry(entry_key)
        return next(v["id"] for v in entry["variants"] if v["latex_code"] == code)


class CommandAliasTest(RelationSymbolTestBase):
    def test_01_command_variants_converge_to_default(self) -> None:
        cases = {
            r"$x\geq 5$": r"$x\geqslant 5$",
            r"$x\ge 5$": r"$x\geqslant 5$",
            r"$x\geqslant 5$": r"$x\geqslant 5$",
            r"$x\leq 5$": r"$x\leqslant 5$",
            r"$x\leqslant 5$": r"$x\leqslant 5$",
            r"$x\neq 5$": r"$x\ne 5$",
            r"$x\ne 5$": r"$x\ne 5$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                out = latex_norm.clean(source)
                self.assertEqual(out["text"], expected)
                if source != expected:
                    self.assertIn("symbols", out["rules"])
                # 比对态去掉空白，只比记号本身。
                self.assertEqual(latex_norm.clean(source, compare=True)["text"],
                                 expected.replace(" ", ""))

    def test_02_single_command_symbols_are_stable(self) -> None:
        for source in (r"$x\lt 2$", r"$x\gt 2$", r"$a\equiv b$",
                       r"$a\gg b$", r"$a\ll b$", r"$a\prec b$"):
            with self.subTest(source=source):
                self.assertEqual(latex_norm.clean(source)["text"], source)


class GlyphAliasTest(RelationSymbolTestBase):
    def test_01_ascii_and_unicode_glyphs_converge(self) -> None:
        cases = {
            r"$x > 2$": r"$x \gt 2$",
            r"$x<2$": r"$x\lt2$",
            r"$x >= 2$": r"$x \geqslant 2$",
            r"$x<=2$": r"$x\leqslant2$",
            r"$x ≥ 2$": r"$x \geqslant 2$",
            r"$x ≤ 2$": r"$x \leqslant 2$",
            r"$x ≠ 2$": r"$x \ne 2$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(latex_norm.clean(source)["text"], expected)

    def test_02_arrow_and_double_characters_are_not_glyphs(self) -> None:
        for source in (r"$a->b$", r"$a=>b$", r"$a<>b$"):
            with self.subTest(source=source):
                self.assertEqual(latex_norm.clean(source)["text"], source)

    def test_03_negative_operand_still_converges(self) -> None:
        self.assertEqual(latex_norm.clean(r"$x>-2$")["text"], r"$x\gt-2$")


class DefaultSwitchTest(RelationSymbolTestBase):
    def test_01_le_choice_drives_command_and_glyph(self) -> None:
        self.assertEqual(latex_norm.clean(r"$x\leqslant 1$")["text"], r"$x\leqslant 1$")
        latex_norm.choose_default("le", self._variant_id("le", r"\le"))
        self.assertEqual(latex_norm.clean(r"$x\leqslant 1$")["text"], r"$x\le 1$")
        self.assertEqual(latex_norm.clean(r"$x\leq 1$")["text"], r"$x\le 1$")
        self.assertEqual(latex_norm.clean(r"$x ≤ 1$")["text"], r"$x \le 1$")
        self.assertEqual(latex_norm.clean(r"$x <= 1$")["text"], r"$x \le 1$")
        self.assertEqual(latex_norm.glyph_aliases()["≤"], "le")
        # 宿主归一入口与插件回填链都拿同一份当前默认。
        self.assertEqual(question_text.normalize_latex(r"$x\leqslant 1$"), r"$x\le 1$")
        self.assertEqual(notation.clean(r"$x ≤ 1$"), r"$x \le 1$")

    def test_02_ge_choice_drives_command_and_glyph(self) -> None:
        latex_norm.choose_default("ge", self._variant_id("ge", r"\ge"))
        self.assertEqual(latex_norm.clean(r"$x\geqslant 1$")["text"], r"$x\ge 1$")
        self.assertEqual(latex_norm.clean(r"$x\geq 1$")["text"], r"$x\ge 1$")
        self.assertEqual(latex_norm.clean(r"$x ≥ 1$")["text"], r"$x \ge 1$")
        self.assertEqual(latex_norm.clean(r"$x >= 1$")["text"], r"$x \ge 1$")
        self.assertEqual(latex_norm.glyph_aliases()["≥"], "ge")

    def test_03_reset_restores_factory_default(self) -> None:
        latex_norm.choose_default("ge", self._variant_id("ge", r"\ge"))
        self.assertEqual(latex_norm.clean(r"$x ≥ 1$")["text"], r"$x \ge 1$")
        latex_norm.reset_default("ge")
        self.assertEqual(latex_norm.clean(r"$x ≥ 1$")["text"], r"$x \geqslant 1$")


class ScopeAndIdempotenceTest(RelationSymbolTestBase):
    def test_01_text_group_and_prose_are_untouched(self) -> None:
        self.assertEqual(latex_norm.clean(r"$\text{a>b}$")["text"], r"$\text{a>b}$")
        self.assertEqual(latex_norm.clean(r"$\text{ 或 } x > 2$")["text"],
                         r"$\text{ 或 } x \gt 2$")
        self.assertEqual(latex_norm.clean(r"正文 x > 2 不动")["text"],
                         r"正文 x > 2 不动")

    def test_02_notin_semantics_never_become_ne(self) -> None:
        for source in (r"$x\notin A$", r"$x\not\subset A$"):
            with self.subTest(source=source):
                self.assertEqual(latex_norm.clean(source)["text"], source)

    def test_03_cases_and_align_structure_preserved(self) -> None:
        source = r"$\begin{cases}x>0\\y<0\end{cases}$"
        out = latex_norm.clean(source)["text"]
        self.assertEqual(out, r"$\begin{cases}x\gt0\\y\lt0\end{cases}$")
        self.assertIn(r"\begin{cases}", out)
        self.assertIn(r"\end{cases}", out)
        self.assertEqual(out.count(r"\\"), 1)

    def test_04_write_and_compare_are_idempotent(self) -> None:
        source = (r"$x\geq 2,\ y\leq 3,\ z\neq 4,\ 5 > w,\ v ≥ 6$；"
                  r"正文 7 < 8 不动")
        once = latex_norm.clean(source)["text"]
        self.assertEqual(latex_norm.clean(once)["text"], once)
        compared = latex_norm.clean(source, compare=True)["text"]
        self.assertEqual(latex_norm.clean(compared, compare=True)["text"], compared)

    def test_05_plugin_ingest_chain_shares_the_dictionary(self) -> None:
        source = r"已知 $x\geq 2$ 且 $y ≤ 3$，比较 $a>b$。"
        expected = r"已知 $x\geqslant 2$ 且 $y \leqslant 3$，比较 $a\gt b$。"
        self.assertEqual(notation.clean(source), expected)
        self.assertEqual(notation.clean(expected), expected)


if __name__ == "__main__":
    unittest.main()
