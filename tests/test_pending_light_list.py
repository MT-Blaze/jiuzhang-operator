# -*- coding: utf-8 -*-
"""批次列表/进度轻量口径契约。

钉住：
1. ``GET /api/pending/batches?light=1`` 只回列表摘要：不带整份 ``meta``
   （只留预填降级判据）与整段 route（不带 markdown_questions / progress /
   failures 的 info·warn 流水）；``source_backup`` 仍保留给「重新识别」按钮判据；
2. ``?batch_id=B-001`` 只回该批完整卡片（辅助栏按批取 meta）；
3. ``GET /api/pending/progress`` 不带 ids 时只回活动批次 + ``done_ids``；
4. 带上 ids（≤40）时保持原轻卡片口径（含 meta_sync）。

运行：``.venv/Scripts/python.exe -m unittest tests.test_pending_light_list``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from app.core.pending import db as pending_db  # noqa: E402
from app.core.pending import service  # noqa: E402

PLUGIN_SOURCE_DIR = ROOT.parent / "jiuzhang-plugins" / "src"


def _doc(stem: str) -> dict:
    return {
        "type": "single_choice",
        "stem_key": "s_" + uuid.uuid4().hex,
        "prompt": "",
        "stem": stem,
        "difficulty": "L2",
        "options": [
            {"key": "A", "content": "$1$"},
            {"key": "B", "content": "$2$"},
            {"key": "C", "content": "$3$"},
            {"key": "D", "content": "$4$"},
        ],
        "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
    }


class BatchListLightCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"), os.environ.get("JZO_PLUGINS_DIR"),
                       settings.workspace_id)
        self.addCleanup(self._restore_env)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        settings.workspace_id = None

    def _restore_env(self) -> None:
        data_dir, plugins, workspace = self._saved
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        settings.workspace_id = workspace

    def _new_batch(self, name: str, *, route: dict | None = None,
                   meta: dict | None = None) -> str:
        sha = hashlib.sha256(("bytes:" + uuid.uuid4().hex).encode("utf-8")).hexdigest()
        created = service.create_batch(source_name=name, source_sha256=sha)
        batch_id = str(created["batch_id"])
        service.save_draft([{"question": _doc("第 1 题 " + name)}], batch_id=batch_id)
        if meta is not None:
            from jzo_plugin_sdk import wire

            con = sqlite3.connect(str(pending_db.pending_db_path()))
            try:
                con.execute("UPDATE batches SET meta_json = ? WHERE batch_id = ?",
                            (wire.dumps(meta, ensure_ascii=False), batch_id))
                con.commit()
            finally:
                con.close()
        if route is not None:
            from jzo_plugin_sdk import wire

            con = sqlite3.connect(str(pending_db.pending_db_path()))
            try:
                con.execute("UPDATE batches SET route_json = ? WHERE batch_id = ?",
                            (wire.dumps(route, ensure_ascii=False), batch_id))
                con.commit()
            finally:
                con.close()
        return batch_id

    def _finish(self, batch_id: str) -> None:
        from jzo_plugin_sdk import wire

        con = sqlite3.connect(str(pending_db.pending_db_path()))
        try:
            con.execute("UPDATE batches SET route_json = ? WHERE batch_id = ?",
                        (wire.dumps({"phase": "done", "done": True,
                                     "markdown_questions": list(range(400)),
                                     "progress": [{"seq": i, "text": "x" * 80}
                                                  for i in range(40)]},
                                    ensure_ascii=False), batch_id))
            con.commit()
        finally:
            con.close()

    def test_01_light_list_drops_heavy_route_and_meta_but_keeps_summary(self) -> None:
        failures = ([{"file": "a.pdf", "step": "识别", "severity": "warn",
                      "reason": "提醒" * 60, "detail": "细节" * 60} for _ in range(20)]
                    + [{"file": "a.pdf", "step": "识别", "severity": "error",
                        "reason": "失败了", "detail": "栈"}]
                    + [{"file": "a.pdf", "step": "整卷", "severity": "info",
                        "code": "whole_missing_local_crop", "reason": "缺图"}])
        route = {"phase": "parsing", "done": False,
                 "markdown_questions": list(range(400)),
                 "progress": [{"seq": i, "text": "进度" * 40} for i in range(40)],
                 "failures": failures, "note": "正在解析"}
        batch_id = self._new_batch(
            "轻量卷.pdf", route=route,
            meta={"year": 2024, "region": "哈尔滨", "region_id": 56,
                  "grade": "高一", "grade_id": 10, "exam_type": "月考",
                  "exam_type_id": 6, "exam_level": "学校统考", "exam_level_id": 7,
                  "body": "某校", "school_id": "sch_abcdef12",
                  "display_name": "轻量卷", "extra_blob": "x" * 4000})
        full = next(card for card in service.batch_list()["batches"]
                    if card["batch_id"] == batch_id)
        light = next(card for card in service.batch_list(light=True)["batches"]
                     if card["batch_id"] == batch_id)
        self.assertIn("source_backup", full)
        self.assertIn("source_backup", light, "重新识别按钮仍要据它判有无原卷副本")
        self.assertIn("year", full["meta"])
        self.assertNotIn("year", light["meta"], "轻量 meta 不带整份公共元数据")
        self.assertIn("region_id", light["meta"], "仍保留预填降级判据所需的 ID")
        self.assertIn("markdown_questions", full["route"])
        self.assertNotIn("markdown_questions", light["route"])
        self.assertNotIn("progress", light["route"])
        self.assertEqual([item["severity"] for item in light["route"]["failures"]],
                         ["error", "info"],
                         "列表只带 error 与缺本地图摘要，warn/info 流水不进轻量包")
        self.assertEqual(light["route"].get("note"), "正在解析")
        self.assertEqual(light["parse_started_at"], full["parse_started_at"])
        self.assertNotIn("exam_duplicate", light)
        self.assertLess(len(json.dumps(light, ensure_ascii=False)),
                        len(json.dumps(full, ensure_ascii=False)),
                        "轻量卡片必须明显更小")

    def test_02_single_batch_query_returns_full_card(self) -> None:
        first = self._new_batch("甲卷.pdf", meta={"year": 2024, "region": "哈尔滨",
                                                 "region_id": 56})
        self._new_batch("乙卷.pdf", meta={"year": 2025})
        result = service.batch_list(ids=[first])
        self.assertEqual([card["batch_id"] for card in result["batches"]], [first])
        card = result["batches"][0]
        self.assertIn("source_backup", card)
        self.assertIn("year", card["meta"])

    def test_03_progress_without_ids_is_bounded_and_with_ids_keeps_shape(self) -> None:
        queued = service.create_batch(source_name="排队卷.pdf")["batch_id"]
        running = self._new_batch(
            "解析中.pdf",
            route={"phase": "parsing", "done": False, "progress": [{"seq": 1, "text": "开始"}]})
        done = self._new_batch("已完成.pdf", meta={"year": 2024, "region_id": 56})
        self._finish(done)

        summary = service.batch_progress()
        active_ids = {card["batch_id"] for card in summary["batches"]}
        self.assertIn(queued, active_ids)
        self.assertIn(running, active_ids)
        self.assertNotIn(done, active_ids, "已完成批次不进活动列表")
        self.assertIn(done, summary["done_ids"])
        self.assertNotIn("meta", summary["batches"][0] if summary["batches"] else {})

        picked = service.batch_progress([done, running])["batches"]
        by_id = {card["batch_id"]: card for card in picked}
        self.assertEqual(set(by_id), {done, running})
        for card in picked:
            self.assertNotIn("meta", card, "轻量进度接口不重复传整份公共元数据")
            self.assertNotIn("exam_duplicate", card)
            self.assertIn("route", card)

    def test_04_http_route_params_and_validation(self) -> None:
        import importlib

        api = importlib.import_module("app.api.pending")
        batch_id = self._new_batch("接口卷.pdf", meta={"year": 2024, "region_id": 56})
        light = api.pending_batches(light=1, batch_id="")
        self.assertTrue(light.get("light"))
        card = next(item for item in light["batches"] if item["batch_id"] == batch_id)
        self.assertIn("source_backup", card)
        self.assertNotIn("year", card["meta"])
        one = api.pending_batches(light=0, batch_id=batch_id)
        self.assertFalse(one.get("light"))
        self.assertEqual([item["batch_id"] for item in one["batches"]], [batch_id])
        with self.assertRaises(Exception):
            api.pending_batches(light=0, batch_id="bad")
        progress = api.pending_progress(ids="")
        self.assertIn("done_ids", progress)
        self.assertIn("batches", progress)
        summary = api.pending_batches(light=1, batch_id="", summary=1)
        card = next(item for item in summary["batches"] if item["batch_id"] == batch_id)
        self.assertEqual(set(card), {"batch_id", "pending_count"},
                         "summary=1 只回批号与未审数（看板数个数专用）")
        self.assertEqual(summary["pending_total"], sum(
            int(item["pending_count"]) for item in summary["batches"]))


if __name__ == "__main__":
    unittest.main()
