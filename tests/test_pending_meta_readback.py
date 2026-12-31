"""批次公共元数据的**读回**链路：库里只存主键，读出来必须有名字。

2026-12-06 事故复盘（面板「读回不反查名称」）：
写库只存 region_id / grade_id / subject_id / exam_type_id / exam_level_id →
读回时不反查名字 → 前端把空名当成「值没了」→ 清空字段 → 一保存就被封成
source=manual（id=null）→ 预填永久失效。本模块钉五条：

1. 批次卡片（GET /api/pending/batches 的同一份数据）里的 meta 带五个字典字段的
   **名字**，与 set_meta 的回执同一口径；
2. 空值不封 manual：首帧把名字写成空回传，不许把整批字段锁成 source=manual；
3. 被污染过的留痕（source=manual、id=null）放开后，force 预填能按当前字典重算回来
   （region_id=56 长春 / exam_type_id=6 月考 / exam_level_id=7 学校统考）；
4. 真正手填的非空字段照旧不许被自动值覆盖；
5. 手填留痕带上字典主键：以后「手填但没主键」才认得出是污染。

运行：`.venv/Scripts/python.exe -m unittest tests.test_pending_meta_readback`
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

NAME = "长春市实验中学2022-2023学年高一10月月考数学.pdf"
FIVE = ("region", "grade", "exam_type", "exam_level")
ID_KEYS = {"region": "region_id", "grade": "grade_id",
           "exam_type": "exam_type_id", "exam_level": "exam_level_id"}


class ReadbackCase(unittest.TestCase):
    """临时工作区 + 真插件引擎：读回查的是真字典，不 mock 任何 ID。"""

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
        # 字典快照的 100ms 软预算在测试里等不到 370 区划 + 347 学校的拼音计算：
        # 与 test_pending_meta_autofill 同一口径，先把快照捂热（不改产品预算）。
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

    def _card_meta(self, batch_id: str) -> dict:
        """GET /api/pending/batches 的同一份数据（batch_list 就是它的实现）。"""
        for card in service.batch_list()["batches"]:
            if card["batch_id"] == batch_id:
                return card["meta"]
        self.fail("批次卡片里没有 " + batch_id)

    # ---------- 1. 读回必须带名字 ----------

    def test_01_batch_cards_hydrate_the_five_dictionary_names(self) -> None:
        result = service.create_batch(source_name=NAME)
        batch_id = result["batch_id"]
        raw = self._meta(batch_id)
        for name in FIVE:
            self.assertNotIn(name, raw, "名称不进库，只存主键：" + name)
        meta = self._card_meta(batch_id)
        self.assertEqual(meta["region_id"], 56, "长春是 dim_regions 的 56 号")
        self.assertEqual(meta["region"], "长春", "读回必须按主键反查名字")
        self.assertEqual(meta["grade_id"], 10)
        self.assertEqual(meta["grade"], "高一")
        self.assertNotIn("subject_id", meta, "学科不再写入批次公共元数据")
        self.assertNotIn("subject", meta, "学科不再写入批次公共元数据")
        self.assertEqual(meta["exam_type_id"], 6, "月考是 dict_exam_types 的 6 号")
        self.assertEqual(meta["exam_type"], "月考")
        self.assertEqual(meta["exam_level_id"], 7, "学校统考是 dict_exam_levels 的 7 号")
        self.assertEqual(meta["exam_level"], "学校统考")

    # ---------- 2. 空值不封 manual ----------

    def test_02_an_empty_first_frame_does_not_lock_the_batch(self) -> None:
        """模拟前端首帧：五个字段空名 + 空主键回传，不许被封成 manual。"""
        result = service.create_batch(source_name=NAME)
        batch_id = result["batch_id"]
        payload = {name: "" for name in FIVE}
        payload.update({ID_KEYS[name]: "" for name in FIVE})
        service.set_batch_meta(batch_id, payload)
        meta = self._meta(batch_id)
        fields = meta["autofill"]["fields"]
        for name in FIVE:
            record = fields.get(name) or {}
            self.assertNotEqual(record.get("source"), "manual",
                                name + " 是空值回传，不是老师手填，不许封 manual")
        # 没被封死：按当前字典 force 重算一遍，五个字段都能回填。
        report = autofill_store.prefill_batch(batch_id, NAME, force=True)
        self.assertTrue(report["applied"])
        card = self._card_meta(batch_id)
        self.assertEqual(card["region_id"], 56)
        self.assertEqual(card["region"], "长春")
        self.assertEqual(card["exam_type_id"], 6)
        self.assertEqual(card["exam_type"], "月考")
        self.assertEqual(card["exam_level_id"], 7)

    # ---------- 3. 被污染的数据能修回来 ----------

    def test_03_poisoned_traces_are_released_and_prefill_restores_ids(self) -> None:
        """事故现场原样复刻：五个字段 source=manual / id=null，主键被抹平。"""
        result = service.create_batch(source_name=NAME)
        batch_id = result["batch_id"]
        meta = self._meta(batch_id)
        fields = meta.setdefault("autofill", {}).setdefault("fields", {})
        for name in FIVE:
            meta[ID_KEYS[name]] = None
            fields[name] = {"source": "manual", "id": None, "id_source": "",
                            "conflict": "", "note": ""}
        self._write_meta(batch_id, meta)

        repaired, released = autofill_store.release_poisoned_manual(meta)
        self.assertEqual(sorted(released), sorted(FIVE), "五类字典字段的污染留痕都要放开")
        self._write_meta(batch_id, repaired)

        report = autofill_store.prefill_batch(batch_id, NAME, force=True)
        self.assertTrue(report["applied"])
        raw = self._meta(batch_id)
        self.assertEqual(raw["region_id"], 56, "region_id 要按当前字典重算回来")
        self.assertEqual(raw["exam_type_id"], 6)
        self.assertEqual(raw["exam_level_id"], 7)
        self.assertEqual(raw["grade_id"], 10)
        self.assertNotIn("subject_id", raw, "学科不再写入批次公共元数据")
        for name in FIVE:
            record = raw["autofill"]["fields"].get(name) or {}
            self.assertNotEqual(record.get("source"), "manual", name + " 的 source 不再是 manual")
            # 地区多一档（2026-12-06 定稿）：校名命中时地区取学校所在地，来源标 school。
            self.assertEqual(record.get("source"), "school" if name == "region" else "filename")
        card = self._card_meta(batch_id)
        self.assertEqual(card["region"], "长春")
        self.assertEqual(card["exam_type"], "月考")
        self.assertEqual(card["exam_level"], "学校统考")
        self.assertEqual(card["grade"], "高一")
        self.assertNotIn("subject", card)
        self.assertNotIn("subject_id", card)

    # ---------- 4. 真手填照旧不许被覆盖 ----------

    def test_04_a_real_manual_value_is_still_never_overwritten(self) -> None:
        result = service.create_batch(source_name=NAME)
        batch_id = result["batch_id"]
        # 2026-12-27：选了学校实体的批次地区跟学校所在地走；先明确清空学校主体，
        # 验证无学校时老师手填地区仍永不被自动预填覆盖。
        service.set_batch_meta(batch_id, {"body": "", "school_ids": [], "school_id": "",
                                          "cleared_fields": ["body"]})
        service.set_batch_meta(batch_id, {"region": "哈尔滨", "region_id": 66})
        meta = self._meta(batch_id)
        record = meta["autofill"]["fields"]["region"]
        self.assertEqual(record["source"], "manual")
        self.assertEqual(record["id"], 66, "手填留痕要带字典主键")
        autofill_store.prefill_batch(batch_id, NAME, force=True)
        after = self._meta(batch_id)
        self.assertEqual(after["region_id"], 66, "老师手选的地区永不被自动值覆盖")
        self.assertEqual(after["autofill"]["fields"]["region"]["source"], "manual")
        self.assertEqual(self._card_meta(batch_id)["region"], "哈尔滨")

    # ---------- 5. 修复只认「手填但没主键」 ----------

    def test_05_release_keeps_real_manual_traces_and_other_fields(self) -> None:
        meta = {
            "region_id": 66,
            "autofill": {"fields": {
                "region": {"source": "manual", "id": 66},
                "grade": {"source": "manual", "id": None},
                "year": {"source": "manual", "id": None},
                "school_ids": {"source": "manual", "id": None},
            }},
        }
        repaired, released = autofill_store.release_poisoned_manual(meta)
        self.assertEqual(released, ["grade"], "只有「手填且没主键」的字段放开")
        self.assertIn("region", repaired["autofill"]["fields"], "带主键的手填留痕保留")
        self.assertIn("year", repaired["autofill"]["fields"], "非这五类字段一律不碰")
        self.assertIn("school_ids", repaired["autofill"]["fields"])
        untouched, none_released = autofill_store.release_poisoned_manual({"year": 2024})
        self.assertEqual(none_released, [])
        self.assertEqual(untouched, {"year": 2024})


if __name__ == "__main__":
    unittest.main()
