# -*- coding: utf-8 -*-
"""整卷内容查重（exam_dup）已彻底下线：入口、拦截与旧 route 键的回归。

钉住：
1. 模块/方法/路由/宿主中继与前端按钮全部移除（不再有 ``queue_exam_check`` /
   ``exam-force`` / ``renderBatchExamDup``）；
2. 旧批次 route_json 里遗留的 ``exam_duplicate`` 键读取时忽略、不迁移也不清；
3. 审批入库不再被整卷查重拦截，正常走完 create_question；
4. 文件级 sha256 查重与【剔除本批次重复题】不受影响（模块仍在）。

运行：``.venv/Scripts/python.exe -m unittest tests.test_exam_dup_removed``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import hashlib
import os
import sqlite3
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from app.core.pending import db as pending_db  # noqa: E402
from app.core.pending import service  # noqa: E402
from app.core.pending.batch import batches  # noqa: E402
from app.core.pending.dedupe import engine as dedupe_engine  # noqa: E402

PLUGIN_SOURCE_DIR = ROOT.parent / "jiuzhang-plugins" / "src"
PLUGIN_ID = "org.jiuzhang.bank-engine"


def _doc(stem: str) -> dict:
    return {
        "type": "single_choice",
        "stem_key": "s_" + uuid.uuid4().hex,
        "prompt": "",
        "stem": stem,
        "difficulty": "L2",
        "options": [
            {"key": "A", "content": "$2$"},
            {"key": "B", "content": "$5$"},
            {"key": "C", "content": "$6$"},
            {"key": "D", "content": "$11$"},
        ],
        "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
    }


class ExamDupRemovedCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"),
                       os.environ.get("JZO_PLUGINS_DIR"),
                       settings.workspace_id)
        self.addCleanup(self._settle_and_restore)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        settings.workspace_id = None

    def _settle_and_restore(self) -> None:
        import threading
        import time
        deadline = time.monotonic() + 5.0
        for thread in list(threading.enumerate()):
            name = str(getattr(thread, "name", ""))
            if name.startswith("jzo-") and thread.is_alive():
                thread.join(max(0.1, deadline - time.monotonic()))
        self._restore_env()

    def _restore_env(self) -> None:
        data_dir, plugins, workspace = self._saved
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        settings.workspace_id = workspace

    def _new_batch(self, name: str, docs: list[dict]) -> tuple[str, list[str]]:
        sha = hashlib.sha256(("bytes:" + uuid.uuid4().hex).encode("utf-8")).hexdigest()
        created = service.create_batch(source_name=name, source_sha256=sha)
        batch_id = str(created["batch_id"])
        saved = service.save_draft([{"question": doc} for doc in docs], batch_id=batch_id)
        return batch_id, list(saved.get("saved_ids") or [])

    def _write_route_raw(self, batch_id: str, route: dict) -> None:
        from jzo_plugin_sdk import wire

        con = sqlite3.connect(str(pending_db.pending_db_path()))
        try:
            con.execute(
                "UPDATE batches SET route_json = ? WHERE batch_id = ?",
                (wire.dumps(route, ensure_ascii=False, separators=(",", ":")), batch_id),
            )
            con.commit()
        finally:
            con.close()

    def test_01_old_route_key_is_ignored_not_migrated_or_cleared(self) -> None:
        batch_id, _ids = self._new_batch("旧卷.pdf", [_doc("已知 $x^2-5x+6=0$，求和。")])
        info = {"duplicate": True, "matched": 2, "total": 2, "ratio": 1.0,
                "main_matched": 0, "prior_batch_id": "B-000", "source": "prior_batch",
                "forced": False, "checked_at": "2026-01-01T00:00:00+08:00"}
        self._write_route_raw(batch_id, {"exam_duplicate": info, "done": True})
        card = next(item for item in service.batch_list()["batches"]
                    if item["batch_id"] == batch_id)
        self.assertNotIn("exam_duplicate", card, "卡片不再下发给前端")
        self.assertNotIn("exam_duplicate", card.get("route") or {},
                         "_route_for_client 不再带 exam_duplicate")
        progress = service.batch_progress([batch_id])["batches"][0]
        self.assertNotIn("exam_duplicate", progress)
        # 库里原键原样保留：不迁移、不清洗。
        row = pending_db.connect().execute(
            "SELECT route_json FROM batches WHERE batch_id = ?", (batch_id,)).fetchone()
        self.assertIn("exam_duplicate", str(row["route_json"]))

    def test_02_approve_is_no_longer_blocked_by_exam_dup(self) -> None:
        _first, _ = self._new_batch("卷子A-文本版.pdf", [_doc("同一道题（一）。")])
        second, ids = self._new_batch("卷子A-扫描版.pdf", [_doc("同一道题（一）。")])
        # 即使旧 route 里还挂着「已录过、未强制」，审批也照常入库。
        self._write_route_raw(second, {"exam_duplicate": {
            "duplicate": True, "matched": 1, "total": 1, "forced": False}})

        def fake_call(capability: str, method: str, *args, **kwargs):
            if method == "bank_rows_snapshot":
                return []
            if method == "create_question":
                return {"id": "q_approved00001", **(args[0] if args else {})}
            return {}

        with mock.patch.object(service.backend_client, "call", side_effect=fake_call):
            result = service.approve(ids[0], PLUGIN_ID)
        self.assertTrue(result["created"])
        self.assertEqual(result["question_id"], "q_approved00001")

    def test_03_exam_dup_symbols_and_routes_are_gone(self) -> None:
        self.assertFalse(hasattr(service, "queue_exam_check"))
        self.assertFalse(hasattr(batches, "exam_duplicate"))
        pending_pkg = Path(editor_v2_support.plugin_dir()) / "backend"
        self.assertFalse((pending_pkg / "pending" / "dedupe" / "exam_dup.py").exists())
        api_src = (pending_pkg / "api" / "pending.py").read_text(encoding="utf-8")
        self.assertNotIn("exam_dup", api_src)
        self.assertNotIn("exam-force", api_src)
        ingest_src = (pending_pkg / "ingest" / "service.py").read_text(encoding="utf-8")
        self.assertNotIn("queue_exam_check", ingest_src)
        # 共用/相邻的查重能力必须还在（文件级 sha256 与一键剔除）。
        self.assertTrue(hasattr(dedupe_engine, "batch_duplicate_groups"))
        self.assertTrue(hasattr(service, "source_dup_index"))

        relay = (ROOT / "static" / "js" / "stage_relay_io.js").read_text(encoding="utf-8")
        command = (ROOT / "static" / "js" / "stage_command.js").read_text(encoding="utf-8")
        view = (Path(editor_v2_support.plugin_dir()) / "dist" / "ui_batch_view.js").read_text(
            encoding="utf-8")
        self.assertNotIn("exam_force", relay)
        self.assertNotIn("exam-force", relay)
        self.assertNotIn("pending.exam_force", command)
        self.assertNotIn("renderBatchExamDup", view)
        self.assertNotIn("pending.exam_force", view)


if __name__ == "__main__":
    unittest.main()
