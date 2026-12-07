# -*- coding: utf-8 -*-
"""拼音落库的读取侧契约：载荷直接取库里的列，运行时零计算。

判定五件事：
1. 把 pypinyin 掐掉（模块里的 lazy_pinyin 置 None）之后，区划与学校的拼音仍然全在
   —— 证明读侧真的没有现算；考试类型仍走现算，此时为空，反证掐的正是同一条路；
2. 缓存未命中的冷算只花「读库 + 拼载荷」：实测远低于「把同样多的名字现算一遍」；
3. /api/bank/engine/meta 与 bank.provider.dictionaries 两个出口都吃同一套列；
4. 抽查 10 条区划拼音（黑龙江→hlj、大庆→dq、肇州县→zzx……）；
5. 建校 / 改简称之后，载荷里的四个拼音字段立刻跟着新名字走。

运行：.venv/Scripts/python.exe -m unittest tests.test_pinyin_columns
"""

from __future__ import annotations

import importlib
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from tests import bank_v2_support  # noqa: E402

SAMPLES = (
    ("黑龙江", "hlj", "heilongjiang"),
    ("大庆", "dq", "daqing"),
    ("肇州县", "zzx", "zhaozhouxian"),
    ("重庆", "cq", "chongqing"),
    ("哈尔滨", "heb", "haerbin"),
    ("北京", "bj", "beijing"),
    ("内蒙古", "nmg", "neimenggu"),
    ("让胡路区", "rhlq", "ranghuluqu"),
    ("浦东新区", "pdxq", "pudongxinqu"),
    ("东莞", "dg", "dongguan"),
)


class PinyinColumnsTest(unittest.TestCase):
    """真引擎载荷：读列不算，冷算只花读库的钱。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (settings.workspace_id, os.environ.get("JZO_DATA_DIR"),
                       os.environ.get("JZO_PLUGINS_DIR"))
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(bank_v2_support.plugin_source_dir())
        settings.workspace_id = None
        self.addCleanup(self._restore)
        self.service = bank_v2_support.install()
        self.addCleanup(bank_v2_support.uninstall)
        self.globals = type(self.service).dictionaries.__globals__
        self.cache = self.globals["dict_cache"]
        self.service_module = self.globals["service"] if "service" in self.globals else None
        module = type(self.service).__module__
        self.routes = sys.modules[module + ".routes"]
        self.pinyin = importlib.import_module(
            self.globals["dict_pinyin"].__package__ + ".pinyin")

    def _restore(self) -> None:
        workspace_id, data_dir, plugins = self._saved
        settings.workspace_id = workspace_id
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    # ---- 1. 读列不算 ----
    def test_01_pinyin_survives_after_pypinyin_is_gone(self) -> None:
        original = self.pinyin.lazy_pinyin
        self.addCleanup(setattr, self.pinyin, "lazy_pinyin", original)
        self.pinyin.lazy_pinyin = None
        self.cache.invalidate()
        payload = self.service.dictionaries()
        self.assertEqual(len(payload["regions"]), 3214)
        self.assertEqual(len(payload["schools"]), 436, "347 基线 + 89 所百强中学")
        for row in payload["regions"]:
            self.assertTrue(row["initials"] and row["pinyin"],
                            "区划拼音必须来自库里的列：" + str(row.get("name")))
        for row in payload["schools"]:
            for key in ("initials", "pinyin", "short_initials", "short_pinyin"):
                self.assertTrue(row[key], "学校拼音必须来自库里的列：" + str(row.get("name")))
        # 反证：考试类型 / 层级仍旧现算，pypinyin 一去它们就只能是空串。
        self.assertTrue(payload["exam_types"])
        self.assertEqual({row["initials"] for row in payload["exam_types"]}, {""})
        # meta 那条口子同样读列。
        self.cache.invalidate()
        meta = self.routes.engine_meta()
        for row in meta["regions"]:
            self.assertTrue(row["initials"] and row["pinyin"])

    # ---- 2. 冷算成本 ----
    def test_02_cold_build_costs_less_than_recomputing_the_spellings(self) -> None:
        self.cache.invalidate()
        started = time.perf_counter()
        payload = self.service.dictionaries()
        cold_ms = (time.perf_counter() - started) * 1000.0
        names = [row["name"] for row in payload["regions"]]
        names += [row["name"] for row in payload["schools"]]
        names += [row["short_name"] for row in payload["schools"]]
        started = time.perf_counter()
        for name in names:
            self.pinyin.pinyin_pair(name)
        compute_ms = (time.perf_counter() - started) * 1000.0
        # 2026-12-07：学校字典从 347 行涨到 436 行（+89 所百强中学），
        # 预算按载荷比例从 100ms 放到 130ms（100 × 436/347 ≈ 126，留一点抖动余量）。
        self.assertLess(cold_ms, 130.0,
                        "冷算必须留在 130ms 以内，实测 %.1fms" % cold_ms)
        self.assertLess(cold_ms, compute_ms / 2.0,
                        "冷算 %.1fms 必须远低于现算 %.1fms" % (cold_ms, compute_ms))

    # ---- 3. 抽查 ----
    def test_03_ten_region_samples_match_the_acceptance_words(self) -> None:
        payload = self.service.dictionaries()
        regions = {str(row["name"]): row for row in payload["regions"]}
        for name, initials, full in SAMPLES:
            with self.subTest(name=name):
                self.assertIn(name, regions)
                self.assertEqual(regions[name]["initials"], initials)
                self.assertEqual(regions[name]["pinyin"], full)
        schools = {str(row["short_name"]): row for row in payload["schools"]}
        self.assertEqual(schools["哈三中"]["short_initials"], "hsz")
        self.assertEqual(schools["哈三中"]["short_pinyin"], "hasanzhong")

    # ---- 4. 写入后立刻可见 ----
    def test_04_new_school_and_rename_reach_the_payload(self) -> None:
        self.cache.invalidate()
        self.service.upsert_school(
            {"id": "sch_pinyin0100", "full_name": "拼音探针中学", "short_name": "拼中"}, "")
        schools = {str(row["code"]): row for row in self.service.dictionaries()["schools"]}
        self.assertIn("sch_pinyin0100", schools)
        row = schools["sch_pinyin0100"]
        self.assertEqual(
            (row["initials"], row["pinyin"], row["short_initials"], row["short_pinyin"]),
            ("pytzzx", "pinyintanzhenzhongxue", "pz", "pinzhong"),
        )
        # 改简称：字典控制台那条路，四个字段里简称两个要跟着变。
        engine_service = self.globals["engine_service"]
        engine_service.console_update("dim_schools", int(row["id"]),
                                     {"short_name": "拼音二中"})
        self.cache.invalidate()
        renamed = {str(item["code"]): item for item in self.service.dictionaries()["schools"]}
        self.assertEqual(renamed["sch_pinyin0100"]["short_initials"], "pyez")
        self.assertEqual(renamed["sch_pinyin0100"]["short_pinyin"], "pinyinerzhong")
        self.assertEqual(renamed["sch_pinyin0100"]["pinyin"], "pinyintanzhenzhongxue",
                         "全称没改，全拼不该动")


if __name__ == "__main__":
    unittest.main()
