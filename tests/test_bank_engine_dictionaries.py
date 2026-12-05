"""引擎字典只读口：``bank.provider.dictionaries()`` —— 录题端预填批次元数据「按名字换 ID」的唯一来源。

钉四条：
- 六类字典（年级 / 学科 / 考试类型 / 考试层级 / 地区 / 学校）从真引擎读出来都非空；
- 每类字段齐全（id/name 必备；地区带 level/parent_id；年级带 stage；学科带 code；
  学校带 short_name/region_id）；
- ``dict_exam_levels`` 是钉死的 7 条；
- 引擎取不到字典时回空结构而不是抛异常（预填不许把上传带崩）。

运行：`.venv/Scripts/python.exe -m unittest tests.test_bank_engine_dictionaries`
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from app.core.plugins.backend import client as backend_client  # noqa: E402
from tests import bank_v2_support  # noqa: E402

FIVE_KEYS = ("grades", "subjects", "exam_types", "exam_levels", "regions")
# 2026-12-05：学校字典（dim_schools）也进这份快照——预填要按全称/简称认学校，
# 再把学校的 region_id 当参考地区。六类之外什么都不许顺手加。
SIX_KEYS = FIVE_KEYS + ("schools",)


class _EngineDictCase(unittest.TestCase):
    """一套临时工作区 + 一支真插件引擎；每条用例结束清掉登记能力。"""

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

    def _restore(self) -> None:
        workspace_id, data_dir, plugins = self._saved
        settings.workspace_id = workspace_id
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class DictionariesTest(_EngineDictCase):
    def test_01_six_dictionaries_are_populated_with_full_fields(self) -> None:
        found = self.service.dictionaries()
        self.assertEqual(sorted(found), sorted(SIX_KEYS),
                         "只覆盖这六类字典（含学校），不顺手加别的")
        for key in SIX_KEYS:
            self.assertTrue(found[key], key + " 要有真实字典行（空字典等于没查）")

        for row in found["grades"]:
            self.assertGreater(int(row["id"]), 0, "年级主键是正整数")
            self.assertTrue(str(row["name"]).strip(), "年级要有名字")
            self.assertIn("code", row)
            self.assertIn("stage", row)

        for row in found["subjects"]:
            self.assertGreater(int(row["id"]), 0)
            self.assertTrue(str(row["name"]).strip())
            self.assertTrue(str(row["code"]).strip(), "学科要有编码")

        for row in found["exam_types"]:
            self.assertGreater(int(row["id"]), 0)
            self.assertTrue(str(row["name"]).strip())

        for row in found["regions"]:
            self.assertGreater(int(row["id"]), 0)
            self.assertTrue(str(row["name"]).strip())
            self.assertIn("level", row, "地区级联要等级")
            self.assertIn("parent_id", row, "地区级联要父级")
            # v22：地区字典是 0 宏观 / 1 省 / 2 地级市 / 3 县级四档。
            self.assertIn(int(row["level"]), (0, 1, 2, 3))

        for row in found["schools"]:
            self.assertGreater(int(row["id"]), 0, "学校主键是正整数")
            self.assertTrue(str(row["name"]).strip(), "学校要有全称")
            self.assertTrue(str(row["code"]).strip(), "学校要有 sch_ 编码")
            self.assertTrue(str(row["code"]).startswith("sch_"),
                            "学校编码就是工作区字典里那个 sch_ 号")
            self.assertIn("short_name", row, "预填要按简称认学校")
            self.assertIn("region_id", row, "学校要带出所在的市级区划")

    def test_01b_the_seeded_ha_san_zhong_is_reachable(self) -> None:
        """预填要的那一所：哈三中（全称/简称/地区三样都得对得上）。"""
        schools = self.service.dictionaries()["schools"]
        self.assertGreaterEqual(len(schools), 300, "出厂学校字典是 347 行级别，别取成半截")
        hit = [row for row in schools if str(row["short_name"]) == "哈三中"]
        self.assertEqual(len(hit), 1, "简称唯一：哈三中只能有一所")
        school = hit[0]
        self.assertEqual(int(school["id"]), 258, "种子里的哈三中是 258 号")
        self.assertEqual(str(school["name"]), "哈尔滨市第三中学校", "全称要能对上")
        self.assertEqual(int(school["region_id"]), 66, "哈三中在哈尔滨（dim_regions 66 号）")

    def test_02_exam_levels_is_the_seeded_seven(self) -> None:
        levels = self.service.dictionaries()["exam_levels"]
        self.assertEqual(len(levels), 7, "dict_exam_levels 是钉死的 7 条")
        names = [str(row["name"]) for row in levels]
        self.assertEqual(
            names,
            ["全国统考", "省级联考", "省内统考", "市级联考",
             "市级统考", "区县统考", "学校统考"],
            "7 条层级名称与 2026-12-05 老师改的口径逐字一致（id 1-7 不动）",
        )
        self.assertEqual(len(set(names)), 7, "七条层级不许重名")

    def test_03_capability_call_returns_the_same_snapshot(self) -> None:
        direct = self.service.dictionaries()
        via_capability = backend_client.call("bank.provider", "dictionaries")
        for key in SIX_KEYS:
            self.assertEqual(len(via_capability[key]), len(direct[key]), key)

    def test_04_engine_failure_returns_empty_not_raise(self) -> None:
        # 载荷有 60 秒缓存：先作废（启动时预热过），否则读到的是上一份好数据。
        # 「引擎坏了不许把上传带崩」这条判据只在冷缓存这一路成立。
        type(self.service).dictionaries.__globals__["dict_cache"].invalidate()
        engine_module = type(self.service).dictionaries.__globals__["engine_service"]
        original = engine_module.dictionaries

        def _boom(**_kwargs: object) -> object:
            raise RuntimeError("引擎还没建库")

        engine_module.dictionaries = _boom
        self.addCleanup(setattr, engine_module, "dictionaries", original)
        found = self.service.dictionaries()
        for key in SIX_KEYS:
            self.assertEqual(found[key], [], key + " 取不到时给空数组，绝不抛异常")


if __name__ == "__main__":
    unittest.main()
