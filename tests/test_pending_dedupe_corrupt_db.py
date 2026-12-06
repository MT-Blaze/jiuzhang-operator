"""Bug 2 回归：题库库文件存在但不是 SQLite 时，初查与查重接口必须给可读报错。

现象：探针判据 9 会把活跃题库的 v2 库就地写成 8 行 ASCII（tools/editor_probe.py:2845），
再落一个新批次触发后台初查；旧实现里 sqlite3 抛 DatabaseError('file is not a database')：
- 初查日志只有原始错误、卡片只说「主库读不通」；
- GET /api/pending/items/{id}/duplicate 与 GET .../duplicates 直接冒成 500。

根因不是路径拼错：活跃库就在 <data>/banks/<provider>.v2.db（与题库引擎
paths.engine_db_path() 同口径），是文件内容被同名非 SQLite 字节覆盖。修法有两层：
1. 打开前验文件头（SQLite format 3），坏文件抛带路径与字节数的 BankDatabaseCorrupt；
2. 能力层仍然抛出 sqlite3.DatabaseError 的竞态窗口也折成同一条可读错，接口回 400。

运行：.venv/Scripts/python.exe -m unittest tests.test_pending_dedupe_corrupt_db
"""

from __future__ import annotations

import os
import sys
import tempfile
import types
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests import editor_v2_support  # noqa: F401
from tests import bank_v2_support as bank

PLUGIN_ID = "org.jiuzhang.bank-engine"
CORRUPT_BYTES = b"31a-probe: not a sqlite file\n" * 8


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
        "solution": "代入得解。",
    }


class _NoThread:
    """save_draft 的后台初查线程替身：本模块自己驱动 warm_batch_scan。"""

    def __init__(self, *args, **kwargs) -> None:
        pass

    def start(self) -> None:
        pass


class CorruptBankDatabaseTest(unittest.TestCase):
    def setUp(self) -> None:
        from app.core.config import settings
        from app.core.pending import service
        from app.core.pending.dedupe import engine as dedupe

        self.settings = settings
        self.service = service
        self.dedupe = dedupe
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._cleanup_tmp)
        self.saved_env = {key: os.environ.get(key) for key in
                          ("JZO_DATA_DIR", "JZO_PLUGINS_DIR",
                           "JZO_POOL_ADMIT_DISABLED")}
        self.saved_workspace = settings.workspace_id
        self.addCleanup(self._restore_env)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(ROOT.parent / "jiuzhang-plugins" / "src")
        os.environ["JZO_POOL_ADMIT_DISABLED"] = "1"
        settings.workspace_id = None

        bank.install(PLUGIN_ID)
        self.addCleanup(bank.uninstall, PLUGIN_ID)
        self._thread_patch = types.SimpleNamespace(Thread=_NoThread)
        self.addCleanup(setattr, service, "threading", service.threading)
        service.threading = self._thread_patch

        saved = service.save_draft(
            [{"question": _doc("初查口径题：已知 $f(x)=x^2-5x+6$，求零点个数。")}])
        self.batch_id = saved["batch_id"]
        self.pending_id = saved["saved_ids"][0]
        self.bank_db = Path(self.tmp.name) / "banks" / (PLUGIN_ID + ".v2.db")
        self.assertTrue(self.bank_db.is_file(), "题库引擎应已建出 v2 库")
        self.original = self.bank_db.read_bytes()
        self.addCleanup(self._restore_bank)
        self.dedupe._scan_cache.clear()
        self.addCleanup(self.dedupe._scan_cache.clear)

    def _cleanup_tmp(self) -> None:
        # 坏库用例会让 sqlite3 留下未关的连接；先收垃圾再清目录，Windows 上才删得掉。
        import gc

        gc.collect()
        self.tmp.cleanup()

    def _restore_env(self) -> None:
        for key, value in self.saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.settings.workspace_id = self.saved_workspace

    def _restore_bank(self) -> None:
        try:
            self.bank_db.write_bytes(self.original)
        except OSError:
            pass

    def _corrupt_bank(self) -> None:
        self.bank_db.write_bytes(CORRUPT_BYTES)
        self.assertEqual(self.bank_db.stat().st_size, len(CORRUPT_BYTES))
        self.addCleanup(self._restore_bank)

    def test_00_path_resolution_prefers_the_active_v2_database(self) -> None:
        """活跃库解析必须优先 .v2.db（引擎真正打开的那份），旧布局 .db 只兜底。"""
        from app.core.pending.dedupe import bankfile

        legacy = self.bank_db.with_name(PLUGIN_ID + ".db")
        legacy.write_bytes(b"legacy v1 file, never the active one")
        self.addCleanup(legacy.unlink, missing_ok=True)
        self.assertEqual(bankfile.bank_db_path(PLUGIN_ID), self.bank_db,
                         "同目录同时有 v1/v2 时，必须解析到活跃的 v2 库")

        other = "org.example.legacy"
        fallback = Path(self.tmp.name) / "banks" / (other + ".db")
        fallback.write_bytes(b"legacy only")
        self.addCleanup(fallback.unlink, missing_ok=True)
        self.assertEqual(bankfile.bank_db_path(other), fallback,
                         "没有 v2 时，旧布局 .db 仍要能解析出来")

    def test_01_initial_scan_reports_path_and_size_without_raw_sqlite_text(self) -> None:
        self._corrupt_bank()
        with self.assertLogs("uvicorn.error", level="WARNING") as captured:
            self.dedupe.warm_batch_scan(self.batch_id, PLUGIN_ID)
        state = self.dedupe.scan_state(self.batch_id)
        self.assertEqual(state["status"], "failed", msg=str(state))
        self.assertEqual(state["code"], "dedupe_scan_bank_corrupt", msg=str(state))
        self.assertTrue(state["retryable"])
        message = str(state["message"])
        self.assertIn("题库库文件不是 SQLite", message)
        self.assertIn(str(self.bank_db), message, "报错必须带真实路径")
        self.assertIn("（%d 字节）" % len(CORRUPT_BYTES), message, "报错必须带文件大小")
        self.assertNotIn("file is not a database", message, "不许原样抛 SQLite 的原始错误")
        logged = "\n".join(captured.output)
        self.assertIn(str(self.bank_db), logged)
        self.assertNotIn("DatabaseError('file is not a database')", logged)

    def test_02_single_item_duplicate_returns_400_not_500(self) -> None:
        from fastapi import HTTPException
        from app.api import pending as pending_api
        from app.core.pending.dedupe.bankfile import BankDatabaseCorrupt

        self._corrupt_bank()
        with self.assertRaises(BankDatabaseCorrupt):
            self.service.duplicate_report(self.pending_id, PLUGIN_ID)

        with self.assertRaises(HTTPException) as caught:
            pending_api.pending_duplicate(self.pending_id)
        self.assertEqual(caught.exception.status_code, 400, "查重接口不许回 500")
        detail = str(caught.exception.detail)
        self.assertIn("题库库文件不是 SQLite", detail)
        self.assertIn(str(self.bank_db), detail, "报错必须带真实路径")
        self.assertIn("（%d 字节）" % len(CORRUPT_BYTES), detail, "报错必须带文件大小")
        self.assertNotIn("file is not a database", detail)

    def test_03_batch_duplicates_returns_400_not_500(self) -> None:
        from fastapi import HTTPException
        from app.api import pending as pending_api

        self._corrupt_bank()
        with self.assertRaises(HTTPException) as caught:
            pending_api.pending_batch_duplicates(self.batch_id)
        self.assertEqual(caught.exception.status_code, 400, "一键剔除清单接口不许回 500")
        detail = str(caught.exception.detail)
        self.assertIn("题库库文件不是 SQLite", detail)
        self.assertIn(str(self.bank_db), detail)

    def test_04_valid_bank_still_scans_after_restore(self) -> None:
        self._corrupt_bank()
        self.bank_db.write_bytes(self.original)
        self.dedupe.warm_batch_scan(self.batch_id, PLUGIN_ID)
        state = self.dedupe.scan_state(self.batch_id)
        self.assertEqual(state["status"], "done", msg=str(state))

    def test_05_corrupt_body_with_valid_header_is_still_readable(self) -> None:
        """文件头对、内容坏（半截页/加密）时能力层才抛 sqlite3 错，也必须折成可读错。"""
        from app.core.pending.dedupe.bankfile import BankDatabaseCorrupt

        payload = b"SQLite format 3\x00" + b"\x00" * 200
        self.bank_db.write_bytes(payload)
        self.addCleanup(self._restore_bank)
        with self.assertRaises(BankDatabaseCorrupt) as caught:
            self.service.duplicate_report(self.pending_id, PLUGIN_ID)
        message = str(caught.exception)
        self.assertIn(str(self.bank_db), message)
        self.assertIn("（%d 字节）" % len(payload), message)
        self.assertIn("SQLite 打开失败", message)
        self.assertNotIn("file is not a database", message)

        self.dedupe.warm_batch_scan(self.batch_id, PLUGIN_ID)
        state = self.dedupe.scan_state(self.batch_id)
        self.assertEqual(state["status"], "failed", msg=str(state))
        self.assertEqual(state["code"], "dedupe_scan_bank_corrupt", msg=str(state))


class PendingDatabaseHeaderTest(unittest.TestCase):
    """中转站库自己也要防：坏文件给可读错，不把 sqlite3 原文漏给接口层。"""

    def setUp(self) -> None:
        from app.core.config import settings
        from app.core.pending import db

        self.settings = settings
        self.db = db
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._cleanup_tmp)
        self.saved_env = {key: os.environ.get(key) for key in
                          ("JZO_DATA_DIR", "JZO_PLUGINS_DIR")}
        self.saved_workspace = settings.workspace_id
        self.addCleanup(self._restore_env)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(ROOT.parent / "jiuzhang-plugins" / "src")
        settings.workspace_id = None
        self.path = Path(self.tmp.name) / "pending.db"

    def _cleanup_tmp(self) -> None:
        import gc

        gc.collect()
        self.tmp.cleanup()

    def _restore_env(self) -> None:
        for key, value in self.saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.settings.workspace_id = self.saved_workspace

    def test_01_foreign_file_is_rejected_with_path_and_size(self) -> None:
        from app.core.pending.db import PendingDatabaseCorrupt

        payload = b"this is not a sqlite database\n" * 4
        self.path.write_bytes(payload)
        with self.assertRaises(PendingDatabaseCorrupt) as caught:
            self.db.connect()
        exc = caught.exception
        self.assertEqual(exc.path, str(self.path))
        self.assertEqual(exc.size, len(payload))
        message = str(exc)
        self.assertIn(str(self.path), message)
        self.assertIn("（%d 字节）" % len(payload), message)
        self.assertNotIn("file is not a database", message)

    def test_02_empty_file_is_a_fresh_database(self) -> None:
        self.path.write_bytes(b"")
        con = self.db.connect()
        try:
            tables = {row[0] for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
        finally:
            con.close()
        self.assertIn("batches", tables)
        self.assertIn("pending_questions", tables)

    def test_00_corruption_classifier_does_not_mislabel_locks(self) -> None:
        import sqlite3

        from app.core.pending.db import is_sqlite_corruption

        self.assertTrue(is_sqlite_corruption(
            sqlite3.DatabaseError("file is not a database")))
        self.assertTrue(is_sqlite_corruption(
            sqlite3.DatabaseError("database disk image is malformed")))
        self.assertFalse(is_sqlite_corruption(
            sqlite3.OperationalError("database is locked")))
        self.assertFalse(is_sqlite_corruption(ValueError("not sqlite at all")))

    def test_03_valid_header_but_corrupt_body_is_readable(self) -> None:
        from app.core.pending.db import PENDING_SQLITE_MAGIC, PendingDatabaseCorrupt

        payload = PENDING_SQLITE_MAGIC + b"\x00" * 200
        self.path.write_bytes(payload)
        with self.assertRaises(PendingDatabaseCorrupt) as caught:
            self.db.connect()
        message = str(caught.exception)
        self.assertIn(str(self.path), message)
        self.assertIn("（%d 字节）" % len(payload), message)
        self.assertIn("SQLite 打开失败", message)
        self.assertNotIn("file is not a database", message)


if __name__ == "__main__":
    unittest.main()
