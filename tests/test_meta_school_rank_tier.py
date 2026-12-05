"""学校候选排序：精确 / 前缀档优先于频次，频次只在同档内换次序。

钉住 2026-12-05 用户拍板的四条：
- 第一档是精确 / 前缀（前缀长度 ≥2）命中：输入与全称、简称、全拼或全拼首字母
  完全相等（大小写不敏感），或输入是它们的前缀且够两个字；
- 第二档是其余命中（子串、模糊）；
- 两档之间先分档，档内才按 pick_count 降序，再回到「命中分 → 短名 → 全拼 → 编号」；
- 频次既不扩大命中面，也不能把模糊命中的常用学校抬到精确命中的学校前面。

直接跑 `rank()`（不起服务）：频次用 `unittest.mock` 钉死，字典行用合成数据。

运行：`.venv/Scripts/python.exe -m unittest tests.test_meta_school_rank_tier`
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]
try:
    from app.core.config import plugin_source_root

    _source = plugin_source_root()
except Exception:  # noqa: BLE001 - 按脚本路径直跑时回落同级插件仓
    _source = None
_PLUGIN_ROOT = Path(_source) if _source else _ROOT.parent / "jiuzhang-plugins" / "src"
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_PLUGIN_ROOT / "org.jiuzhang.editor"))

from backend.pending.meta import school_catalog  # noqa: E402


def _row(ident: str, full_name: str, short_name: str = "", **letters: str) -> dict:
    """一行合成学校；拼音只带测试真正要比的那几个串。"""
    return {
        "id": ident,
        "full_name": full_name,
        "short_name": short_name,
        "initials": letters.get("initials", ""),
        "pinyin": letters.get("pinyin", ""),
        "short_initials": letters.get("short_initials", ""),
        "short_pinyin": letters.get("short_pinyin", ""),
    }


class RankMatchTierTest(unittest.TestCase):
    def _order(self, rows: list[dict], query: str,
               counts: dict[str, int], limit: int = 10) -> list[str]:
        with mock.patch.object(school_catalog, "pick_counts", return_value=counts):
            found = school_catalog.rank(rows, query, limit)
        return [str(row["id"]) for row in found]

    # ---------- 1. 精确命中压过高频次的子串命中 ----------

    def test_01_exact_hit_beats_high_frequency_substring_hit(self) -> None:
        rows = [
            _row("sch_a", "哈尔滨市实验中学分校"),  # 规范形「哈尔滨实验中学分校」：子串命中
            _row("sch_b", "实验中学"),              # 与查询完全相等：精确命中
        ]
        order = self._order(rows, "实验中学", {"sch_a": 10, "sch_b": 0})
        print("\n[精确压频次] 频次 10 的子串命中 vs 频次 0 的精确命中 →", order)
        self.assertEqual(order, ["sch_b", "sch_a"],
                         "精确命中必须压过频次 10 的子串命中")

    def test_02_normalized_exact_counts_as_exact(self) -> None:
        # 抹平「市 / 第」之后相等，仍算精确档：不能因为原文不同掉进子串档。
        rows = [
            _row("sch_a", "黑龙江哈尔滨市第三中学校"),  # 规范形里「哈尔滨三中」在中间：子串命中
            _row("sch_b", "哈尔滨市第三中学校"),        # 规范形与查询相等：精确命中
        ]
        order = self._order(rows, "哈尔滨三中", {"sch_a": 9, "sch_b": 0})
        print("[规范形精确] 「哈尔滨三中」vs「哈尔滨市第三中学校」→", order)
        self.assertEqual(order, ["sch_b", "sch_a"],
                         "规范形相等就是精确命中，不能被子串命中的频次压过")

    # ---------- 2. 两所都精确命中：频次高的在前 ----------

    def test_03_two_exact_hits_sort_by_pick_count(self) -> None:
        rows = [
            _row("sch_a", "哈尔滨市第三中学校", short_name="哈三中",
                 short_initials="hsz", short_pinyin="hasanzhong"),
            _row("sch_b", "哈尔滨市第四中学校", short_name="哈四中",
                 short_initials="hsz", short_pinyin="hasizhong"),
        ]
        order = self._order(rows, "hsz", {"sch_a": 1, "sch_b": 4})
        print("[同档精确] 首字母都精确命中 hsz，频次 1 vs 4 →", order)
        self.assertEqual(order, ["sch_b", "sch_a"],
                         "同档内频次高的必须在前")

    def test_04_two_prefix_hits_sort_by_pick_count(self) -> None:
        rows = [
            _row("sch_a", "大庆实验中学", short_name="大庆实验"),
            _row("sch_b", "大庆铁人中学", short_name="大庆铁人"),
        ]
        order = self._order(rows, "大庆", {"sch_a": 0, "sch_b": 3})
        print("[同档前缀] 简称前缀都是「大庆」，频次 0 vs 3 →", order)
        self.assertEqual(order, ["sch_b", "sch_a"],
                         "同档前缀命中里频次高的必须在前")

    # ---------- 3. 两所都模糊命中：频次高的在前 ----------

    def test_05_two_fuzzy_hits_sort_by_pick_count(self) -> None:
        rows = [
            _row("sch_a", "哈尔滨市第一实验中学"),  # 「实验」在中间，非前缀
            _row("sch_b", "大庆市实验中学"),        # 「实验」也在中间，非前缀
        ]
        order = self._order(rows, "实验", {"sch_a": 0, "sch_b": 4})
        print("[同档模糊] 都是子串命中「实验」，频次 0 vs 4 →", order)
        self.assertEqual(order, ["sch_b", "sch_a"],
                         "同档模糊命中里频次高的必须在前")

    # ---------- 4. 单字前缀不升级成 0 档 ----------

    def test_06_single_char_prefix_is_not_tier_zero(self) -> None:
        rows = [
            _row("sch_a", "哈尔滨市第三中学校", short_name="哈三中"),
            _row("sch_b", "齐齐哈尔市实验中学", short_name="齐实验"),
        ]
        order = self._order(rows, "哈", {"sch_a": 0, "sch_b": 10})
        print("[单字前缀] 「哈」前缀命中 vs 子串命中，频次 0 vs 10 →", order)
        self.assertEqual(order, ["sch_b", "sch_a"],
                         "单字不是精确 / 前缀档，频次仍在同档内说话")

    # ---------- 5. 频次不扩大命中面 ----------

    def test_07_frequency_never_adds_unmatched_rows(self) -> None:
        rows = [_row("sch_a", "哈尔滨市第三中学校", short_name="哈三中")]
        order = self._order(rows, "大庆", {"sch_a": 99})
        print("[频次不扩面] 高频次但不命中「大庆」→", order)
        self.assertEqual(order, [])


if __name__ == "__main__":
    unittest.main()
