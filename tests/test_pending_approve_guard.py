"""入库前的占位符闸门（判据 14）：命中即拒，且判定只留池子那一份。

运行：``.venv/Scripts/python.exe -m unittest tests.test_pending_approve_guard``

钉住：

- 题干/解析/选项里还留着 ``（待识别``、``【待``、``___`` 等占位文时，
  ``pending.approve`` 直接拒并点名是哪一个占位符；
- 拒绝发生在动库与搬图之前：待审行还在、主库一题没进、配图原地不动；
- 引擎入库分支走同一道闸门；
- 干净题照常通过（闸门不误伤）。
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"


def _doc(stem: str = "占位闸门口径题：求 $x^2-4=0$ 的正根（　　）。",
         *, solution: str = "由 $x^2=4$ 得正根为 $2$。",
         option_a: str = "$1$") -> dict:
    return {
        "type": "single_choice",
        "stem": stem,
        "difficulty": "L2",
        "options": [
            {"key": "A", "content": option_a},
            {"key": "B", "content": "$2$"},
            {"key": "C", "content": "$3$"},
            {"key": "D", "content": "$4$"},
        ],
        "answer": {"kind": "choice", "choice_keys": ["B"], "final": "B"},
        "solution": solution,
    }


class ApprovePlaceholderGuardTest(unittest.TestCase):
    def setUp(self) -> None:
        from app.core.config import settings
        from app.core.pending import db, service
        from app.core.pending.dedupe import engine as dedupe
        from tests import bank_v2_support as bank

        self.settings = settings
        self.db = db
        self.service = service
        self.dedupe = dedupe
        self.bank = bank
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"), os.environ.get("JZO_PLUGINS_DIR"),
                       os.environ.get("JZO_POOL_ADMIT_DISABLED"), settings.workspace_id)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        os.environ["JZO_POOL_ADMIT_DISABLED"] = "1"
        settings.workspace_id = None
        self.addCleanup(self._restore_env)
        self.addCleanup(self._settle_dedupe_threads)
        self.db_path = Path(self.tmp.name) / "banks" / f"{PLUGIN_ID}.v2.db"
        bank.init_bank(PLUGIN_ID, db_path=self.db_path)
        dedupe._scan_cache.clear()
        self.addCleanup(dedupe._scan_cache.clear)

    def _restore_env(self) -> None:
        for key, value in zip(("JZO_DATA_DIR", "JZO_PLUGINS_DIR",
                               "JZO_POOL_ADMIT_DISABLED"), self._saved[:3]):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.settings.workspace_id = self._saved[3]

    def _settle_dedupe_threads(self, timeout: float = 20.0) -> None:
        stragglers = [t for t in threading.enumerate()
                      if getattr(t, "name", "") == "jzo-dedupe-warm"]
        deadline = time.monotonic() + timeout
        for thread in stragglers:
            thread.join(max(0.1, deadline - time.monotonic()))
        alive = [thread.name for thread in stragglers if thread.is_alive()]
        if alive:
            self.fail(f"后台初查线程未在 {timeout} 秒内收口：{alive}")

    def _pending_count(self) -> int:
        con = self.db.connect()
        try:
            return int(con.execute(
                "SELECT COUNT(*) FROM pending_questions").fetchone()[0])
        finally:
            con.close()

    def _bank_count(self) -> int:
        con = sqlite3.connect(self.db_path)
        try:
            return int(con.execute("SELECT COUNT(*) FROM questions").fetchone()[0])
        finally:
            con.close()

    def _draft(self, document: dict) -> str:
        saved = self.service.save_draft([{"question": document}])
        return str(saved["saved_ids"][0])

    def test_01_stem_placeholder_is_refused(self) -> None:
        pending_id = self._draft(_doc("（待识别：题干还没回填）（　　）。"))
        with self.assertRaises(self.service.PendingError) as ctx:
            self.service.approve(pending_id, PLUGIN_ID, force=True)
        self.assertIn("占位符", str(ctx.exception))
        self.assertEqual(self._pending_count(), 1, "拒绝不当场删待审行")
        self.assertEqual(self._bank_count(), 0, "拒绝时主库一题都不进")

    def test_02_solution_and_option_placeholders_are_refused(self) -> None:
        cases = (
            _doc(solution="【待补解析】"),
            _doc(option_a="___"),
            _doc(option_a="[公式图]"),
        )
        for document in cases:
            pending_id = self._draft(document)
            with self.assertRaises(self.service.PendingError):
                self.service.approve(pending_id, PLUGIN_ID, force=True)
        self.assertEqual(self._bank_count(), 0)

    def test_03_engine_branch_uses_the_same_gate(self) -> None:
        pending_id = self._draft(_doc())
        placeholder = _doc("（待识别：引擎题面）")
        with self.assertRaises(self.service.PendingError):
            self.service.approve(pending_id, PLUGIN_ID, engine=True,
                                 document=placeholder)
        self.assertEqual(self._pending_count(), 1)

    def test_04_clean_question_still_passes(self) -> None:
        pending_id = self._draft(_doc())
        result = self.service.approve(pending_id, PLUGIN_ID, force=True)
        self.assertTrue(result["question_id"])
        self.assertEqual(self._pending_count(), 0)
        self.assertEqual(self._bank_count(), 1)

    def test_05_approve_all_runs_in_background_and_reports_progress(self) -> None:
        """整批保存一次调用交给后台线程；逐题入库不阻塞请求，结果状态可查。"""
        batch_id = self.service.create_batch(source_name="整批后台保存回归.docx")["batch_id"]
        for document in (_doc(),
                         _doc(stem="整批后台保存第二题：求 $x^2-1=0$ 的正根（　　）。")):
            self.service.save_draft([{"question": document}], batch_id=batch_id)
        started = self.service.start_approve_all(batch_id, PLUGIN_ID)
        self.assertEqual(started["batch_id"], batch_id)
        self.assertIn(started["status"], ("running", "done"))
        self.assertEqual(started["total"], 2)
        deadline = time.monotonic() + 20.0
        job = started
        while job["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.05)
            job = self.service.approve_job_status(batch_id)
        self.assertEqual(job["status"], "done")
        self.assertEqual((job["stored"], job["failed"], job["done"]), (2, 0, 2))
        self.assertEqual(self._pending_count(), 0)
        self.assertEqual(self._bank_count(), 2)


if __name__ == "__main__":
    unittest.main()
