# -*- coding: utf-8 -*-
"""数值＋单位归一（#UNIT-NORM-01）：纯函数 golden，逐条断言精确输出。

覆盖任务卡 A–G：符号/多字符单位整段进公式、中文单位文本＋NBSP、范围/公差/
尺寸三种连接、角度与温度、单字母单位的题内角色与局部证据（含冲突 pending）、
保护边界（公式/``\\text``/URL/代码/题号/日期/百分位）、幂等、题目字段范围，
以及本地 VLM 接线（PDF 直取组合路已下架，不再测文字直取）。

运行：``.venv/Scripts/python.exe -m unittest tests.test_unit_norm``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.content import scan_text, unit_norm  # noqa: E402
from app.core.ingest.recognize import shared, vlm_local  # noqa: E402

NB = "\u00a0"


def norm(text: str, pending=None) -> str:
    return unit_norm.normalize_text(text, pending=pending)


class SymbolUnitTest(unittest.TestCase):
    """A：符号/多字符单位——原文有没有空格都算单位，整段进公式。"""

    def test_01_multi_char_unit_without_space(self) -> None:
        self.assertEqual(norm("3cm"), r"$3\,\mathrm{cm}$")
        self.assertEqual(norm("3 cm"), r"$3\,\mathrm{cm}$")

    def test_02_unit_table(self) -> None:
        cases = {
            "3mm": r"$3\,\mathrm{mm}$",
            "3km": r"$3\,\mathrm{km}$",
            "3dm": r"$3\,\mathrm{dm}$",
            "5kg": r"$5\,\mathrm{kg}$",
            "5mg": r"$5\,\mathrm{mg}$",
            "3mol": r"$3\,\mathrm{mol}$",
            "10min": r"$10\,\mathrm{min}$",
            "2mL": r"$2\,\mathrm{mL}$",
            "6Pa": r"$6\,\mathrm{Pa}$",
            "6kPa": r"$6\,\mathrm{kPa}$",
            "6MPa": r"$6\,\mathrm{MPa}$",
            "50Hz": r"$50\,\mathrm{Hz}$",
            "2kHz": r"$2\,\mathrm{kHz}$",
            "4MHz": r"$4\,\mathrm{MHz}$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(norm(source), expected)

    def test_03_decimal_number_keeps_its_digits(self) -> None:
        self.assertEqual(norm("2.5cm"), r"$2.5\,\mathrm{cm}$")

    def test_04_percent_escaped_inside_formula(self) -> None:
        self.assertEqual(norm("85%"), r"$85\,\%$")

    def test_05_celsius_spellings_unify(self) -> None:
        expected = r"$25\,^{\circ}\mathrm{C}$"
        for source in ("25°C", "25℃", "25 °C"):
            with self.subTest(source=source):
                self.assertEqual(norm(source), expected)

    def test_06_fahrenheit(self) -> None:
        self.assertEqual(norm("25°F"), r"$25\,^{\circ}\mathrm{F}$")

    def test_07_degree_angle_has_no_gap(self) -> None:
        self.assertEqual(norm("30°"), r"$30^\circ$")

    def test_08_percent_quantile_is_protected(self) -> None:
        for source in ("80%分位数", "80% 分位数", "第 80% 分位数",
                       "50%百分位", "50%分位点"):
            with self.subTest(source=source):
                self.assertEqual(norm(source), source)

    def test_09_percent_before_cjk_prose_is_wrapped(self) -> None:
        self.assertEqual(norm("50%的同学"), r"$50\,\%$的同学")
        self.assertEqual(norm("85%的通过率"), r"$85\,\%$的通过率")
        self.assertEqual(norm("50% 的同学"), r"$50\,\%$ 的同学")

    def test_10_composite_units(self) -> None:
        self.assertEqual(norm("3 m/s"), r"$3\,\mathrm{m/s}$")
        self.assertEqual(norm("3m/s"), r"$3\,\mathrm{m/s}$")
        self.assertEqual(norm("3kg/m³"), r"$3\,\mathrm{kg/m^{3}}$")
        self.assertEqual(norm("3m³"), r"$3\,\mathrm{m^{3}}$")


class ChineseUnitTest(unittest.TestCase):
    """B：中文单位保持文本，数值与单位之间一个 NBSP，最长匹配。"""

    def test_11_cjk_unit_joins_with_nbsp(self) -> None:
        self.assertEqual(norm("3厘米"), "3" + NB + "厘米")
        self.assertEqual(norm("3 厘米"), "3" + NB + "厘米")

    def test_12_longest_match(self) -> None:
        self.assertEqual(norm("150分"), "150" + NB + "分")
        self.assertEqual(norm("150分钟"), "150" + NB + "分钟")
        self.assertEqual(norm("2小时"), "2" + NB + "小时")

    def test_13_year_joins_with_nbsp(self) -> None:
        self.assertEqual(norm("2025年"), "2025" + NB + "年")

    def test_14_unit_family(self) -> None:
        for unit in ("米", "千米", "毫米", "分米", "千克", "克", "毫克", "吨",
                     "秒", "人", "月", "日", "天", "题", "页", "元"):
            with self.subTest(unit=unit):
                self.assertEqual(norm("3" + unit), "3" + NB + unit)

    def test_15_already_nbsp_is_stable(self) -> None:
        once = norm("3 厘米")
        self.assertEqual(norm(once), once)
        self.assertEqual(once.count(NB), 1)


class RangeTest(unittest.TestCase):
    """C：范围/公差/尺寸——符号连接进公式，中文连接词绝不进公式。"""

    def test_16_symbol_range(self) -> None:
        expected = r"$3\sim5\,\mathrm{cm}$"
        for source in ("3~5cm", "3～5cm", "3-5cm", "3–5cm", "3cm~5cm"):
            with self.subTest(source=source):
                self.assertEqual(norm(source), expected)

    def test_17_cn_connector_symbol_unit_stays_outside_formula(self) -> None:
        self.assertEqual(norm("3至5cm"), r"$3$ 至 $5\,\mathrm{cm}$")
        self.assertEqual(norm("3cm至5cm"), r"$3$ 至 $5\,\mathrm{cm}$")

    def test_18_cn_connector_cjk_unit_does_not_copy_left_unit(self) -> None:
        self.assertEqual(norm("3至5厘米"), "3 至 5" + NB + "厘米")
        self.assertEqual(norm("3到5厘米"), "3 到 5" + NB + "厘米")
        self.assertEqual(norm("3～5厘米"), "3 ～ 5" + NB + "厘米")
        self.assertEqual(norm("3厘米至5厘米"),
                         "3" + NB + "厘米 至 5" + NB + "厘米")
        self.assertEqual(norm("3厘米～5厘米"),
                         "3" + NB + "厘米 ～ 5" + NB + "厘米")
        self.assertEqual(norm("2020～2025年"), "2020～2025" + NB + "年")
        self.assertEqual(norm("2020至2025年"), "2020 至 2025" + NB + "年")

    def test_19_tolerance(self) -> None:
        self.assertEqual(norm("3.0±0.1cm"), r"$3.0\pm0.1\,\mathrm{cm}$")
        self.assertEqual(norm("3.0±0.1 厘米"), "3.0±0.1" + NB + "厘米")

    def test_20_dimension(self) -> None:
        self.assertEqual(norm("3cm×5cm"),
                         r"$3\,\mathrm{cm}\times5\,\mathrm{cm}$")
        self.assertEqual(norm("3厘米×5厘米"),
                         "3" + NB + "厘米×5" + NB + "厘米")

    def test_21_bare_range_without_unit_is_untouched(self) -> None:
        for source in ("3～5", "3~5", "3-5"):
            with self.subTest(source=source):
                self.assertEqual(norm(source), source)

    def test_22_percent_range(self) -> None:
        self.assertEqual(norm("3%~5%"), r"$3\sim5\,\%$")


class AngleTemperatureTest(unittest.TestCase):
    """D：角度不加空格；温度统一 ``^{\\circ}`` 写法；裸范围不硬包。"""

    def test_23_degree_and_temperature_are_distinct(self) -> None:
        self.assertEqual(norm("30°"), r"$30^\circ$")
        self.assertEqual(norm("30°C"), r"$30\,^{\circ}\mathrm{C}$")

    def test_24_bare_numbers_are_untouched(self) -> None:
        for source in ("共有 12 个", "3.14", "（3）", "A", "12."):
            with self.subTest(source=source):
                self.assertEqual(norm(source), source)


class LetterContextTest(unittest.TestCase):
    """E：单字母单位逐次看题内角色与局部证据；冲突只记 pending。"""

    def test_25_declared_scalar_is_a_variable(self) -> None:
        self.assertEqual(norm("已知 m>0，3m"), "已知 m>0，3m")
        self.assertEqual(norm("m∈R，3m"), "m∈R，3m")

    def test_26_declared_scalar_with_evidence_stays_but_pends(self) -> None:
        pending: list[dict] = []
        source = "已知 m>0，长 3m"
        self.assertEqual(norm(source, pending), source)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["kind"], "unit_conflict")
        self.assertEqual(pending[0]["letter"], "m")
        self.assertEqual(pending[0]["token"], "3m")
        self.assertEqual(pending[0]["roles"], ["scalar"])

    def test_27_evidence_without_declaration_wraps(self) -> None:
        self.assertEqual(norm("长 3m"), r"长 $3\,\mathrm{m}$")
        self.assertEqual(norm("速度为 3 m"), r"速度为 $3\,\mathrm{m}$")

    def test_28_no_declaration_no_evidence_stays(self) -> None:
        self.assertEqual(norm("3m"), "3m")
        self.assertEqual(norm("5 A"), "5 A")

    def test_29_statistic_declaration_is_a_variable(self) -> None:
        pending: list[dict] = []
        source = "方差记为 s²，2 s"
        self.assertEqual(norm(source, pending), source)
        self.assertEqual(pending, [])
        self.assertEqual(norm("标准差 s，3 s"), "标准差 s，3 s")

    def test_30_function_role_needs_evidence(self) -> None:
        self.assertEqual(norm("g(x) 且质量 5 g"), "g(x) 且质量 $5\\,\\mathrm{g}$")

    def test_31_point_role_does_not_make_ampere_a_speed_unit(self) -> None:
        pending: list[dict] = []
        source = "点 A，速度为 3 A"
        self.assertEqual(norm(source, pending), source)
        self.assertEqual(pending[0]["kind"], "unit_dim_mismatch")
        self.assertEqual(pending[0]["letter"], "A")
        self.assertEqual(pending[0]["evidence"], "速度")

    def test_32_same_letter_ratio_is_not_a_unit(self) -> None:
        symbols = unit_norm.build_symbols("已知 m>0")
        self.assertEqual(unit_norm.normalize_text("3m/4m", symbols), "3m/4m")
        self.assertEqual(norm("3m/4m"), "3m/4m")

    def test_33_min_is_function_but_min_after_a_number_is_a_unit(self) -> None:
        self.assertEqual(norm("min(a,b)"), "min(a,b)")
        self.assertEqual(norm("3 min"), r"$3\,\mathrm{min}$")

    def test_34_set_declaration_with_constant(self) -> None:
        pending: list[dict] = []
        source = "设 m 为常数，长 3m"
        self.assertEqual(norm(source, pending), source)
        self.assertEqual(len(pending), 1)

    def test_35_single_letter_range_uses_range_evidence(self) -> None:
        self.assertEqual(norm("长 3~5m"), r"长 $3\sim5\,\mathrm{m}$")
        self.assertEqual(norm("已知 m>0，3~5m"), "已知 m>0，3~5m")

    def test_54_dimension_table_accepts_matching_quantifier(self) -> None:
        cases = {
            "质量为 3 g": r"质量为 $3\,\mathrm{g}$",
            "时间为 3 s": r"时间为 $3\,\mathrm{s}$",
            "长为 3 m": r"长为 $3\,\mathrm{m}$",
            "体积 3 L": r"体积 $3\,\mathrm{L}$",
            "重力 5N": r"重力 $5\,\mathrm{N}$",
            "功率 5W": r"功率 $5\,\mathrm{W}$",
            "电压 5V": r"电压 $5\,\mathrm{V}$",
            "电流 5A": r"电流 $5\,\mathrm{A}$",
            "做功 5J": r"做功 $5\,\mathrm{J}$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(norm(source), expected)

    def test_55_dimension_mismatch_stays_and_pends(self) -> None:
        cases = {
            "质量为 3 m": ("m", "长度", "质量"),
            "速度为 3 A": ("A", "电流", "速度"),
            "长为 3 g": ("g", "质量", "长"),
        }
        for source, (letter, unit_dim, evidence) in cases.items():
            with self.subTest(source=source):
                pending: list[dict] = []
                self.assertEqual(norm(source, pending), source)
                self.assertEqual(len(pending), 1)
                self.assertEqual(pending[0]["kind"], "unit_dim_mismatch")
                self.assertEqual(pending[0]["letter"], letter)
                self.assertEqual(pending[0]["unit_dim"], [unit_dim])
                self.assertEqual(pending[0]["evidence"], evidence)

    def test_56_negative_sign_enters_formula(self) -> None:
        self.assertEqual(norm("-5°C"), r"$-5\,^{\circ}\mathrm{C}$")
        self.assertEqual(norm("\u22125°C"), "$\u22125\\,^{\\circ}\\mathrm{C}$")
        self.assertEqual(norm("+3cm"), r"$+3\,\mathrm{cm}$")
        self.assertEqual(norm("-5厘米"), "-5" + NB + "厘米")

    def test_57_binary_minus_is_not_swallowed(self) -> None:
        self.assertEqual(norm("x-3cm"), r"x-$3\,\mathrm{cm}$")
        self.assertEqual(norm("3-5cm"), r"$3\sim5\,\mathrm{cm}$")

    def test_58_process_word_uses_unit_dimension(self) -> None:
        cases = {
            "经过 420s 后": r"经过 $420\,\mathrm{s}$ 后",
            "超过 1 h": r"超过 $1\,\mathrm{h}$",
            "购买10g 黄金": r"购买$10\,\mathrm{g}$ 黄金",
            "经过 3 m": r"经过 $3\,\mathrm{m}$",
            "超过 3 A": r"超过 $3\,\mathrm{A}$",
            "达到 5V": r"达到 $5\,\mathrm{V}$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(norm(source), expected)

    def test_59_explicit_dimension_beats_process_word(self) -> None:
        cases = {
            "经过路段长为 3 g": ("g", "长"),
            "超过质量为 3 m": ("m", "质量"),
        }
        for source, (letter, evidence) in cases.items():
            with self.subTest(source=source):
                pending: list[dict] = []
                self.assertEqual(norm(source, pending), source)
                self.assertEqual(pending[0]["kind"], "unit_dim_mismatch")
                self.assertEqual(pending[0]["letter"], letter)
                self.assertEqual(pending[0]["evidence"], evidence)


class ProtectionTest(unittest.TestCase):
    """F：公式/``\\text``/URL/代码/题号/日期/百分位保护。"""

    def test_36_question_numbers_are_untouched(self) -> None:
        for source in ("第3题", "第3～5题", "第 3 ～ 5 题", "第3页", "第3年"):
            with self.subTest(source=source):
                self.assertEqual(norm(source), source)

    def test_37_existing_formula_is_not_rewrapped(self) -> None:
        for source in (r"$3\,\mathrm{cm}$", r"$85\,\%$",
                       r"$3.0\pm0.1\,\mathrm{cm}$",
                       r"$3\,\mathrm{cm}\times5\,\mathrm{cm}$",
                       r"$25\,^{\circ}\mathrm{C}$", r"$30^\circ$", "$x=3$"):
            with self.subTest(source=source):
                self.assertEqual(norm(source), source)

    def test_38_formula_interior_units_are_tidied(self) -> None:
        self.assertEqual(norm("$3cm$"), r"$3\,\mathrm{cm}$")
        self.assertEqual(norm(r"$3\mathrm{cm}$"), r"$3\,\mathrm{cm}$")
        self.assertEqual(norm(r"$25^\circ C$"), r"$25\,^{\circ}\mathrm{C}$")
        self.assertEqual(norm("$85%$"), r"$85\,\%$")
        self.assertEqual(norm(r"$20\%$"), r"$20\%$")

    def test_39_text_macro_is_untouched(self) -> None:
        source = r"$\text{3cm}$"
        self.assertEqual(norm(source), source)

    def test_40_url_and_inline_code_are_untouched(self) -> None:
        self.assertEqual(norm("详见 https://example.com/3cm"),
                         "详见 https://example.com/3cm")
        self.assertEqual(norm("`3cm`"), "`3cm`")

    def test_41_dates_are_untouched(self) -> None:
        for source in ("2026-11-21", "2026年11月21日"):
            with self.subTest(source=source):
                self.assertEqual(norm(source), source)

    def test_42_option_label_and_question_no_are_kept(self) -> None:
        self.assertEqual(norm("A. 3cm"), r"A. $3\,\mathrm{cm}$")
        self.assertEqual(norm("12."), "12.")
        self.assertEqual(norm("3.14"), "3.14")

    def test_43_page_word_alone_joins(self) -> None:
        self.assertEqual(norm("3页"), "3" + NB + "页")
        self.assertEqual(norm("共3页"), "共3" + NB + "页")


class QuestionTest(unittest.TestCase):
    """题目字段范围：只动 stem/solution/options[].content，answer 不动。"""

    def test_44_fields(self) -> None:
        question = {
            "stem": "长 3m，宽 2m",
            "solution": "面积 6m²",
            "options": [{"key": "A", "content": "3cm"},
                        {"key": "B", "content": "3 cm"}],
            "answer": "3cm",
        }
        out = unit_norm.normalize_question(question)
        self.assertEqual(out["stem"], r"长 $3\,\mathrm{m}$，宽 $2\,\mathrm{m}$")
        self.assertEqual(out["solution"], r"面积 $6\,\mathrm{m^{2}}$")
        self.assertEqual(out["options"][0]["content"], r"$3\,\mathrm{cm}$")
        self.assertEqual(out["options"][1]["content"], r"$3\,\mathrm{cm}$")
        self.assertEqual(out["answer"], "3cm")

    def test_45_input_is_not_mutated(self) -> None:
        question = {"stem": "长 3m", "options": [{"key": "A", "content": "3cm"}]}
        unit_norm.normalize_question(question)
        self.assertEqual(question["stem"], "长 3m")
        self.assertEqual(question["options"][0]["content"], "3cm")

    def test_46_odd_fields_are_tolerated(self) -> None:
        self.assertEqual(unit_norm.normalize_question({}), {})
        self.assertIsNone(unit_norm.normalize_question(None))
        out = unit_norm.normalize_question({"stem": "3cm", "options": "bad"})
        self.assertEqual(out["options"], "bad")

    def test_47_pending_is_reported_per_question(self) -> None:
        pending: list[dict] = []
        unit_norm.normalize_question(
            {"stem": "已知 m>0，长 3m", "answer": "略"}, pending)
        self.assertEqual(len(pending), 1)

    def test_48_switch_off_is_verbatim(self) -> None:
        with mock.patch.object(unit_norm, "ENABLE_UNIT_NORM", False):
            self.assertEqual(unit_norm.normalize_text("3cm"), "3cm")
            question = {"stem": "3cm"}
            self.assertIs(unit_norm.normalize_question(question), question)

    def test_49_symbols_roles(self) -> None:
        symbols = unit_norm.build_symbols(
            "已知 m>0，设 t 为常数，g(x)，点 A，线段 BC，方差记为 s²，标准差 σ")
        self.assertIn("scalar", symbols["m"])
        self.assertIn("scalar", symbols["t"])
        self.assertIn("function", symbols["g"])
        self.assertIn("point", symbols["A"])
        self.assertIn("point", symbols["B"])
        self.assertIn("statistic", symbols["s"])


class IdempotenceTest(unittest.TestCase):
    """G：同一输入跑两遍逐字相同。"""

    def test_50_acceptance_outputs_are_idempotent(self) -> None:
        sources = ("3cm", "3 cm", "85%", "25°C", "25℃", "30°", "3~5cm",
                   "3至5cm", "3.0±0.1cm", "3cm×5cm", "3 厘米", "150分",
                   "2025年", "长 3m", "g(x) 且质量 5 g", "3 m/s",
                   "$3cm$", r"$25^\circ C$", "3千克", "3至5厘米",
                   "50%的同学", "2020～2025年", "3厘米～5厘米",
                   "-5°C", "x-3cm", "质量为 3 m")
        for source in sources:
            with self.subTest(source=source):
                once = norm(source)
                self.assertEqual(norm(once), once, source)


class WiringTest(unittest.TestCase):
    """已知路径接线：本地 VLM。"""

    def test_53_vlm_path_normalizes_after_notation(self) -> None:
        payload = ('{"type":"fill_blank","stem":"长 3m","options":[],'
                   '"answer":"3cm","solution":"面积 6m²"}')
        with mock.patch.object(vlm_local, "_chat",
                               return_value={"ok": True, "text": payload}):
            outcome = vlm_local.recognize_image(
                b"png", {"base_url": "http://127.0.0.1:1", "token": "t"})
        self.assertTrue(outcome["ok"])
        document = shared.document_from_ai(outcome["question"], {})
        self.assertEqual(document["stem"], r"长 $3\,\mathrm{m}$")
        self.assertEqual(document["solution"], r"面积 $6\,\mathrm{m^{2}}$")
        self.assertEqual(document["answer"]["final"], "3cm")

    def test_60_escaped_dollar_pair_is_normalized_once(self) -> None:
        parsed = scan_text.parse_scan_text("已知 $3cm$ 的长方形")
        self.assertEqual(parsed["stem"], r"已知 \$3cm\$ 的长方形")
        normalized = unit_norm.normalize_question(parsed)
        self.assertEqual(normalized["stem"], r"已知 \$3\,\mathrm{cm}\$ 的长方形")
        self.assertNotIn(r"\$$", normalized["stem"])
        self.assertEqual(unit_norm.normalize_text(r"\$x=3\$"), r"\$x=3\$")
        self.assertEqual(unit_norm.normalize_text("$3cm$"), r"$3\,\mathrm{cm}$")

    def test_61_vlm_path_surfaces_unit_pending(self) -> None:
        payload = ('{"type":"solution","stem":"已知 m>0，长 3m","options":[],'
                   '"answer":"","solution":""}')
        with mock.patch.object(vlm_local, "_chat",
                               return_value={"ok": True, "text": payload}):
            outcome = vlm_local.recognize_image(
                b"png", {"base_url": "http://127.0.0.1:1", "token": "t"})
        question = outcome["question"]
        self.assertIn("3m", question["stem"])
        document = shared.document_from_ai(question, {})
        pending = document["extensions"]["org.jiuzhang.editor"]["unit_pending"]
        self.assertEqual(pending[0]["kind"], "unit_conflict")


class DollarQuantityTest(unittest.TestCase):
    """H：$3$ cm 的裸单位吸附；带单位的量整体进公式（第 57 条 2026-12-04 修订）。"""

    def test_62_dollar_number_absorbs_following_symbol_unit(self) -> None:
        expected = r"$3\,\mathrm{cm}$"
        for source in ("3 cm", "3cm", "$3$ cm", "$3$cm"):
            with self.subTest(source=source):
                self.assertEqual(norm(source), expected)

    def test_63_dot_and_slash_composite_units_are_upright(self) -> None:
        cases = {
            "3 km·h⁻¹": r"$3\,\mathrm{km\cdot h^{-1}}$",
            "3 m·s⁻¹": r"$3\,\mathrm{m\cdot s^{-1}}$",
            "3 N·m": r"$3\,\mathrm{N\cdot m}$",
            "3 kW·h": r"$3\,\mathrm{kW\cdot h}$",
            "3 m/s²": r"$3\,\mathrm{m/s^{2}}$",
            "3 m/s³": r"$3\,\mathrm{m/s^{3}}$",
            "3 kg·m/s²": r"$3\,\mathrm{kg\cdot m/s^{2}}$",
            "3 g·cm⁻³": r"$3\,\mathrm{g\cdot cm^{-3}}$",
            "3 mol·L⁻¹": r"$3\,\mathrm{mol\cdot L^{-1}}$",
            "3 Ω·m": r"$3\,\mathrm{\Omega\cdot m}$",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(norm(source), expected)

    def test_64_cjk_units_stay_in_text_even_after_dollar_number(self) -> None:
        self.assertEqual(norm("3立方米"), "3" + NB + "立方米")
        self.assertEqual(norm("3千瓦时"), "3" + NB + "千瓦时")
        self.assertEqual(norm("3 平方米"), "3" + NB + "平方米")
        self.assertEqual(norm("$3$ 立方米"), "3" + NB + "立方米")
        self.assertNotIn("$", norm("3 厘米"))

    def test_65_variable_formula_is_not_touched(self) -> None:
        for source in ("$x=1$ m", "$3-5$ cm", "$2n$ cm", "$x$ m"):
            with self.subTest(source=source):
                self.assertEqual(norm(source), source)

    def test_66_single_letter_unit_still_needs_evidence(self) -> None:
        self.assertEqual(norm("$3$ m"), "$3$ m")
        self.assertEqual(norm("长为 $3$ m"), r"长为 $3\,\mathrm{m}$")

    def test_68_math_field_units_use_upright_mathrm(self) -> None:
        """解析公式里的变量/数字＋单字母单位要写成 \\mathrm，不能整段斜体（B-007 Q18）。"""
        question = {
            "stem": "售货员先将 $5\\mathrm{g}$ 砝码放在左盘",
            "solution": ("先称得黄金为$x g$，后称得黄金为$y g$，大于$10g$，"
                         "又将$5g$的砝码放在左盘，再取黄金 $mg$ 放在右盘，"
                         "此时 $m=\\frac{5a}{b}$，$x+y=10$，因 $x,y$ 都是黄金。"),
        }
        out = unit_norm.normalize_question(question)
        solution = out["solution"]
        for expected in (r"$x\,\mathrm{g}$", r"$y\,\mathrm{g}$",
                         r"$10\,\mathrm{g}$", r"$5\,\mathrm{g}$",
                         r"$m\,\mathrm{g}$"):
            self.assertIn(expected, solution)
        self.assertNotIn("10g", solution)
        self.assertEqual(out["stem"], question["stem"], "题干已规范的写法不动")
        self.assertEqual(unit_norm.normalize_question(out)["solution"], solution)
        # 题内声明为变量的字母不做单位改写（3m 保持变量式）。
        keep = unit_norm.normalize_question({
            "solution": "已知 $m>0$，则长度为 $3m$ 的线段。"})
        self.assertIn("$3m$", keep["solution"])
        # B-006 Q18 同题多单位：正文裸写 5g 旁有「砝码」作质量证据，也要包成直立单位。
        plain = unit_norm.normalize_question({
            "stem": "先将 $5\\mathrm{g}$ 砝码放左盘；(2)如果售货员又将 5g 的砝码放在左盘。"})
        self.assertIn(r"$5\,\mathrm{g}$ 的砝码", plain["stem"])
        self.assertNotIn("又将 5g", plain["stem"])
        self.assertEqual(unit_norm.normalize_question(plain)["stem"], plain["stem"])

    def test_67_absorption_is_idempotent(self) -> None:
        for source in ("$3$ cm", "3 km·h⁻¹", "3 N·m", "3立方米", "$3$ 厘米"):
            with self.subTest(source=source):
                once = norm(source)
                self.assertEqual(norm(once), once)


if __name__ == "__main__":
    unittest.main()
