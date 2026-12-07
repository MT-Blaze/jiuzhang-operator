"""「中国百强中学」种子入库：名单完整性、建库、幂等、检索四件事。

钉住 2026-12-07 的交付口径：

- 种子 seeds/schools_top100.toml 是 2023 第十届榜单 100 所，来源 URL 与抓取
  时间在 [meta]；省份 31 个，每条都有 name / short_name / province / city；
- 新库与重建库一次带上这批学校：出厂字典从 347 行变 436 行（347 + 89，11 所与
  基线重名 / 同校异写被 plan 筛掉）；
- 现成库走 school_top100.import_schools：第一次插 90 行，第二次 0 新增；
- 真实字典检索：hs 命中河北衡水中学、rdfz 精确命中人大附中。

运行：.venv/Scripts/python.exe -m unittest tests.test_bank_schools_top100
"""

from __future__ import annotations

import importlib
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from tests import bank_v2_support  # noqa: E402
from tests import editor_v2_support  # noqa: F401,E402  - 挂 editor 后端的旧路径别名
from app.core.pending.meta import school_catalog  # noqa: E402

BACKEND_PKG = "jzo_plugin_backend_test_org_jiuzhang_bank_engine.bank_engine"
BASELINE_SCHOOLS = 347
EXPECTED_SCHOOLS = 436


class Top100ImportTest(unittest.TestCase):
    """一套临时工作区 + 一支真插件引擎；按方法定义顺序跑（unittest 按名字排序）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls._saved = (settings.workspace_id, os.environ.get("JZO_DATA_DIR"),
                      os.environ.get("JZO_PLUGINS_DIR"))
        os.environ["JZO_DATA_DIR"] = cls.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(bank_v2_support.plugin_source_dir())
        settings.workspace_id = None
        cls.service = bank_v2_support.install()
        cls.top100 = importlib.import_module(BACKEND_PKG + ".school_top100")
        cls.db_path = bank_v2_support.engine_db_path()
        school_catalog.invalidate()

    @classmethod
    def tearDownClass(cls) -> None:
        bank_v2_support.uninstall()
        workspace_id, data_dir, plugins = cls._saved
        settings.workspace_id = workspace_id
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        cls.tmp.cleanup()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        self.addCleanup(conn.close)
        return conn

    @staticmethod
    def _count(conn: sqlite3.Connection) -> int:
        return int(conn.execute("SELECT COUNT(*) FROM dim_schools").fetchone()[0])

    # ---- 1. 名单本身 ----
    def test_01_seed_is_well_formed(self) -> None:
        rows = self.top100.load()
        self.assertEqual(len(rows), 100, "2023 第十届榜单实收 100 所")
        meta = self.top100.meta()
        self.assertEqual(str(meta["source_url"]), "https://ah.ifeng.com/c/8VpcZZBAYfQ")
        self.assertTrue(str(meta["fetched_at"]).strip(), "抓取时间必须留在 [meta]")
        self.assertEqual(int(meta["entries_in_source"]), 100)
        self.assertEqual(len({row.province for row in rows}), 31, "覆盖 31 个省级区划")
        for row in rows:
            self.assertTrue(row.name.strip() and row.province.strip() and row.city.strip(),
                            "每行都要 name / province / city：" + row.name)
        self.assertEqual(self.top100.TopSchool("x", "x", "北京", "北京").region_text, "北京")
        self.assertEqual(self.top100.TopSchool("x", "x", "吉林", "吉林").region_text, "吉林吉林",
                         "省名与市名同字时仍要写「省+市」，只有直辖市才收成一处")
        print("\n[榜单] 100 所 / 31 省 / 来源", meta["source_url"], meta["fetched_at"])

    # ---- 2. 新库与重建库 ----
    def test_02_fresh_build_carries_the_top100(self) -> None:
        conn = self._connect()
        self.assertEqual(self._count(conn), EXPECTED_SCHOOLS,
                         "建库种子 = 347 基线 + 89 所百强")
        row = conn.execute(
            "SELECT name, short_name, code, region, region_id, initials, pinyin, "
            "short_initials, short_pinyin FROM dim_schools "
            "WHERE name = ?", ("中国人民大学附属中学",),
        ).fetchone()
        self.assertIsNotNone(row, "人大附中要进新库")
        self.assertEqual(row[1], "人大附中")
        self.assertEqual(row[3], "北京")
        self.assertEqual(int(row[4]), 1, "北京是 level=1 的 1 号区划")
        self.assertEqual(row[7], "rdfz", "简称首字母由 pinyin_store 落库")
        self.assertTrue(row[5] and row[6] and row[8], "四列拼音都要有值")
        heng = conn.execute(
            "SELECT region, region_id, short_initials FROM dim_schools WHERE name = ?",
            ("河北衡水中学",),
        ).fetchone()
        self.assertEqual(heng[:2], ("河北衡水", 14), "衡水中学挂到河北衡水")
        self.assertTrue(str(heng[2]).startswith("hs"), "简称首字母以 hs 打头")
        print("\n[新库] 人大附中 =", row, "；衡水 =", heng)

    # ---- 3. 新库上再跑导入：0 新增 ----
    def test_03_import_on_a_fresh_build_is_a_noop(self) -> None:
        conn = self._connect()
        report = self.top100.import_schools(conn)
        conn.commit()
        self.assertEqual(report.inserted_count, 0, "新库已经带上了，二次导入 0 新增")
        self.assertEqual(report.skipped_count, 100, "100 条都因重名 / 同校异写跳过")
        self.assertEqual(self._count(conn), EXPECTED_SCHOOLS)
        print("\n[新库重跑]", report.lines()[0])

    # ---- 4. 真实字典检索（改动前先验，后面的用例会删行）----
    def test_04_real_dictionary_search_hits_hs_and_rdfz(self) -> None:
        with mock.patch.object(school_catalog, "pick_counts", return_value={}):
            pool = school_catalog.snapshot(force=True)["schools"]
            self.assertEqual(len(pool), EXPECTED_SCHOOLS, "检索池就是 436 行")
            hs = school_catalog.rank(pool, "hs", 10)
            rdfz = school_catalog.rank(pool, "rdfz", 10)
        hs_names = [str(row.get("full_name") or "") for row in hs]
        rdfz_names = [str(row.get("full_name") or "") for row in rdfz]
        self.assertIn("河北衡水中学", hs_names, "hs 要命中衡水中学")
        self.assertEqual(rdfz_names[0], "中国人民大学附属中学", "rdfz 精确命中人大附中")
        print("\n[检索] hs →", hs_names[:5])
        print("[检索] rdfz →", rdfz_names[:5])

    # ---- 5. 现成库（347 行）→ 导入 90 → 再跑 0 ----
    def test_05_import_backfills_an_existing_baseline_database(self) -> None:
        conn = self._connect()
        conn.execute("DELETE FROM dim_schools WHERE id > ?", (BASELINE_SCHOOLS,))
        conn.commit()
        self.assertEqual(self._count(conn), BASELINE_SCHOOLS, "先还原成 347 行的老库")

        first = self.top100.import_schools(conn)
        conn.commit()
        self.assertEqual(first.inserted_count, 89, "老库第一次补 89 行")
        self.assertEqual(first.skipped_count, 11, "11 条与基线重名 / 同校异写")
        self.assertEqual(self._count(conn), EXPECTED_SCHOOLS)

        second = self.top100.import_schools(conn)
        conn.commit()
        self.assertEqual(second.inserted_count, 0, "二次重跑幂等")
        self.assertEqual(second.skipped_count, 100)
        self.assertEqual(self._count(conn), EXPECTED_SCHOOLS)
        print("\n[老库导入] 第一次", first.lines()[0], "；第二次", second.lines()[0])
