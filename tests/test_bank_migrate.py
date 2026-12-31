"""v19 结构迁移：删掉 exams.volume_code（册次）。

钉五条：
- v18 → v19 版本号 18→19、exams 列数 17→16、volume_code 消失；
- 空表与非空表都安全，行数与卷的其它字段一字不丢；
- 整表重建兜底（SQLite 不支持 DROP COLUMN 时）与 ALTER 路径结果一致；
- 迁移前留 `.pre-v19.bak`，迁移后 integrity_check ok；
- 重复执行是空操作，不会叠第二份备份、不会重复改结构。

运行：`.venv/Scripts/python.exe -m unittest tests.test_bank_migrate`
"""

from __future__ import annotations

import importlib
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"
_SAVED_PLUGINS_ENV: str | None = None


def setUpModule() -> None:
    global _SAVED_PLUGINS_ENV
    _SAVED_PLUGINS_ENV = os.environ.get("JZO_PLUGINS_DIR")
    os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)


def tearDownModule() -> None:
    if _SAVED_PLUGINS_ENV is None:
        os.environ.pop("JZO_PLUGINS_DIR", None)
    else:
        os.environ["JZO_PLUGINS_DIR"] = _SAVED_PLUGINS_ENV


def _engine_modules():
    from tests import bank_v2_support  # noqa: PLC0415

    backend = bank_v2_support._load_backend(PLUGIN_ID)
    package = backend.__name__ + ".bank_engine"
    return {
        name: importlib.import_module(package + "." + name)
        for name in ("builder", "migrate_v19", "paths")
    }


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")]


def _version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


class MigrateV19Test(unittest.TestCase):
    def setUp(self) -> None:
        self.modules = _engine_modules()
        self.builder = self.modules["builder"]
        self.migrate = self.modules["migrate_v19"]
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def _fresh(self, name: str = "fresh.db") -> Path:
        path = self.dir / name
        self.builder.build_engine(db_path=path)
        return path

    def _make_v18(self, path: Path, *, exams: int = 0, clear: bool = False) -> int:
        """把新建的 v19 库退回 v18 形状：补回 volume_code 列并写低版本号。"""
        con = sqlite3.connect(path)
        try:
            if clear:
                # 空表场景：先按外键顺序清掉种子卷，模拟老师清空后的库。
                con.execute("DELETE FROM exam_school_map")
                con.execute("DELETE FROM exams")
            con.execute("ALTER TABLE exams ADD COLUMN volume_code TEXT")
            con.execute("PRAGMA user_version = 18")
            for index in range(exams):
                con.execute(
                    "INSERT INTO exams (id, name, year, exam_type_id, grade_id,"
                    " subject_id, semester, volume_code) "
                    "SELECT ?, ?, 2024, (SELECT id FROM dict_exam_types LIMIT 1),"
                    " (SELECT id FROM dict_grades LIMIT 1),"
                    " (SELECT id FROM dict_subjects LIMIT 1), '上学期', '必修一'",
                    (900000 + index, f"探针月考卷{index}"),
                )
            con.commit()
            return int(con.execute("SELECT COUNT(*) FROM exams").fetchone()[0])
        finally:
            con.close()

    def _verify_v19(self, path: Path, rows: int) -> None:
        con = sqlite3.connect(path)
        try:
            columns = _columns(con, "exams")
            # 结构版本单源在 paths.SCHEMA_VERSION（v28）。
            self.assertEqual(self.modules["paths"].SCHEMA_VERSION, _version(con))
            self.assertEqual(17, len(columns))
            self.assertIn("source_batch_id", columns)
            self.assertNotIn("volume_code", columns)
            self.assertEqual(rows, int(con.execute(
                "SELECT COUNT(*) FROM exams").fetchone()[0]))
            self.assertEqual("ok", con.execute("PRAGMA integrity_check").fetchone()[0])
            self.assertEqual([], con.execute("PRAGMA foreign_key_check").fetchall())
        finally:
            con.close()

    def test_01_empty_exams_is_migrated_without_rows(self) -> None:
        path = self._fresh()
        before = self._make_v18(path, exams=0, clear=True)
        self.assertEqual(0, before)
        report = self.builder.build_engine(db_path=path)
        self.assertFalse(report.created, "合法 v18 库应原地迁移，不该重建")
        self.assertTrue((path.with_name(path.name + ".pre-v19.bak")).exists(),
                        "迁移前必须先落 .pre-v19.bak 备份")
        self._verify_v19(path, before)

    def test_02_non_empty_exams_keeps_rows_and_other_columns(self) -> None:
        path = self._fresh()
        rows = self._make_v18(path, exams=1)
        self.assertGreaterEqual(rows, 1)
        report = self.builder.build_engine(db_path=path)
        self.assertFalse(report.created)
        self._verify_v19(path, rows)
        con = sqlite3.connect(path)
        try:
            row = con.execute(
                "SELECT name, semester, year FROM exams WHERE id = 900000").fetchone()
        finally:
            con.close()
        self.assertEqual(("探针月考卷0", "上学期", 2024), tuple(row),
                         "删列不许动卷的其它字段")

    def test_03_second_run_is_idempotent(self) -> None:
        path = self._fresh()
        rows = self._make_v18(path, exams=1)
        self.builder.build_engine(db_path=path)
        first = len(list(self.dir.glob(path.name + ".pre-v19.bak*")))
        self.builder.build_engine(db_path=path)
        self.assertEqual(first, len(list(self.dir.glob(path.name + ".pre-v19.bak*"))),
                         "二次迁移不许叠第二份备份")
        self._verify_v19(path, rows)

    def test_04_rebuild_fallback_matches_alter_path(self) -> None:
        path = self._fresh("rebuild.db")
        rows = self._make_v18(path, exams=1)
        original = self.migrate._supports_alter_drop
        self.migrate._supports_alter_drop = lambda: False
        try:
            report = self.builder.build_engine(db_path=path)
        finally:
            self.migrate._supports_alter_drop = original
        self.assertFalse(report.created)
        self._verify_v19(path, rows)
        con = sqlite3.connect(path)
        try:
            row = con.execute(
                "SELECT name, semester FROM exams WHERE id = 900000").fetchone()
        finally:
            con.close()
        self.assertEqual(("探针月考卷0", "上学期"), tuple(row),
                         "整表重建兜底也要把整行原样搬过去")

    def test_05_fresh_schema_has_no_volume_code(self) -> None:
        path = self._fresh("schema.db")
        self._verify_v19(path, 1)
        self.assertEqual(30, self.modules["paths"].SCHEMA_VERSION)
        exams = self.modules["paths"].schema_path().read_text(encoding="utf-8")
        block = exams.split("CREATE TABLE exams", 1)[1]
        block = block.split(";", 1)[0]
        self.assertNotIn("volume_code", block, "schema 里不许再声明 exams.volume_code")


if __name__ == "__main__":
    unittest.main()
