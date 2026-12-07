"""学校候选的「首字母子序列」档（tier 2）与预填的缩略子序列兜底。

钉住 2026-12-06 排定的四条：
- 纯字母、≥3 位的查询，若精确 / 前缀 / 子串全落空，再按**首字母子序列**比一遍：
  ``hsdfz`` 依次出现在 ``hebsfdxfszx`` 里（不要求连续）→ 认得「哈尔滨师范大学附属中学」，
  同档也认得「华南师范大学附属中学」（2026-12-07 新库 436 行后两校都在池里）；
- 这一档永远排在精确 / 前缀 / 子串命中之后（tier 2），档内仍先看频次；
- 子序列命中最多回 5 条；中文查询不参与这一档（中文由预填的缩略子序列兜底）；
- 预填端到端：「哈师大附中2022-2023学年高一10月月考试题+答案」要认出 dim_schools 180
  （哈尔滨师范大学附属中学）、地区 66（哈尔滨）、省级 65（黑龙江）。

直接跑 ``rank()`` 与 ``parse_source_name``（不起服务）：前者用真实 436 行字典，
频次钉死成 0；后者用引擎同一份字典载荷。

运行：``.venv/Scripts/python.exe -m unittest tests.test_meta_school_subsequence``
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from tests import bank_v2_support  # noqa: E402
from tests import editor_v2_support  # noqa: F401,E402  - 挂 editor 后端的旧路径别名

from app.core.pending.meta import (  # noqa: E402
    autofill,
    autofill_school,
    autofill_store,
    school_catalog,
)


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


class SubsequenceTierTest(unittest.TestCase):
    """合成数据：档位、上限、门槛三件事一眼看得出（不碰引擎、不碰库）。"""

    def _order(self, rows: list[dict], query: str,
               counts: dict[str, int], limit: int = 10) -> list[str]:
        with mock.patch.object(school_catalog, "pick_counts", return_value=counts):
            found = school_catalog.rank(rows, query, limit)
        return [str(row["id"]) for row in found]

    def test_01_subsequence_hit_never_beats_exact_hit(self) -> None:
        rows = [
            _row("sch_a", "哈尔滨市第三中学校", short_name="哈三中",
                 short_initials="hsz", short_pinyin="hasanzhong"),
            _row("sch_b", "哈尔滨师范大学附属中学", short_name="哈师附",
                 initials="hebsfdxfszx", pinyin="haerbinshifandaxuefushuzhongxue",
                 short_initials="hsf", short_pinyin="hashifu"),
        ]
        order = self._order(rows, "hsz", {"sch_a": 0, "sch_b": 99})
        print("\n[子序列不压精确] hsz 精确命中 vs 子序列命中（频次 0 vs 99）→", order)
        self.assertEqual(order, ["sch_a", "sch_b"],
                         "精确命中必须排第一，频次 99 的子序列命中只能跟在后面")

    def test_02_subsequence_hit_never_beats_substring_hit(self) -> None:
        rows = [
            _row("sch_a", "某某学校", short_name="某某", initials="xxhszyy"),
            _row("sch_b", "哈尔滨师范大学附属中学", initials="hebsfdxfszx"),
        ]
        order = self._order(rows, "hsz", {"sch_a": 0, "sch_b": 99})
        print("[子序列不压子串] hsz 子串命中（中段）vs 子序列命中（频次 99）→", order)
        self.assertEqual(order, ["sch_a", "sch_b"],
                         "子串命中必须排第一，频次 99 的子序列命中只能跟在后面")

    def test_03_subsequence_hits_are_capped_at_five(self) -> None:
        rows = [
            _row("sch_%02d" % index, "第%d中学" % index,
                 initials="a" + "p" * index + "b" + "q" * index + "c")
            for index in range(1, 21)
        ]
        order = self._order(rows, "abc", {}, limit=10)
        print("[子序列封顶] 20 所学校的首字母都含 abc 子序列（没有一条含 abc 子串）→",
              len(order), "条")
        self.assertEqual(len(order), 5, "子序列命中最多回 5 条")

    def test_04_two_letter_query_never_uses_subsequence(self) -> None:
        rows = [_row("sch_a", "某某学校", initials="a" + "p" * 4 + "b")]
        self.assertEqual(self._order(rows, "ab", {}), [],
                         "两字母串命中面太宽，不进子序列档")
        self.assertEqual(self._order(rows, "apb", {}), ["sch_a"],
                         "三字母串才进子序列档")

    def test_05_chinese_query_never_uses_subsequence(self) -> None:
        rows = [_row("sch_a", "哈尔滨师范大学附属中学", initials="hebsfdxfszx")]
        self.assertEqual(self._order(rows, "哈师大附中", {}), [],
                         "中文查询照旧只比名字，不散着配字")

    def test_06_subsequence_rows_keep_the_letter_order(self) -> None:
        # zsdfh 不是 hsdfz 的子序列（顺序反了），不许命中。
        rows = [_row("sch_a", "哈尔滨师范大学附属中学", initials="hebsfdxfszx")]
        self.assertEqual(self._order(rows, "zsdfh", {}), [])
        self.assertEqual(self._order(rows, "hsdfz", {}), ["sch_a"])


class RealDictionaryTest(unittest.TestCase):
    """真实 436 行字典：引擎装进本进程，频次一律 0。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls._saved = (settings.workspace_id, os.environ.get("JZO_DATA_DIR"),
                      os.environ.get("JZO_PLUGINS_DIR"))
        os.environ["JZO_DATA_DIR"] = cls.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(bank_v2_support.plugin_source_dir())
        settings.workspace_id = None
        bank_v2_support.install()
        cls.addClassCleanup(bank_v2_support.uninstall)
        cls.addClassCleanup(cls._restore)
        cls.addClassCleanup(cls.tmp.cleanup)
        autofill_store.invalidate_dict_snapshot()
        school_catalog.invalidate()
        cls.dicts = autofill_store._fetch_dicts()
        if cls.dicts is not None:
            # 捂热 60 秒字典缓存：prefill_batch 的字典查询只有 100ms 软预算，
            # 冷启动会判降级（与 test_pending_meta_autofill 同一手法）。
            autofill_store._DICT_DATA = cls.dicts
            autofill_store._DICT_AT = time.monotonic()
        cls.pool = school_catalog.snapshot()["schools"]

    @classmethod
    def _restore(cls) -> None:
        workspace_id, data_dir, plugins = cls._saved
        settings.workspace_id = workspace_id
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def setUp(self) -> None:
        patcher = mock.patch.object(school_catalog, "pick_counts", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _names(self, query: str, limit: int = 10) -> list[str]:
        found = school_catalog.rank(self.pool, query, limit)
        names = [str(row.get("full_name") or "") for row in found]
        print("\n[" + query + "] " + str(len(names)) + " 条 → " + str(names))
        return names

    def test_10_hsdfz_lands_on_hebsfdxfszx(self) -> None:
        self.assertEqual(len(self.pool), 436, "出厂字典 = 347 基线 + 89 所百强中学")
        found = school_catalog.rank(self.pool, "hsdfz", 10)
        print("\n[hsdfz] 命中 →", [
            {key: row.get(key) for key in
             ("engine_id", "full_name", "initials", "short_initials")}
            for row in found])
        names = [str(row.get("full_name") or "") for row in found]
        self.assertIn("哈尔滨师范大学附属中学", names,
                      "hsdfz 必须认得哈师大附中（新库同档还有华南师大附中）")
        hit = next(row for row in found
                   if row.get("full_name") == "哈尔滨师范大学附属中学")
        self.assertEqual(hit["initials"], "hebsfdxfszx")
        self.assertEqual(hit["engine_id"], 180)
        # 华南师大附中（hnsfdxfszx）也是 hsdfz 的合法子序列，且全称更短，排在第一；
        # 这是 436 行字典下的真实歧义，不为了旧断言把它压下去。
        self.assertEqual(found[0]["full_name"], "华南师范大学附属中学")
        self.assertLessEqual(len(found), 5, "子序列命中最多 5 条")

    def test_11_hsz_keeps_the_exact_hits_on_top(self) -> None:
        exact = {str(row.get("full_name") or "") for row in self.pool
                 if str(row.get("short_initials") or "") == "hsz"
                 or str(row.get("initials") or "") == "hsz"}
        loose = {str(row.get("full_name") or "") for row in self.pool
                 if not school_catalog._score(row, "hsz")
                 and school_catalog._subsequence_score(row, "hsz")}
        print("[hsz] 精确档 =", sorted(exact), "；子序列档 =", len(loose), "所")
        names = self._names("hsz")
        self.assertEqual(exact, {"哈尔滨市第三中学校", "哈尔滨市第四中学校"},
                         "字典里首字母正好是 hsz 的就是哈三中 / 哈四中")
        self.assertEqual(set(names[:len(exact)]), exact, "精确命中必须整体排在最前面")
        for row in school_catalog.rank(self.pool, "hsz", 10):
            tier = (school_catalog._match_tier(row, "hsz")
                    if school_catalog._score(row, "hsz") else 2)
            print("   tier", tier, row.get("full_name"),
                  "initials=" + str(row.get("initials")),
                  "short_initials=" + str(row.get("short_initials")))
        self.assertLessEqual(len([name for name in names if name in loose]), 5,
                             "子序列命中最多回 5 条")
        self.assertEqual(len([name for name in names if name in loose]), 5,
                             "子序列档有 61 所命中时，正好封在 5 条，一条不多")

    def test_12_dqsyzx_still_lands_on_daqingshiyan(self) -> None:
        names = self._names("dqsyzx")
        self.assertEqual(names[0], "大庆实验中学")

    def test_13_absent_letter_strings_stay_small(self) -> None:
        sample = ["zzzq", "abcd", "qwer", "xyzv", "bcdf", "jklp",
                  "mnpq", "stvw", "vwxz", "jkqx"]
        for query in sample:
            found = school_catalog.rank(self.pool, query, 10)
            print("[" + query + "] " + str(len(found)) + " 条 →",
                  [str(row.get("full_name") or "") for row in found])
            self.assertLessEqual(len(found), 5, query + " 的子序列命中必须封在 5 条内")
        for query in ("zzzq", "abcd"):
            self.assertEqual(school_catalog.rank(self.pool, query, 10), [],
                             query + " 不该命中任何一所学校")

    def test_14_the_prefill_recognizes_the_school_the_region_and_the_province(self) -> None:
        name = "哈师大附中2022-2023学年高一10月月考试题+答案"
        parsed = autofill.parse_source_name(
            name, dict_names=autofill_store._dict_names(self.dicts))
        fields = parsed["fields"]
        autofill.resolve_ids(fields, self.dicts, flat=parsed["flat"])
        school = fields.get("school") or {}
        region = fields.get("region") or {}
        print("\n[端到端] school =",
              {key: school.get(key) for key in ("value", "id", "note")})
        print("[端到端] region =",
              {key: region.get(key) for key in ("value", "id", "note")})
        print("[端到端] exam_level =", (fields.get("exam_level") or {}).get("value"))
        code = next(str(row["code"]) for row in self.dicts["schools"]
                    if int(row.get("id") or 0) == 180)
        self.assertEqual(school.get("value"), "哈师大附中", "展示文本照文件名原文")
        self.assertEqual(school.get("id"), code, "school 落到 dim_schools 180 的 code 上")
        self.assertIn("dim_schools 180", str(school.get("note") or ""))
        self.assertEqual(region.get("value"), "哈尔滨")
        self.assertEqual(region.get("id"), 66)
        self.assertIn("（65）", str(region.get("note") or ""), "省级联动到黑龙江 65")
        self.assertEqual((fields.get("exam_level") or {}).get("value"), "学校统考")

    def test_16_absent_chinese_fragments_do_not_land_on_a_school(self) -> None:
        # 「库里没有这所学校」时宁可不认：尾巴不同 / 不到 3 字 / 字不挨着的都不许命中。
        for flat in ("哈师大附小2023年3月月考", "第一中学2023年3月月考",
                     "某某市实验中学2023年3月月考", "哈尔滨市第九十九中学2023年3月月考",
                     "外国语学校2023年3月月考"):
            hit = autofill_school.school_hit(flat, self.dicts["schools"])
            print("[负例]", flat, "→",
                  None if hit is None else (hit[0].get("name"), hit[1], hit[2]))
        for flat in ("哈师大附小2023年3月月考", "第一中学2023年3月月考",
                     "某某市实验中学2023年3月月考", "哈尔滨市第九十九中学2023年3月月考",
                     "外国语学校2023年3月月考"):
            self.assertIsNone(autofill_school.school_hit(flat, self.dicts["schools"]),
                              flat + " 字典里没有这所学校，不许拿别的学校顶替")

    def test_17_a_new_batch_lands_the_school_the_region_and_the_province(self) -> None:
        from app.core.pending import db as pending_db
        from app.core.pending import service

        result = service.create_batch(
            source_name="哈师大附中2022-2023学年高一10月月考试题+答案.pdf")
        con = sqlite3.connect(str(pending_db.pending_db_path()))
        try:
            row = con.execute("SELECT meta_json FROM batches WHERE batch_id = ?",
                              (result["batch_id"],)).fetchone()
        finally:
            con.close()
        meta = json.loads(row[0] or "{}")
        note = str(((meta.get("autofill") or {}).get("fields") or {})
                   .get("region", {}).get("note") or "")
        print("\n[建批次落库] school_ids =", meta.get("school_ids"),
              "region_id =", meta.get("region_id"))
        print("[建批次落库] region note =", note)
        self.assertEqual(meta.get("school_ids"), ["sch_81eb1b8216e"],
                         "建批次就把 dim_schools 180 落进 meta")
        self.assertEqual(meta.get("region_id"), 66, "地区按学校所在地定：哈尔滨 66")
        self.assertIn("（65）", note, "省级联动到黑龙江 65")

    def test_15_the_abbreviation_fallback_needs_the_same_tail(self) -> None:
        # 「哈师大附小」的尾巴是「小」，字典里没有这所小学：不许拿附属中学顶替。
        hit = autofill_school.school_hit("哈师大附小2023年3月月考", self.dicts["schools"])
        self.assertIsNone(hit)
        hit = autofill_school.school_hit("哈师大附中2023年3月月考", self.dicts["schools"])
        self.assertIsNotNone(hit)
        self.assertEqual(str(hit[0].get("name") or ""), "哈尔滨师范大学附属中学")


if __name__ == "__main__":
    unittest.main()
