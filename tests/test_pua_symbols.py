# -*- coding: utf-8 -*-
"""MathType 私有区符号映射清理层（#PUA-MAP-01 / #PUA-I1-23）契约。

钉住五件事：
1. 42 条码位逐条对上 600dpi 目检结论（I3 报告 25 条＋I1 报告新增 17 条；
   含 F024=∃、F028=(、F02D=−、F0B3=≥、F044=Δ、F0D7=⋅、F051=∵、F05C=∴、
   F0B4=×、F0E5=∑），F072 明示保留；F0D9 帽子重音与 F0EC–F0EF 括号拆件
   已识别但故意不进表，必须原样保留；
2. 族门控：Kingsoft/PMExtra/未知字体即便码位相同也一个字不许换；
3. F072 的两种字符顺序都保持原字符（重音在文本流里整行之后才出现）；
4. 非私有区文本逐字不变，重复映射幂等；
5. 假「字符+字体名」序列以及 ``read_char`` 入口的集成行为。

运行：``.venv/Scripts/python.exe -m unittest tests.test_pua_symbols``
"""

from __future__ import annotations

import unittest
from unittest import mock

from app.core.content import pua_symbols

# 报告 candidate_unicode 的逐条复写（不引用生产表，防它被改坏还一起绿）。
EXPECTED = {
    ("SymbolMT", 0xF024): "\u2203",  # ∃
    ("SymbolMT", 0xF028): "\u0028",  # (
    ("SymbolMT", 0xF029): "\u0029",  # )
    ("SymbolMT", 0xF02B): "\u002B",  # +
    ("SymbolMT", 0xF02D): "\u2212",  # −
    ("SymbolMT", 0xF03C): "\u003C",  # <
    ("SymbolMT", 0xF03D): "\u003D",  # =
    ("SymbolMT", 0xF03E): "\u003E",  # >
    ("SymbolMT", 0xF044): "\u0394",  # Δ
    ("SymbolMT", 0xF05E): "\u22A5",  # ⊥
    ("SymbolMT", 0xF061): "\u03B1",  # α
    ("SymbolMT", 0xF062): "\u03B2",  # β
    ("SymbolMT", 0xF070): "\u03C0",  # π
    ("SymbolMT", 0xF07B): "\u007B",  # {
    ("SymbolMT", 0xF07D): "\u007D",  # }
    ("SymbolMT", 0xF0A2): "\u2032",  # ′
    ("SymbolMT", 0xF0A3): "\u2264",  # ≤
    ("SymbolMT", 0xF0A5): "\u221E",  # ∞
    ("SymbolMT", 0xF0B0): "\u00B0",  # °
    ("SymbolMT", 0xF0B3): "\u2265",  # ≥
    ("SymbolMT", 0xF0CE): "\u2208",  # ∈
    ("SymbolMT", 0xF0D0): "\u2220",  # ∠
    ("SymbolMT", 0xF0D7): "\u22C5",  # ⋅
    ("MT-Extra", 0xF04C): "\u22EF",  # ⋯
    ("MT-Extra", 0xF072): None,      # 向量箭头重音：保留原字符
}

# I1 报告（pua-i1-recon/report.toml）新增 17 条的逐条复写。
EXPECTED_I1 = {
    ("SymbolMT", 0xF022): "\u2200",  # ∀
    ("SymbolMT", 0xF02A): "\u2217",  # ∗
    ("SymbolMT", 0xF05C): "\u2234",  # ∴
    ("SymbolMT", 0xF063): "\u03C7",  # χ
    ("SymbolMT", 0xF071): "\u03B8",  # θ
    ("SymbolMT", 0xF077): "\u03C9",  # ω
    ("SymbolMT", 0xF0B4): "\u00D7",  # ×
    ("SymbolMT", 0xF0B9): "\u2260",  # ≠
    ("SymbolMT", 0xF0BB): "\u2248",  # ≈
    ("SymbolMT", 0xF0CC): "\u2282",  # ⊂
    ("SymbolMT", 0xF0CD): "\u2286",  # ⊆
    ("SymbolMT", 0xF0CF): "\u2209",  # ∉
    ("SymbolMT", 0xF0D8): "\u00AC",  # ¬
    ("SymbolMT", 0xF0E5): "\u2211",  # ∑
    ("MT-Extra", 0xF049): "\u2229",  # ∩
    ("MT-Extra", 0xF051): "\u2235",  # ∵
    ("MT-Extra", 0xF055): "\u222A",  # ∪
}

# 已识别但故意不进表：帽子重音交几何层、大括号拆件交结构合成层。
I1_HOLD_CODES = (0xF0D9, 0xF0EC, 0xF0ED, 0xF0EE, 0xF0EF)

# 实际素材里的子集化前缀；族门控只认字体基名里的关键字。
FONT_PREFIX = "TZCMBP+"
MT_EXTRA_PREFIX = "MUFUVC+"


def font_name(family: str) -> str:
    return (FONT_PREFIX if family == "SymbolMT" else MT_EXTRA_PREFIX) + family


class MathTypeTableTest(unittest.TestCase):
    def test_table_is_exactly_recon_reports(self):
        # 旧 25 条判据原样保留，再钉 I1 新增 17 条；表不许长出报告外的条目。
        for key, want in EXPECTED.items():
            self.assertEqual(pua_symbols.MATH_TYPE_SYMBOLS[key], want)
        self.assertEqual(pua_symbols.MATH_TYPE_SYMBOLS,
                         {**EXPECTED, **EXPECTED_I1})
        self.assertEqual(len(pua_symbols.MATH_TYPE_SYMBOLS), 42)
        self.assertEqual(
            sum(1 for value in EXPECTED.values() if value is not None), 24)
        self.assertEqual(
            sum(1 for value in EXPECTED_I1.values() if value is not None), 17)

    def test_each_code_maps_per_family(self):
        for (family, code), want in EXPECTED.items():
            with self.subTest(family=family, code=hex(code)):
                got = pua_symbols.map_char(chr(code), font_name(family))
                if want is None:
                    self.assertEqual(got, chr(code))
                else:
                    self.assertEqual(got, want)

    def test_named_codes(self):
        cases = {
            0xF024: ("∃", 0x2203),
            0xF028: ("(", 0x0028),
            0xF02D: ("−", 0x2212),
            0xF0B3: ("≥", 0x2265),
            0xF044: ("Δ", 0x0394),
            0xF0D7: ("⋅", 0x22C5),
        }
        for code, (char, point) in cases.items():
            with self.subTest(code=hex(code)):
                mapped = pua_symbols.map_char(chr(code), "TZCMBP+SymbolMT")
                self.assertEqual(mapped, char)
                self.assertEqual(ord(mapped), point)

    def test_font_family_gate(self):
        self.assertEqual(pua_symbols.font_family("TZCMBP+SymbolMT"), "SymbolMT")
        self.assertEqual(pua_symbols.font_family("MUFUVC+MT-Extra"), "MT-Extra")
        self.assertEqual(pua_symbols.font_family("tzcmbp+symbolmt"), "SymbolMT")
        self.assertEqual(pua_symbols.font_family("mufuvc+mt-extra"), "MT-Extra")
        for name in ("LNUHNF+SimSun", "ABCDEF+KingsoftExtra", "ABCDEF+PMExtra",
                     "ABCDEF+MT", None, ""):
            with self.subTest(font=name):
                self.assertEqual(pua_symbols.font_family(name), "")

    def test_other_families_keep_pua(self):
        for name in ("ABCDEF+KingsoftExtra", "ABCDEF+PMExtra",
                     "ABCDEF+KingsoftSign", "ABCDEF+Unknown", None, ""):
            for code in (0xF024, 0xF044, 0xF072, 0xF04C):
                with self.subTest(font=name, code=hex(code)):
                    self.assertEqual(pua_symbols.map_char(chr(code), name), chr(code))

    def test_non_pua_untouched_even_in_mathtype(self):
        for char in "x=1，中文α∞":
            with self.subTest(char=char):
                self.assertEqual(
                    pua_symbols.map_char(char, "TZCMBP+SymbolMT"), char)

    def test_f072_both_orders_hold(self):
        # 基字符在前、重音在后：I3 实测本就是这个形态，但两者常隔换行。
        base_then_accent = "a\uf072"
        accent_then_base = "\uf072a"
        for text in (base_then_accent, accent_then_base):
            with self.subTest(text=text):
                self.assertEqual(
                    pua_symbols.map_text(
                        text, lambda _index: "MUFUVC+MT-Extra"),
                    (text, 0))


class MapTextTest(unittest.TestCase):
    def test_non_pua_text_unchanged(self):
        text = "在 △ABC 中，角 A,B,C 所对的边分别为 a,b,c。"
        self.assertEqual(
            pua_symbols.map_text(text, lambda _index: "TZCMBP+SymbolMT"),
            (text, 0))

    def test_empty_text(self):
        self.assertEqual(pua_symbols.map_text("", lambda _i: "x"), ("", 0))

    def test_idempotent(self):
        text = "x\uf0ce(0,+\uf0a5)"
        font = lambda _index: "TZCMBP+SymbolMT"
        once, first = pua_symbols.map_text(text, font)
        twice, second = pua_symbols.map_text(once, font)
        self.assertEqual(once, "x\u2208(0,+\u221E)")
        self.assertEqual(first, 2)
        self.assertEqual((twice, second), (once, 0))

    def test_fake_char_font_sequence(self):
        # 下标 → 字体名：两个家族混排，未知族的码位必须原样留下。
        text = "a\uf024b\uf04c\uf072c\uf024"
        fonts = {
            1: "TZCMBP+SymbolMT",
            3: "MUFUVC+MT-Extra",
            4: "MUFUVC+MT-Extra",
            6: "ABCDEF+PMExtra",
        }
        mapped, count = pua_symbols.map_text(text, lambda i: fonts.get(i))
        self.assertEqual(mapped, "a∃b⋯\uf072c\uf024")
        self.assertEqual(count, 2)


class ReadCharTest(unittest.TestCase):
    class FakeTextPage:
        raw = object()

        def __init__(self, text: str) -> None:
            self.text = text

        def get_text_range(self, index: int, count: int = 1) -> str:
            return self.text[index:index + count]

    def test_read_char_maps_with_font(self):
        page = self.FakeTextPage("\uf024")
        with mock.patch.object(pua_symbols, "_font_name",
                               return_value="TZCMBP+SymbolMT"):
            self.assertEqual(pua_symbols.read_char(page, 0), "∃")

    def test_read_char_keeps_when_font_unknown(self):
        page = self.FakeTextPage("\uf024")
        with mock.patch.object(pua_symbols, "_font_name", return_value=""):
            self.assertEqual(pua_symbols.read_char(page, 0), "\uf024")

    def test_read_char_skips_font_lookup_for_plain_text(self):
        page = self.FakeTextPage("a")
        with mock.patch.object(pua_symbols, "_font_name") as lookup:
            self.assertEqual(pua_symbols.read_char(page, 0), "a")
            lookup.assert_not_called()


class I1SymbolsTest(unittest.TestCase):
    """#PUA-I1-23 新增 17 条的正反例；判据独立于旧 25 条。"""

    def test_i1_each_code_maps_per_family(self):
        for (family, code), want in EXPECTED_I1.items():
            with self.subTest(family=family, code=hex(code)):
                self.assertEqual(
                    pua_symbols.map_char(chr(code), font_name(family)), want)

    def test_i1_other_families_keep_pua(self):
        for name in ("ABCDEF+KingsoftExtra", "ABCDEF+PMExtra",
                     "ABCDEF+KingsoftSign", "ABCDEF+Unknown", None, ""):
            for (_family, code) in EXPECTED_I1:
                with self.subTest(font=name, code=hex(code)):
                    self.assertEqual(pua_symbols.map_char(chr(code), name),
                                     chr(code))

    def test_i1_hold_codes_stay_raw(self):
        # 帽子重音与括号拆件：即便族门控命中也不许换字。
        for code in I1_HOLD_CODES:
            with self.subTest(code=hex(code)):
                self.assertEqual(
                    pua_symbols.map_char(chr(code), "TZCMBP+SymbolMT"),
                    chr(code))
        text = "".join(chr(code) for code in I1_HOLD_CODES)
        self.assertEqual(
            pua_symbols.map_text(text, lambda _i: "TZCMBP+SymbolMT"),
            (text, 0))

    def test_i1_unknown_code_stays_raw(self):
        for code in (0xF000, 0xF0FF, 0xF099):
            with self.subTest(code=hex(code)):
                self.assertEqual(
                    pua_symbols.map_char(chr(code), "TZCMBP+SymbolMT"),
                    chr(code))

    def test_i1_map_text_mixed_families(self):
        text = "\uf051x\uf0b4y\uf0d9\uf0ec"
        fonts = {0: "MUFUVC+MT-Extra", 2: "TZCMBP+SymbolMT",
                 4: "TZCMBP+SymbolMT", 5: "TZCMBP+SymbolMT"}
        mapped, count = pua_symbols.map_text(text, lambda i: fonts.get(i))
        self.assertEqual(mapped, "\u2235x\u00D7y\uf0d9\uf0ec")
        self.assertEqual(count, 2)

    def test_i1_idempotent(self):
        text = "\uf051\uf0e5\uf0b9\uf055"
        fonts = {0: "MUFUVC+MT-Extra", 1: "TZCMBP+SymbolMT",
                 2: "TZCMBP+SymbolMT", 3: "MUFUVC+MT-Extra"}
        once, first = pua_symbols.map_text(text, lambda i: fonts.get(i))
        twice, second = pua_symbols.map_text(once, lambda i: fonts.get(i))
        self.assertEqual(once, "\u2235\u2211\u2260\u222A")
        self.assertEqual(first, 4)
        self.assertEqual((twice, second), (once, 0))


if __name__ == "__main__":
    unittest.main()
