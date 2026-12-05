# -*- coding: utf-8 -*-
"""记号方向对齐：静态兜底表与字典库闭集默认同向（有库 / 无库逐字一致）。

同一套记号标准有两处来源——

- latex_norm.db 的闭集默认（种子 latex_norm_seed.toml，ISO/GB-T 写法优先）；
- latex_style_dict.SYMBOL_ALIASES 静态兜底（库没初始化 / 库读坏时回落）。

两处方向反了就会同一个系统两种输出：有库回填 \\leqslant、无库回填 \\le。
本测试钉住三件事：

1. 同一批 8 条样例（\\le 家族、\\ge 家族、空集、根号）在「有库」「无库」
   两条路上的输出逐字相同；
2. 输出方向就是种子出厂默认（\\leqslant / \\geqslant / \\varnothing）；
3. 静态表的每个键在闭集别名映射里都有同一个目标（默认写法本身不进静态表）。

运行：.venv/Scripts/python.exe -m unittest tests.test_latex_alias_parity
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from app.core.content import latex_norm, latex_style_dict
from app.core.content.question_parser import normalize_latex

# 8 条：le 家族 3 条、ge 家族 3 条、空集 1 条、根号 1 条（无别名，验证不被误改）。
SAMPLES = (
    r"$a \le b$",
    r"$a \leq b$",
    r"$a \leqslant b$",
    r"$a \ge b$",
    r"$a \geq b$",
    r"$a \geqslant b$",
    r"$A=\emptyset$",
    r"$x=\sqrt{2}$",
)

# 种子出厂默认（ISO/GB-T）方向：非默认写法一律收作默认写法。
EXPECTED = (
    r"$a \leqslant b$",
    r"$a \leqslant b$",
    r"$a \leqslant b$",
    r"$a \geqslant b$",
    r"$a \geqslant b$",
    r"$a \geqslant b$",
    r"$A=\varnothing$",
    r"$x=\sqrt{2}$",
)


class AliasDirectionParityTest(unittest.TestCase):
    """有库 / 无库两条路的输出逐字一致，方向对齐种子默认。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._old = os.environ.get("JZO_DATA_DIR")

    def tearDown(self):
        if self._old is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = self._old
        self.tmp.cleanup()

    def _switch_mode(self, mode: str) -> None:
        """换一个独立的 data 根：字典库按路径缓存，两条路不会串味。"""
        target = self.root / mode
        target.mkdir()
        os.environ["JZO_DATA_DIR"] = str(target)

    def _clean_all(self) -> list[str]:
        return [latex_norm.clean(sample)["text"] for sample in SAMPLES]

    def test_01_with_and_without_db_are_byte_identical(self) -> None:
        self._switch_mode("with_db")
        latex_norm.import_seed()
        with_db = self._clean_all()

        self._switch_mode("without_db")
        self.assertIsNone(latex_norm.rewrite_aliases(), "空库必须回落静态兜底")
        without_db = self._clean_all()

        self.assertEqual(with_db, without_db, "同一个系统不许两种输出")
        for sample, got, want in zip(SAMPLES, with_db, EXPECTED):
            self.assertEqual(got, want, sample)

    def test_02_normalize_latex_agrees_with_both_paths(self) -> None:
        """normalize_latex 是静态表直读，也必须与库的默认方向同向。"""
        static = [normalize_latex(sample) for sample in SAMPLES]
        self.assertEqual(static, list(EXPECTED))

        self._switch_mode("with_db")
        latex_norm.import_seed()
        self.assertEqual(self._clean_all(), static)

    def test_03_static_keys_are_a_subset_of_closed_aliases(self) -> None:
        """静态表每个键都必须与闭集别名映射同目标；默认写法不进静态表。"""
        self._switch_mode("with_db")
        latex_norm.import_seed()
        closed = latex_norm.rewrite_aliases()
        self.assertIsNotNone(closed)
        for name, target in latex_style_dict.SYMBOL_ALIASES.items():
            self.assertEqual(closed.get(name), target, name)
        self.assertNotIn("leqslant", latex_style_dict.SYMBOL_ALIASES)
        self.assertNotIn("geqslant", latex_style_dict.SYMBOL_ALIASES)

    def test_04_idempotent_in_both_modes(self) -> None:
        self._switch_mode("with_db")
        latex_norm.import_seed()
        for sample in self._clean_all():
            self.assertEqual(latex_norm.clean(sample)["text"], sample)

        self._switch_mode("without_db")
        for sample in self._clean_all():
            self.assertEqual(latex_norm.clean(sample)["text"], sample)


if __name__ == "__main__":
    unittest.main()
