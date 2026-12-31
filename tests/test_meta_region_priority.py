"""参考地区的优先级（2026-12-06 定稿）：建批预填时 学校 > 文件名，手填值永不被覆盖。

现场：B-002「大庆铁人2022-2023学年度高一上学期第一次月考试题+答案」建批时
region_id=71（大庆）是对的，21:11:16 被另一个客户端用上一批的 44（抚顺）PATCH 覆盖，
mark_manual 按「值变了」记成 source=manual，从此锁死。根因在前端（切批时上一批排队的
自动同步写到了新批，修在 dist/ui_std_name.js 的 metaBatchId 守卫），数据那半边由
tests/meta_region_refresh.py 一次性修回。本模块钉六条：

1. 文件名里有学校 → 地区 = 学校所在地（region_id=71、省级联动 65），source=school；
2. 校名俗写（「大庆铁人」省掉「中学」）也认得出同一所学校，落同一个 71；
3. 文件名里没有学校 → 地区照旧按地名认，source=filename；
4. 老师手改过地区 → 再预填也不许覆盖（manual 优先，这条不许动）；
5. region 文本与 region_id 永远同一行（反查得到「大庆」，note 里写着父级 65）；
6. 跨批污染的那一批 → 一次性修复脚本把它改回 71 / source=school，干净的批次不动。

运行：``.venv/Scripts/python.exe -m unittest tests.test_meta_region_priority``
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from tests import bank_v2_support  # noqa: E402
from tests import editor_v2_support  # noqa: F401,E402  - 挂 editor 后端的旧路径别名

from app.core.pending import service  # noqa: E402
from app.core.pending.meta import autofill_store  # noqa: E402

# 引擎字典里实打实的主键：地区 71 大庆 / 65 黑龙江 / 66 哈尔滨 / 44 抚顺。
SCHOOL_FILE = "大庆铁人2022-2023学年度高一上学期第一次月考试题+答案.pdf"
SCHOOL_FILE_FULL = "大庆铁人中学2022-2023学年度高一上学期第一次月考试题+答案.pdf"
SCHOOL_CODE = "sch_7c93522a999"   # dim_schools 171 大庆铁人中学
SCHOOL_REGION = 71                # 大庆
SCHOOL_PROVINCE = 65              # 黑龙江（大庆的父级）
HARBIN = 66
FUSHUN = 44                       # 现场被跨批污染、锁死的那一格


class _RegionCase(unittest.TestCase):
    """临时工作区 + 真插件引擎：地区查的是真字典，不 mock 任何 ID。"""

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
        autofill_store._DICT_DATA = None
        autofill_store._DICT_AT = 0.0
        self._warm_dict_snapshot()

    def _warm_dict_snapshot(self) -> None:
        """先取一次把 60 秒字典快照捂热：冷启动那 200–300ms 会被判降级（产品预算不改）。"""
        found = autofill_store._fetch_dicts()
        if found is not None:
            autofill_store._DICT_DATA = found
            autofill_store._DICT_AT = time.monotonic()

    def _restore(self) -> None:
        workspace_id, data_dir, plugins = self._saved
        settings.workspace_id = workspace_id
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    # ---------- 库读写小工具 ----------

    def _db_path(self) -> str:
        from app.core.pending import db as pending_db

        return str(pending_db.pending_db_path())

    def _meta(self, batch_id: str) -> dict:
        con = sqlite3.connect(self._db_path())
        try:
            row = con.execute(
                "SELECT meta_json FROM batches WHERE batch_id = ?", (batch_id,)
            ).fetchone()
        finally:
            con.close()
        return json.loads(row[0] or "{}")

    def _write_meta(self, batch_id: str, meta: dict) -> None:
        from jzo_plugin_sdk import wire

        con = sqlite3.connect(self._db_path())
        try:
            con.execute(
                "UPDATE batches SET meta_json = ? WHERE batch_id = ?",
                (wire.dumps(meta, ensure_ascii=False, separators=(",", ":")), batch_id),
            )
            con.commit()
        finally:
            con.close()

    def _region_trace(self, meta: dict) -> dict:
        return ((meta.get("autofill") or {}).get("fields") or {}).get("region") or {}

    def _hydrated_region(self, meta: dict) -> str:
        return str(autofill_store.hydrate_names(meta).get("region") or "")


class SchoolRegionPriorityTest(_RegionCase):
    """① 文件名有学校 → 地区按学校；② 没有学校 → 地区按文件名。"""

    def test_01_the_school_region_comes_with_source_school(self) -> None:
        result = service.create_batch(source_name=SCHOOL_FILE_FULL)
        meta = self._meta(result["batch_id"])
        trace = self._region_trace(meta)
        print("[学校全称] region_id =", meta.get("region_id"), "trace =", trace)
        self.assertEqual(meta.get("school_ids"), [SCHOOL_CODE], "学校照旧落 sch_ 号")
        self.assertEqual(meta.get("region_id"), SCHOOL_REGION, "地区 = 学校所在地大庆 71")
        self.assertEqual(trace.get("source"), "school", "来源必须标 school，不是 filename")
        self.assertEqual(trace.get("id"), SCHOOL_REGION)
        self.assertIn("来自学校 大庆铁人中学 的所在地", str(trace.get("note") or ""))
        self.assertIn("（" + str(SCHOOL_PROVINCE) + "）", str(trace.get("note") or ""),
                      "note 里写清省级联动到黑龙江 65")
        self.assertNotIn("region", meta, "名称不进库，只有主键")

    def test_02_the_shorthand_school_name_lands_on_the_same_school(self) -> None:
        """验收 #2 的原样一例：文件名只写「大庆铁人」（省掉了「中学」）。"""
        result = service.create_batch(source_name=SCHOOL_FILE)
        meta = self._meta(result["batch_id"])
        trace = self._region_trace(meta)
        print("[校名俗写] school_ids =", meta.get("school_ids"),
              "region_id =", meta.get("region_id"), "trace =", trace)
        self.assertEqual(meta.get("school_ids"), [SCHOOL_CODE], "俗写认得出同一所学校")
        self.assertEqual(meta.get("region_id"), SCHOOL_REGION)
        self.assertEqual(trace.get("source"), "school")
        self.assertEqual(self._hydrated_region(meta), "大庆",
                         "region 文本与 region_id 同一行（反查得到大庆）")

    def test_03_without_a_school_the_file_name_region_still_wins(self) -> None:
        """反例 1：文件名里没有学校名 → 仍走文件名地区，source=filename。"""
        result = service.create_batch(source_name="哈尔滨市2024届高三第一次模拟考试.pdf")
        meta = self._meta(result["batch_id"])
        trace = self._region_trace(meta)
        print("[无学校] region_id =", meta.get("region_id"), "trace =", trace)
        self.assertEqual(meta.get("school_ids"), [], "没有学校线索就不认学校")
        self.assertEqual(meta.get("region_id"), HARBIN, "地区照旧按文件名里的地名认")
        self.assertEqual(trace.get("source"), "filename")

    def test_04_an_unknown_place_name_stays_empty(self) -> None:
        result = service.create_batch(source_name="XX市2024届高三第一次模拟考试.pdf")
        meta = self._meta(result["batch_id"])
        self.assertNotIn("region_id", meta, "认不出的地名留空，绝不瞎填")
        self.assertEqual(meta.get("school_ids"), [])


class ManualIsUntouchableTest(_RegionCase):
    """反例 2：老师手改过的地区，任何自动预填都不许覆盖（这条保护不许动）。"""

    def test_01_a_teacher_edit_survives_a_later_prefill(self) -> None:
        result = service.create_batch(source_name=SCHOOL_FILE)
        batch_id = result["batch_id"]
        self.assertEqual(self._meta(batch_id).get("region_id"), SCHOOL_REGION)
        # 2026-12-27：选了学校实体时地区以学校所在地为准；先明确清空学校主体，
        # 验证没有学校约束时老师手改的地区仍永不被自动预填覆盖。
        service.set_batch_meta(batch_id, {"body": "", "school_ids": [], "school_id": "",
                                          "cleared_fields": ["body"]})
        service.set_batch_meta(batch_id, {"region": "哈尔滨", "region_id": HARBIN})
        self.assertEqual(self._meta(batch_id).get("region_id"), HARBIN)
        autofill_store.prefill_batch(batch_id, SCHOOL_FILE, force=True)
        meta = self._meta(batch_id)
        trace = self._region_trace(meta)
        print("[手改后重跑] region_id =", meta.get("region_id"), "trace =", trace)
        self.assertEqual(meta.get("region_id"), HARBIN, "老师选的地区一个字都不许改")
        self.assertEqual(trace.get("source"), "manual")
        self.assertIn("region", meta.get("autofill", {}).get("kept") or [])


class RepairScriptTest(_RegionCase):
    """验收 #5：已有批次（含被污染的那批）用一次性脚本修回学校所在地。"""

    def _pollute(self, batch_id: str, region_id: int = FUSHUN) -> None:
        """把这一批改回现场那个形状：地区被上一批的值覆盖并锁成 manual。"""
        meta = self._meta(batch_id)
        meta["region_id"] = region_id
        meta["region"] = "抚顺"
        fields = dict((meta.get("autofill") or {}).get("fields") or {})
        fields["region"] = {"source": "manual", "id": region_id, "id_source": "",
                            "conflict": "", "note": ""}
        meta["autofill"] = {**(meta.get("autofill") or {}), "fields": fields,
                            "applied": [], "kept": []}
        self._write_meta(batch_id, meta)

    def test_01_the_script_repairs_a_polluted_batch(self) -> None:
        from tests.meta_region_refresh import repair_batch

        result = service.create_batch(source_name=SCHOOL_FILE)
        batch_id = result["batch_id"]
        self._pollute(batch_id)
        report = repair_batch(batch_id, apply=True)
        fixed = self._meta(batch_id)
        print("[修复脚本] before =", report["current_region"], "/", report["current_source"],
              "→ after =", report.get("after"))
        self.assertTrue(report["polluted"], "先认得出这是跨批污染")
        self.assertTrue(report["written"])
        self.assertEqual(fixed.get("region_id"), SCHOOL_REGION)
        self.assertEqual(fixed.get("region"), "大庆", "region 文本与 region_id 同一行")
        self.assertEqual(self._region_trace(fixed).get("source"), "school")
        self.assertEqual(self._hydrated_region(fixed), "大庆")

    def test_02_a_clean_batch_is_left_alone(self) -> None:
        from tests.meta_region_refresh import repair_batch

        result = service.create_batch(source_name=SCHOOL_FILE)
        batch_id = result["batch_id"]
        report = repair_batch(batch_id, apply=True)
        self.assertFalse(report["polluted"], "地区本来就对，不动")
        self.assertFalse(report["written"])
        self.assertEqual(self._meta(batch_id).get("region_id"), SCHOOL_REGION)

    def test_03_a_batch_without_a_school_is_left_alone(self) -> None:
        from tests.meta_region_refresh import repair_batch

        result = service.create_batch(source_name="哈尔滨市2024届高三第一次模拟考试.pdf")
        batch_id = result["batch_id"]
        self._pollute(batch_id)
        report = repair_batch(batch_id, apply=True)
        self.assertFalse(report["polluted"], "认不出学校就没有对照物，不许猜")
        self.assertEqual(self._meta(batch_id).get("region_id"), FUSHUN, "老师/历史的原值不动")


if __name__ == "__main__":
    unittest.main()
