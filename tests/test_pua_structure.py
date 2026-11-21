# -*- coding: utf-8 -*-
"""#PUA-STRUCT 结构层合成单测：镜像判定、帽子/上划线绑定、箭头扩族、开关回退。"""

from __future__ import annotations

import unittest
from unittest import mock

from app.core.content import pua_structure, pua_symbols

MT = "ABCDEF+SymbolMT"
MT_EXTRA = "ABCDEF+MT-Extra"
PM = "EUXJEI+PMExtra"
KS = "HAGENF+KingsoftSign"


def ch(char: str, left: float, bottom: float, right: float, top: float,
       font: str = "") -> tuple:
    return (char, (left, bottom, right, top), font)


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


class MirrorTest(unittest.TestCase):
    def test_full_delimiters_both_orientations(self):
        cases = {
            0xF0CB: ("(", ")"),
            0xF0EE: ("(", ")"),
            0xF0E4: ("{", "}"),
        }
        for code, (normal, mirrored) in cases.items():
            with self.subTest(code=hex(code)):
                self.assertEqual(
                    pua_structure.mirror_target("PMExtra", code, 0.007), normal)
                self.assertEqual(
                    pua_structure.mirror_target("PMExtra", code, -0.007), mirrored)

    def test_unknown_matrix_or_family_kept(self):
        self.assertIsNone(pua_structure.mirror_target("PMExtra", 0xF0CB, None))
        self.assertIsNone(pua_structure.mirror_target("PMExtra", 0xF0CB, 0.0))
        self.assertIsNone(pua_structure.mirror_target("KingsoftSign", 0xF0CB, -1.0))
        self.assertIsNone(pua_structure.mirror_target("PMExtra", 0xF0FF, -1.0))

    def test_bracket_pieces_never_mapped_to_single_char(self):
        # F0E8/E9/EA 是大方括号拆件（上/下钩、延长杆），不是完整括号。
        for code in (0xF0E8, 0xF0E9, 0xF0EA):
            for matrix_a in (0.007, -0.007):
                with self.subTest(code=hex(code), a=matrix_a):
                    self.assertIsNone(
                        pua_structure.mirror_target("PMExtra", code, matrix_a))

    def test_decode_mirrors_rewrites_by_matrix_and_keeps_box_font(self):
        items = [ch("\uf0cb", 1, 2, 3, 4, PM),
                 ch("\uf0e4", 5, 6, 7, 8, PM),
                 ch("\uf0e8", 9, 10, 11, 12, PM)]
        with mock.patch.object(pua_structure, "_matrix_a",
                               side_effect=[0.007, -0.007, -0.007]):
            out = pua_structure.decode_mirrors(FakeTextPage(items), items)
        self.assertEqual(out[0][0], "(")
        self.assertEqual(out[1][0], "}")
        self.assertEqual(out[2][0], "\uf0e8")
        self.assertEqual(out[0][1:], items[0][1:])

    def test_page_chars_wiring_uses_mirror_decode(self):
        items = [ch("\uf0ee", 1, 2, 3, 4, PM)]
        page = FakeTextPage(items)
        with mock.patch.object(pua_symbols, "_font_name", return_value=PM), \
                mock.patch.object(pua_structure, "_matrix_a", return_value=-0.007):
            out = pua_symbols.page_chars(page, 1)
        self.assertEqual(out[0][0], ")")
        self.assertEqual(out[0][2], PM)


class AccentTest(unittest.TestCase):
    def test_hat_binds_base_letter(self):
        items = [ch("b", 10, 10, 15, 20), ch("\uf0d9", 11, 21, 14, 22.5, MT)]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual(starts[0].text, "$\\hat{b}$")
        self.assertEqual(skip, {1})

    def test_hat_pm_family_and_overline(self):
        items = [ch("y", 10, 10, 15, 18), ch("\uf027", 11, 19, 14, 20.5, PM)]
        starts, _skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual(starts[0].text, "$\\hat{y}$")

        items = [ch("z", 10, 10, 16, 15), ch("\uf026", 10, 16.5, 16, 17, PM)]
        starts, _skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual(starts[0].text, "$\\overline{z}$")

    def test_hat_anchor_before_base_binds(self):
        # I1 实测：帽子下标先于基字符入流，且中间夹着换行。
        items = [ch("\uf0d9", 11, 21, 14, 22.5, MT),
                 ch("\r", 0, 0, 0, 0), ch("\n", 0, 0, 0, 0),
                 ch("b", 10, 10, 15, 20)]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual(starts[3].text, "$\\hat{b}$")
        self.assertEqual(skip, {0})

    def test_overline_ignores_far_text_above(self):
        # 上一行正文也在同 x 列上方，不能把它当分子。
        items = [ch("z", 10, 10, 16, 15), ch("\uf026", 10, 16.5, 16, 17, PM),
                 ch("页", 10, 40, 20, 50)]
        starts, _skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual(starts[0].text, "$\\overline{z}$")

    def test_hat_without_base_is_kept(self):
        items = [ch("\uf0d9", 100, 200, 103, 201, MT)]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual((starts, skip), ({}, set()))

    def test_overline_with_operand_above_is_kept(self):
        # 横杆上下都有文字 = 分数线，不许误绑成上划线。
        items = [ch("d", 10, 10, 16, 15), ch("n", 10, 18, 16, 20),
                 ch("\uf026", 10, 16.5, 16, 17, PM)]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual((starts, skip), ({}, set()))

    def test_multi_letter_overline_wraps_whole_run(self):
        items = [ch("t", 10, 10, 13, 15), ch("2", 13, 10, 16, 15),
                 ch("\uf0dc", 10, 16.5, 16, 17, PM)]
        starts, _skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual(starts[0].text, "$\\overline{t2}$")

    def test_unknown_hat_code_kept(self):
        items = [ch("b", 10, 10, 15, 20), ch("\uf0ff", 11, 21, 14, 22.5, PM)]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual((starts, skip), ({}, set()))


class ArrowFamilyTest(unittest.TestCase):
    def test_pm_single_letter_arrow(self):
        items = [ch("a", 10, 10, 16, 16), ch("\uf029", 11, 18, 17, 21, PM)]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual(starts[0].text, "$\\vec{a}$")
        self.assertEqual(skip, {1})

    def test_pm_two_letter_arrow_with_shaft(self):
        items = [ch("A", 10, 10, 20, 20), ch("D", 20, 10, 30, 20),
                 ch("\uf097", 25, 24, 31, 27, PM),
                 ch("\uf099", 10, 24.8, 26, 25.2, PM)]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual(starts[0].text, "$\\overrightarrow{AD}$")
        self.assertEqual(skip, {1, 2, 3})

    def test_kingsoft_arrow_still_bound(self):
        items = [ch("x", 10, 10, 15, 20), ch("\uf072", 10, 22, 15, 23, "GUJVGC+KingsoftExtra")]
        starts, _skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual(starts[0].text, "$\\vec{x}$")

    def test_pm_head_without_base_kept(self):
        items = [ch("\uf097", 25, 24, 31, 27, PM),
                 ch("\uf099", 10, 24.8, 26, 25.2, PM)]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual((starts, skip), ({}, set()))


class SwitchAndDeferTest(unittest.TestCase):
    def test_switch_off_restores_old_behavior(self):
        items = [ch("a", 10, 10, 16, 16), ch("\uf029", 11, 18, 17, 21, PM),
                 ch("b", 30, 10, 35, 20), ch("\uf0d9", 31, 21, 34, 22.5, MT)]
        with mock.patch.object(pua_structure, "ENABLE_PUA_STRUCTURE", False):
            starts, skip = pua_symbols.bind_vector_arrows(items)
            self.assertEqual((starts, skip), ({}, set()))
            kept = pua_structure.decode_mirrors(
                FakeTextPage([ch("\uf0cb", 1, 2, 3, 4, PM)]),
                [ch("\uf0cb", 1, 2, 3, 4, PM)])
        self.assertEqual(kept[0][0], "\uf0cb")

    def test_deferred_bracket_pieces_kept(self):
        items = [ch("\uf0ec", 10, 10, 13, 20, KS),
                 ch("\uf0ef", 10, 20, 13, 30, KS)]
        starts, skip = pua_symbols.bind_vector_arrows(items)
        self.assertEqual((starts, skip), ({}, set()))
        for family, codes in pua_structure.DEFERRED_CODES.items():
            for code in codes:
                with self.subTest(family=family, code=hex(code)):
                    self.assertIsNone(
                        pua_structure.mirror_target(family, code, -0.007))


if __name__ == "__main__":
    unittest.main()
