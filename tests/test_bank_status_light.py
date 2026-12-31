# -*- coding: utf-8 -*-
"""题库字典总览首屏 status 不再同步跑 PRAGMA integrity_check。

钉住：
1. ``service.status()`` 只做轻量计数，SQL 中不出现 integrity_check / foreign_key_check，
   旧字段仍在（integrity="unchecked"、foreign_key_violations=0、integrity_checked=False）；
2. 完整性检查走按需 ``service.check_integrity()``，返回真实结果；
3. ``/api/bank/engine/integrity`` 路由已挂载，旧 ``/api/bank/engine/status`` 仍在。

运行：``.venv/Scripts/python.exe -m unittest tests.test_bank_status_light``
"""

from __future__ import annotations

import contextlib
import importlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root, settings  # noqa: E402
from tests import bank_v2_support  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT.parent / "jiuzhang-plugins" / "src")
PLUGIN_ID = bank_v2_support.PLUGIN_ID


class _Row(tuple):
    def __getitem__(self, item):
        value = super().__getitem__(item)
        return value


class _FakeConn:
    def __init__(self, integrity: str = "ok", foreign: list | None = None) -> None:
        self.sql: list[str] = []
        self.integrity = integrity
        self.foreign = list(foreign or [])

    def execute(self, sql: str, params=()):
        self.sql.append(str(sql))
        if "integrity_check" in sql:
            return _Res([_Row((self.integrity,))])
        if "foreign_key_check" in sql:
            return _Res([_Row(item) for item in self.foreign])
        if "user_version" in sql:
            return _Res([_Row((28,))])
        if "database_list" in sql:
            return _Res([_Row(("main", "", ":memory:"))])
        return _Res([_Row((0,))])


class _Res:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)


class StatusLightCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"), os.environ.get("JZO_PLUGINS_DIR"),
                       settings.workspace_id)
        self.addCleanup(self._restore_env)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        settings.workspace_id = None
        self.addCleanup(bank_v2_support.uninstall)
        self.service = bank_v2_support.init_bank()
        package = self.service.__class__.__module__
        self.svc_mod = importlib.import_module(package + ".bank_engine.service")

    def _restore_env(self) -> None:
        data_dir, plugins, workspace = self._saved
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        settings.workspace_id = workspace

    def test_01_status_runs_no_integrity_pragmas(self) -> None:
        fake = _FakeConn()
        @contextlib.contextmanager
        def fake_session(db_path=None):
            yield fake

        with mock.patch.object(self.svc_mod, "session", fake_session):
            report = self.svc_mod.status()
        joined = "\n".join(fake.sql)
        self.assertNotIn("integrity_check", joined, "首屏 status 不许跑 integrity_check")
        self.assertNotIn("foreign_key_check", joined, "首屏 status 不许跑 foreign_key_check")
        self.assertEqual(report.integrity, "unchecked")
        self.assertEqual(report.foreign_key_violations, 0)
        self.assertFalse(report.integrity_checked)
        self.assertEqual(report.schema_version, 28)
        self.assertIn("counts", {key: getattr(report, key) for key in ("counts",)})

    def test_02_check_integrity_is_on_demand(self) -> None:
        fake = _FakeConn()
        @contextlib.contextmanager
        def fake_session(db_path=None):
            yield fake

        with mock.patch.object(self.svc_mod, "session", fake_session):
            result = self.svc_mod.check_integrity()
        joined = "\n".join(fake.sql)
        self.assertIn("PRAGMA integrity_check", joined)
        self.assertIn("PRAGMA foreign_key_check", joined)
        self.assertEqual(result, {"integrity": "ok", "foreign_key_violations": 0,
                                  "integrity_checked": True})

    def test_03_real_db_status_light_and_integrity_ok(self) -> None:
        report = self.service.status()
        self.assertEqual(report.integrity, "unchecked")
        self.assertFalse(report.integrity_checked)
        self.assertGreater(report.table_count, 0)
        deep = self.service.__class__.__module__
        api_mod = importlib.import_module(deep + ".bank_engine.compat_api")
        del api_mod  # 仅确认包可导入
        result = self.svc_mod.check_integrity()
        self.assertEqual(result["integrity"], "ok")
        self.assertEqual(result["foreign_key_violations"], 0)

    def test_04_routes_keep_status_and_add_integrity(self) -> None:
        package = self.service.__class__.__module__
        routes = importlib.import_module(package.rsplit(".", 1)[0] + ".routes")
        paths = set()
        for route in routes.router.routes:
            if hasattr(route, "path"):
                paths.add(route.path)
        self.assertIn("/api/bank/engine/status", paths)
        self.assertIn("/api/bank/engine/integrity", paths)


if __name__ == "__main__":
    unittest.main()
