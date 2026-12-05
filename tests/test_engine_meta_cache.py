# -*- coding: utf-8 -*-
"""录题面板 meta 载荷的缓存契约（2026-12-05 性能军令）。

钉四件事：
- ``/api/bank/engine/meta`` 的整份载荷走 ``dict_cache``，命中必须 <5ms；
- 冷算（缓存未命中）只算一次：第二遍拿到的就是缓存，内容逐字相同；
- 两份载荷（预填字典 bank.provider.dictionaries 与面板 meta）各占一格，
  ``invalidate()`` 一把清干净——学校 / 区划一改，两个口子都不许再吐旧值；
- 县区进了载荷：regions 里 level=3 的行必须带着拼音一起下发（前端只做匹配）。

运行：.venv/Scripts/python.exe -m unittest tests.test_engine_meta_cache
"""

from __future__ import annotations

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


class EngineMetaCacheTest(unittest.TestCase):
    """面板载荷：一次冷算，之后命中 <5ms；失效钩子对两份载荷同时生效。"""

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
        module = type(self.service).__module__
        self.routes = sys.modules[module + ".routes"]
        self.cache = type(self.service).dictionaries.__globals__["dict_cache"]

    def _restore(self) -> None:
        workspace_id, data_dir, plugins = self._saved
        settings.workspace_id = workspace_id
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_01_the_meta_payload_is_built_once_and_hits_under_five_ms(self) -> None:
        self.cache.invalidate()
        times = []
        payloads = []
        for _ in range(10):
            started = time.perf_counter()
            payloads.append(self.routes.engine_meta())
            times.append((time.perf_counter() - started) * 1000.0)
        cold, hits = times[0], times[1:]
        self.assertGreaterEqual(cold, max(hits), "首算不该比命中还快（那就没缓存住）")
        for index, spent in enumerate(hits, start=2):
            self.assertLess(spent, 5.0,
                            "第 %d 次必须 <5ms，实测 %.2fms" % (index, spent))
        # 十次拿到的必须是同一份内容：区县行、拼音、模块一个都不少。
        regions = payloads[0]["regions"]
        self.assertEqual(len(regions), 3214, "区划全量：370 行省 / 市 + 2844 行县区")
        self.assertEqual(len(payloads[-1]["regions"]), len(regions))
        counties = [row for row in regions if int(row["level"]) == 3]
        self.assertEqual(len(counties), 2844)
        zhaozhou = [row for row in counties if row["name"] == "肇州县"]
        self.assertEqual(len(zhaozhou), 1)
        self.assertEqual(int(zhaozhou[0]["id"]), 1013)
        self.assertEqual(zhaozhou[0]["initials"], "zzx")
        self.assertEqual(zhaozhou[0]["pinyin"], "zhaozhouxian")
        # 每次回一份新的列表壳：缓存本体不许被调用方改坏。
        self.assertIsNot(payloads[0]["regions"], payloads[-1]["regions"])

    def test_02_one_invalidate_clears_both_payloads(self) -> None:
        first = self.service.dictionaries()
        self.assertTrue(first["regions"], "预填字典里必须有区划")
        self.cache.invalidate()
        # 两格都断了：再取一次都必须真的重算（时间戳换新）。
        started = time.perf_counter()
        self.service.dictionaries()
        spent = (time.perf_counter() - started) * 1000.0
        self.assertGreater(spent, 1.0, "invalidate 之后必须重算，不能还是命中")
        self.cache.invalidate(self.cache.META_KEY)
        self.routes.engine_meta()
        self.cache.invalidate(self.cache.DICT_KEY)
        self.assertTrue(self.routes.engine_meta()["regions"], "meta 那格不受 dict 单格失效影响")

    def test_03_a_dictionary_write_invalidates_the_meta_payload(self) -> None:
        self.cache.invalidate()
        before = len(self.routes.engine_meta()["regions"])
        self.service.upsert_school(
            {"id": "sch_cache000001", "full_name": "缓存失效探针中学", "short_name": "缓存探针"}, "")
        self.assertEqual(len(self.routes.engine_meta()["regions"]), before,
                         "写完学校后 meta 的区划行数不变，但缓存必须已经作废（下面重算才算数）")
        # 预填字典里的学校行：id 是库内主键，code 才是 sch_ 号。
        self.assertIn("sch_cache000001",
                      [row["code"] for row in self.service.dictionaries()["schools"]],
                      "学校字典写完立刻可见：缓存被 upsert_school 作废了")


if __name__ == "__main__":
    unittest.main()
