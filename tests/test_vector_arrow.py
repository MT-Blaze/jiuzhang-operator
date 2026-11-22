# -*- coding: utf-8 -*-
"""向量箭头几何绑定层（#VECTOR-ARROW-01）契约。

钉住六件事：
1. 单字母箭头 → ``$\\vec{x}$``，重音隔着换行照样绑得上；
2. 双字母箭头＋F075 箭杆吸收 → ``$\\overrightarrow{XY}$``（MT-Extra 与
   KingsoftExtra 两族都认，箭杆与箭头压线重叠也不漏吸）；
3. 找不到基字符（空字形／纯箭杆／几何不铺满）一律原样保留；
4. run 不跨 \\r\\n，跨度外的数字不并进 run；
5. 非 MathType/Kingsoft 族的私有区字符不受影响；
6. 包装文本能活着穿过写库清洗（冻结字典「不认识就不动」）。

运行：``.venv/Scripts/python.exe -m unittest tests.test_vector_arrow``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import unittest
from unittest import mock

from app.core.content import pua_symbols
from app.core.content.latex_style_dict import clean_for_write
from app.core.ingest.render import regions

MT = "MUFUVC+MT-Extra"
KS = "GUJVGC+KingsoftExtra"
HEAD = "\uf072"
SHAFT = "\uf075"


def ch(char, left, bottom, right, top, font=""):
    return (char, (left, bottom, right, top), font)


def zwsp(x, y):
    return ch(" ", x, y, x, y)


class SingleLetterTest(unittest.TestCase):
    def test_accent_after_newline_binds(self):
        items = [
            ch("a", 100.0, 226.5, 104.8, 231.5),
            ch("\r", 0, 0, 0, 0), ch("\n", 0, 0, 0, 0),
            ch(HEAD, 100.3, 235.4, 104.7, 236.9, MT),
            zwsp(120.0, 236.2),
        ]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual(set(starts), {0})
        self.assertEqual(starts[0].text, "$\\vec{a}$")
        self.assertEqual(starts[0].box, (100.0, 226.5, 104.8, 231.5))
        self.assertEqual(skip, {3, 4})

    def test_duplicate_accents_one_emit(self):
        items = [
            ch("a", 100.0, 226.5, 104.8, 231.5),
            ch(HEAD, 100.3, 235.4, 104.7, 236.9, MT),
            zwsp(120.0, 236.2),
            ch(HEAD, 100.3, 235.4, 104.7, 236.9, MT),
        ]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual(set(starts), {0})
        self.assertEqual(skip, {1, 2, 3})


class TwoLetterShaftTest(unittest.TestCase):
    def kingsoft_items(self):
        # A2 p3 实测坐标：三段箭杆＋箭头，最右段压在箭头底下。
        return [
            ch("A", 452.8, 385.0, 459.2, 392.4),
            ch("C", 460.6, 384.9, 467.4, 392.4),
            ch("\r", 0, 0, 0, 0), ch("\n", 0, 0, 0, 0),
            ch(SHAFT, 452.6, 394.3, 457.0, 394.6, KS),
            ch(SHAFT, 456.5, 394.3, 460.9, 394.6, KS),
            ch(SHAFT, 460.5, 394.3, 464.9, 394.6, KS),
            ch(HEAD, 462.9, 393.7, 467.3, 395.2, KS),
            zwsp(500.0, 394.5),
        ]

    def test_kingsoft_shafts_absorbed(self):
        starts, skip = pua_symbols.bind_vector_arrows(self.kingsoft_items())
        self.assertEqual(set(starts), {0})
        self.assertEqual(starts[0].text, "$\\overrightarrow{AC}$")
        self.assertEqual(starts[0].box, (452.8, 384.9, 467.4, 392.4))
        self.assertEqual(skip, {1, 4, 5, 6, 7, 8})

    def test_mt_extra_shafts_absorbed(self):
        items = [(c, b, MT if f == KS else f) for c, b, f in self.kingsoft_items()]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual(starts[0].text, "$\\overrightarrow{AC}$")
        self.assertEqual(skip, {1, 4, 5, 6, 7, 8})

    def test_shaft_of_neighbor_arrow_not_absorbed(self):
        items = self.kingsoft_items() + [
            ch(SHAFT, 473.1, 394.3, 477.5, 394.6, KS),
            ch(HEAD, 483.5, 393.7, 487.9, 395.2, KS),
        ]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        # 第二支箭头下方没有基字符：它和它的箭杆都原样保留。
        self.assertEqual(set(starts), {0})
        self.assertNotIn(9, skip)
        self.assertNotIn(10, skip)

    def test_digit_outside_span_not_in_run(self):
        # I1 p1 选项 C 实测：2CO 的 2 在箭头跨度左缘之外。
        items = [
            ch("2", 84.0, 200.2, 88.6, 207.7),
            ch("C", 89.7, 200.1, 96.9, 207.7),
            ch("O", 96.9, 200.0, 104.2, 207.7),
            ch("\r", 0, 0, 0, 0), ch("\n", 0, 0, 0, 0),
            ch(SHAFT, 89.5, 210.0, 94.0, 210.3, MT),
            ch(SHAFT, 93.8, 210.0, 98.3, 210.3, MT),
            ch(SHAFT, 98.1, 210.0, 102.6, 210.3, MT),
            ch(HEAD, 99.4, 209.4, 103.9, 210.9, MT),
        ]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual(set(starts), {1})
        self.assertEqual(starts[1].text, "$\\overrightarrow{CO}$")
        self.assertNotIn(0, skip)


class KeepOriginalTest(unittest.TestCase):
    def test_no_base_keeps_arrow(self):
        items = [ch(HEAD, 100.0, 235.4, 104.4, 236.9, MT)]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual((starts, skip), ({}, set()))

    def test_unmapped_base_glyph_not_bound(self):
        items = [
            ch("", 100.0, 226.5, 104.8, 231.5),
            ch(HEAD, 100.3, 235.4, 104.7, 236.9, MT),
        ]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual((starts, skip), ({}, set()))

    def test_run_never_crosses_newline(self):
        items = [
            ch("A", 100.0, 226.5, 104.8, 231.5),
            ch("\r", 0, 0, 0, 0), ch("\n", 0, 0, 0, 0),
            ch("B", 105.2, 226.5, 110.0, 231.5),
            ch(HEAD, 100.0, 235.4, 110.0, 236.9, MT),
        ]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual((starts, skip), ({}, set()))

    def test_partial_run_rejected(self):
        # 双字母跨度只找到后一个字母：并集偏右偏窄，宁可不绑。
        items = [
            ch("D", 106.0, 226.5, 113.9, 233.0),
            ch(HEAD, 100.0, 235.4, 114.0, 236.9, KS),
        ]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual((starts, skip), ({}, set()))

    def test_base_too_far_below_not_bound(self):
        items = [
            ch("a", 100.0, 210.0, 104.8, 215.0),
            ch(HEAD, 100.3, 235.4, 104.7, 236.9, MT),
        ]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual((starts, skip), ({}, set()))

    def test_other_families_untouched(self):
        for font in ("ABCDEF+PMExtra", "HAGENF+KingsoftSign", "ABCDEF+Unknown", "", None):
            with self.subTest(font=font):
                items = [
                    ch("a", 100.0, 226.5, 104.8, 231.5),
                    ch(HEAD, 100.3, 235.4, 104.7, 236.9, font or ""),
                ]
                starts, skip = pua_symbols.bind_vector_arrows(items)
                self.assertEqual((starts, skip), ({}, set()))

    def test_wide_space_next_to_arrow_kept(self):
        items = [
            ch("a", 100.0, 226.5, 104.8, 231.5),
            ch(HEAD, 100.3, 235.4, 104.7, 236.9, MT),
            ch(" ", 120.0, 236.2, 123.0, 236.2),
        ]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual(set(starts), {0})
        self.assertEqual(skip, {1})


class TextLineIntegrationTest(unittest.TestCase):
    class FakeTextPage:
        def __init__(self, items):
            self.items = items
            self.raw = object()

        def count_chars(self):
            return len(self.items)

        def get_text_range(self, index, count=1):
            return "".join(item[0] for item in self.items[index:index + count])

        def get_charbox(self, index):
            box = self.items[index][1]
            if box is None:
                raise ValueError("no box")
            return box

        def close(self):
            pass

    class FakePage:
        def __init__(self, textpage):
            self.textpage = textpage

        def get_textpage(self):
            return self.textpage

    def test_lines_carry_wrapped_vector(self):
        items = [
            ch("a", 100.0, 226.5, 104.8, 231.5),
            ch("\r", 0, 0, 0, 0), ch("\n", 0, 0, 0, 0),
            ch(HEAD, 100.3, 235.4, 104.7, 236.9, MT),
            zwsp(120.0, 236.2),
            ch("b", 110.0, 226.5, 114.8, 231.5),
            ch(HEAD, 110.3, 235.4, 114.7, 236.9, MT),
        ]
        fonts = {3: MT, 6: MT}
        page = self.FakePage(self.FakeTextPage(items))
        with mock.patch.object(pua_symbols, "_font_name",
                               side_effect=lambda _tp, index: fonts.get(index, "")):
            lines = regions._pdf_text_lines(page)
        self.assertEqual([line["text"] for line in lines],
                         ["$\\vec{a}$", "$\\vec{b}$"])


class CleanerSurvivalTest(unittest.TestCase):
    def test_wrapped_text_survives_clean_for_write(self):
        for text in ("且$\\vec{a}$ ⊥ $\\vec{b}$，则",
                     "$\\overrightarrow{AC}$ ⋅ $\\overrightarrow{AD}$ = 1"):
            with self.subTest(text=text):
                once = clean_for_write(text)
                self.assertEqual(once["text"], text)
                self.assertEqual(clean_for_write(once["text"])["text"], text)


if __name__ == "__main__":
    unittest.main()