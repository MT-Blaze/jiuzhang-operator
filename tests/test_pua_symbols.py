# -*- coding: utf-8 -*-
"""数学符号私有区映射清理层（#PUA-MAP-01 / #PUA-I1-23 / #PUA-KINGSOFT）契约。

钉住五件事：
1. 80 条码位逐条对上 600dpi 目检结论（I3 报告 25 条＋I1 报告 17 条＋
   Kingsoft/PMExtra 报告 38 条），F072 明示保留；F0D9 帽子重音、
   F0EC–F0EF 括号拆件、PMExtra 镜像括号六码已识别但故意不进表，原样保留；
2. 族门控：五个已解码族认各自关键字，未知字体即便码位相同也一个字不许换；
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

# Kingsoft/PMExtra 报告（pua-kingsoft-recon/report.toml）38 条的逐条复写。
EXPECTED_KINGSOFT = {
    ("KingsoftExtra", 0xF04C): "\u22EF",  # ⋯
    ("KingsoftExtra", 0xF056): "\u25B3",  # △
    ("KingsoftSign", 0xF024): "\u2203",  # ∃
    ("KingsoftSign", 0xF028): "\u0028",  # (
    ("KingsoftSign", 0xF029): "\u0029",  # )
    ("KingsoftSign", 0xF02B): "\u002B",  # +
    ("KingsoftSign", 0xF02D): "\u2212",  # −
    ("KingsoftSign", 0xF03C): "\u003C",  # <
    ("KingsoftSign", 0xF03D): "\u003D",  # =
    ("KingsoftSign", 0xF03E): "\u003E",  # >
    ("KingsoftSign", 0xF05B): "\u005B",  # [
    ("KingsoftSign", 0xF05C): "\u2234",  # ∴
    ("KingsoftSign", 0xF05D): "\u005D",  # ]
    ("KingsoftSign", 0xF05E): "\u22A5",  # ⊥
    ("KingsoftSign", 0xF061): "\u03B1",  # α
    ("KingsoftSign", 0xF062): "\u03B2",  # β
    ("KingsoftSign", 0xF06C): "\u03BB",  # λ
    ("KingsoftSign", 0xF071): "\u03B8",  # θ
    ("KingsoftSign", 0xF07B): "\u007B",  # {
    ("KingsoftSign", 0xF07D): "\u007D",  # }
    ("KingsoftSign", 0xF07E): "\u223C",  # ∼
    ("KingsoftSign", 0xF0A2): "\u2032",  # ′
    ("KingsoftSign", 0xF0A3): "\u2264",  # ≤
    ("KingsoftSign", 0xF0A5): "\u221E",  # ∞
    ("KingsoftSign", 0xF0AD): "\u2191",  # ↑
    ("KingsoftSign", 0xF0AF): "\u2193",  # ↓
    ("KingsoftSign", 0xF0B0): "\u00B0",  # °
    ("KingsoftSign", 0xF0B3): "\u2265",  # ≥
    ("KingsoftSign", 0xF0B4): "\u00D7",  # ×
    ("KingsoftSign", 0xF0B9): "\u2260",  # ≠
    ("KingsoftSign", 0xF0C7): "\u2229",  # ∩
    ("KingsoftSign", 0xF0CC): "\u2282",  # ⊂
    ("KingsoftSign", 0xF0CE): "\u2208",  # ∈
    ("KingsoftSign", 0xF0D0): "\u2220",  # ∠
    ("KingsoftSign", 0xF0D7): "\u22C5",  # ⋅
    ("KingsoftSign", 0xF0DE): "\u21D2",  # ⇒
    ("PMExtra", 0xF0B1): "\u2211",       # ∑
    ("PMExtra", 0xF0F4): "\u007C",       # |
}

# PMExtra 同码左右互镜（矩阵 a<0）与结构件：族门控命中也不许换字。
PM_HOLD_CODES = (0xF0CB, 0xF0E0, 0xF0E1, 0xF0E2, 0xF0E4,
                 0xF0E8, 0xF0E9, 0xF0EA, 0xF0EE, 0xF026, 0xF0DC,
                 0xF027, 0xF029, 0xF097, 0xF099)
KINGSOFT_HOLD_CODES = (0xF0E6, 0xF0E7, 0xF0E8, 0xF0E9, 0xF0EA, 0xF0EB,
                       0xF0EC, 0xF0ED, 0xF0EE, 0xF0EF,
                       0xF0F6, 0xF0F7, 0xF0F8, 0xF0F9, 0xF0FA, 0xF0FB)

# 实际素材里的子集化前缀；族门控只认字体基名里的关键字。
FONT_PREFIX = "TZCMBP+"
MT_EXTRA_PREFIX = "MUFUVC+"
_FAMILY_PREFIX = {
    "SymbolMT": FONT_PREFIX,
    "MT-Extra": MT_EXTRA_PREFIX,
    "KingsoftExtra": "GUJVGC+",
    "KingsoftSign": "HAGENF+",
    "PMExtra": "EUXJEI+",
}
# 真未知族：含 Kingsoft 但不含 Extra/Sign 关键字，照样不认。
UNKNOWN_FONTS = ("LNUHNF+SimSun", "ABCDEF+Kingsoft", "ABCDEF+MT",
                 "ABCDEF+Unknown", None, "")


def font_name(family: str) -> str:
    return _FAMILY_PREFIX[family] + family


class MathTypeTableTest(unittest.TestCase):
    def test_table_is_exactly_recon_reports(self):
        # 旧 25＋I1 17 条判据原样保留，再钉 Kingsoft/PMExtra 38 条；
        # 表不许长出报告外的条目。
        for key, want in EXPECTED.items():
            self.assertEqual(pua_symbols.MATH_TYPE_SYMBOLS[key], want)
        self.assertEqual(pua_symbols.MATH_TYPE_SYMBOLS,
                         {**EXPECTED, **EXPECTED_I1, **EXPECTED_KINGSOFT})
        self.assertEqual(len(pua_symbols.MATH_TYPE_SYMBOLS), 80)
        self.assertEqual(
            sum(1 for value in EXPECTED.values() if value is not None), 24)
        self.assertEqual(
            sum(1 for value in EXPECTED_I1.values() if value is not None), 17)
        self.assertEqual(
            sum(1 for value in EXPECTED_KINGSOFT.values() if value is not None),
            38)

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
        self.assertEqual(pua_symbols.font_family("GUJVGC+KingsoftExtra"),
                         "KingsoftExtra")
        self.assertEqual(pua_symbols.font_family("HAGENF+KingsoftSign"),
                         "KingsoftSign")
        self.assertEqual(pua_symbols.font_family("EUXJEI+PMExtra"), "PMExtra")
        self.assertEqual(pua_symbols.font_family("gujvgc+kingsoftextra"),
                         "KingsoftExtra")
        self.assertEqual(pua_symbols.font_family("hagenf+kingsoftsign"),
                         "KingsoftSign")
        self.assertEqual(pua_symbols.font_family("weokiz+pmextra"), "PMExtra")
        for name in UNKNOWN_FONTS:
            with self.subTest(font=name):
                self.assertEqual(pua_symbols.font_family(name), "")

    def test_other_families_keep_pua(self):
        for name in UNKNOWN_FONTS:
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
        for name in UNKNOWN_FONTS:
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


class KingsoftPmTest(unittest.TestCase):
    """#PUA-KINGSOFT 新增 38 条的正反例；判据独立于旧 42 条。"""

    def test_each_code_maps_per_family(self):
        for (family, code), want in EXPECTED_KINGSOFT.items():
            with self.subTest(family=family, code=hex(code)):
                self.assertEqual(
                    pua_symbols.map_char(chr(code), font_name(family)), want)

    def test_unknown_families_keep_pua(self):
        for name in UNKNOWN_FONTS:
            for (_family, code) in EXPECTED_KINGSOFT:
                with self.subTest(font=name, code=hex(code)):
                    self.assertEqual(pua_symbols.map_char(chr(code), name),
                                     chr(code))

    def test_cross_family_isolation(self):
        # 各族只认自己的码位：KingsoftSign 不认 SymbolMT 的 Δ，
        # SymbolMT 不认 KingsoftSign 的 ∩，PMExtra 不认 KingsoftExtra 的 △。
        cases = (
            (0xF044, "HAGENF+KingsoftSign"),
            (0xF0C7, "TZCMBP+SymbolMT"),
            (0xF056, "EUXJEI+PMExtra"),
            (0xF0B1, "HAGENF+KingsoftSign"),
            (0xF05C, "MUFUVC+MT-Extra"),
        )
        for code, name in cases:
            with self.subTest(code=hex(code), font=name):
                self.assertEqual(pua_symbols.map_char(chr(code), name), chr(code))

    def test_hold_codes_stay_raw(self):
        # 镜像括号、括号拆件、分数线、帽子与向量箭头：族命中也不许换字。
        for code in PM_HOLD_CODES:
            with self.subTest(code=hex(code)):
                self.assertEqual(
                    pua_symbols.map_char(chr(code), "EUXJEI+PMExtra"), chr(code))
        for code in KINGSOFT_HOLD_CODES:
            with self.subTest(code=hex(code)):
                self.assertEqual(
                    pua_symbols.map_char(chr(code), "HAGENF+KingsoftSign"),
                    chr(code))
        # KingsoftExtra 的箭头仍交几何层，查表层不消费。
        for code in (0xF072, 0xF075):
            with self.subTest(code=hex(code)):
                self.assertEqual(
                    pua_symbols.map_char(chr(code), "GUJVGC+KingsoftExtra"),
                    chr(code))
        text = "".join(chr(code) for code in PM_HOLD_CODES)
        self.assertEqual(
            pua_symbols.map_text(text, lambda _i: "EUXJEI+PMExtra"), (text, 0))

    def test_unknown_code_stays_raw(self):
        for family, code in (("KingsoftSign", 0xF000), ("KingsoftSign", 0xF0FF),
                             ("KingsoftExtra", 0xF099), ("PMExtra", 0xF044)):
            with self.subTest(family=family, code=hex(code)):
                self.assertEqual(
                    pua_symbols.map_char(chr(code), font_name(family)), chr(code))

    def test_map_text_mixed_families(self):
        text = "\uf03dx\uf0b1y\uf0e4\uf056"
        fonts = {0: "HAGENF+KingsoftSign", 2: "EUXJEI+PMExtra",
                 4: "EUXJEI+PMExtra", 5: "GUJVGC+KingsoftExtra"}
        mapped, count = pua_symbols.map_text(text, lambda i: fonts.get(i))
        self.assertEqual(mapped, "=x\u2211y\uf0e4\u25B3")
        self.assertEqual(count, 3)

    def test_idempotent(self):
        text = "\uf0ce\uf0b4\uf0de\uf0f4"
        fonts = {0: "HAGENF+KingsoftSign", 1: "HAGENF+KingsoftSign",
                 2: "HAGENF+KingsoftSign", 3: "EUXJEI+PMExtra"}
        once, first = pua_symbols.map_text(text, lambda i: fonts.get(i))
        twice, second = pua_symbols.map_text(once, lambda i: fonts.get(i))
        self.assertEqual(once, "\u2208\u00D7\u21D2|")
        self.assertEqual(first, 4)
        self.assertEqual((twice, second), (once, 0))


if __name__ == "__main__":
    unittest.main()
