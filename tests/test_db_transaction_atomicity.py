"""结构迁移的原子性：建库/升级脚本必须逐句执行，不许用 executescript。

军令 #18-终 阶段六审计底座时实测（本机 Python 3.14.6）：``BEGIN IMMEDIATE`` 之后调
``executescript``，``in_transaction`` 立刻变 False——挂起的事务被隐式提交了。于是
``app/core/db.py::init_db`` 与 ``app/core/bank/engine/schema.py`` 的 v0.8.2 升级路径里「自检失败就回滚」
只是半句真话：脚本之前的 DDL/DML 早已落盘，失败后留下的是「结构已改、``user_version``
仍是旧值」的半套库，下一次启动按旧版本再跑一遍迁移就直接打不开。

运行：``.venv/Scripts/python.exe -m unittest tests.test_db_transaction_atomicity``
"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
from app.core import db  # noqa: E402 - 底座模块按路径导入，测试不装包
from tests import bank_v2_support  # noqa: E402

PROBE_DDL = ("CREATE TABLE one (id INTEGER PRIMARY KEY);", "CREATE TABLE two (id INTEGER);")


class ImplicitCommitHazardTest(unittest.TestCase):
    """先证明这个坑真实存在，再证明 run_statements 不掉进去。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "probe.db"
        con = sqlite3.connect(self.path)
        con.execute("CREATE TABLE base (id INTEGER PRIMARY KEY)")
        con.commit()
        con.close()

    def _con(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path)

    def test_01_executescript_commits_the_pending_transaction(self) -> None:
        con = self._con()
        self.addCleanup(con.close)
        con.execute("BEGIN IMMEDIATE")
        con.execute("INSERT INTO base (id) VALUES (1)")
        self.assertTrue(con.in_transaction, "BEGIN 之后应当处在事务里")
        con.executescript(" ".join(PROBE_DDL))
        self.assertFalse(con.in_transaction, "executescript 把挂起的事务提交了——这正是隐患")
        con.execute("CREATE TABLE must_fail (id INTEGER NOT NULL CHECK (id > 100))")
        # 生产代码里这一步对应升级自检失败：异常抛出、except 分支 rollback。
        with self.assertRaises(sqlite3.IntegrityError):
            con.execute("INSERT INTO must_fail (id) VALUES (1)")
        con.rollback()
        self.assertEqual(
            con.execute("SELECT COUNT(*) FROM base").fetchone()[0], 1,
            "回滚之后第 1 步的写入仍在：结构已改、user_version 仍是旧值的半套库就是这么来的",
        )

    def test_02_run_statements_keeps_everything_rollbackable(self) -> None:
        con = self._con()
        self.addCleanup(con.close)
        con.execute("BEGIN IMMEDIATE")
        con.execute("INSERT INTO base (id) VALUES (1)")
        db.run_statements(con, PROBE_DDL)
        self.assertTrue(con.in_transaction, "逐句 execute 不许提交事务")
        con.rollback()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM base").fetchone()[0], 0)
        built = con.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE name IN ('one','two')").fetchone()[0]
        self.assertEqual(built, 0, "SQLite 的 DDL 也在事务里：整段一起撤回才算原子")


class EngineSchemaBuildTest(unittest.TestCase):
    """v15 建库：schema 必须覆盖全部表；失败只留旧库，绝不落半成品。"""

    def setUp(self) -> None:
        from tests import bank_v2_support as support

        backend = support._load_backend("org.jiuzhang.bank-engine")
        self.builder = sys.modules[backend.__name__ + ".bank_engine.builder"]
        self.paths = sys.modules[backend.__name__ + ".bank_engine.paths"]
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_01_schema_declares_every_required_table(self) -> None:
        body = self.paths.schema_path().read_text(encoding="utf-8")
        declared = {name.lower() for name in self.builder.CREATE_TABLE_RE.findall(body)}
        missing = sorted(set(self.builder.BASE_TABLES) - declared)
        self.assertEqual([], missing, f"schema 缺表：{missing}")

    def test_02_failed_build_leaves_no_half_database(self) -> None:
        target = Path(self.tmp.name) / "engine.db"
        bad_schema = Path(self.tmp.name) / "bad.sql"
        bad_schema.write_text("CREATE TABLE only_one (id INTEGER);", encoding="utf-8")
        with self.assertRaises(self.builder.EngineBuildError):
            self.builder.build_engine(db_path=target, schema=bad_schema)
        self.assertFalse(target.exists(), "建库失败不得留下半成品目标库")
        self.assertFalse(target.with_name(target.name + ".part").exists(),
                         "临时库也必须清干净")

    def test_03_missing_schema_file_is_a_readable_error(self) -> None:
        target = Path(self.tmp.name) / "engine.db"
        with self.assertRaises(self.builder.EngineBuildError) as raised:
            self.builder.build_engine(
                db_path=target, schema=Path(self.tmp.name) / "不存在.sql")
        self.assertIn("缺 schema", str(raised.exception))
        self.assertFalse(target.exists())

    def test_04_missing_required_table_is_a_readable_error(self) -> None:
        body = self.paths.schema_path().read_text(encoding="utf-8")
        broken = Path(self.tmp.name) / "broken.sql"
        broken.write_text(
            "\n".join(line for line in body.splitlines()
                      if "CREATE TABLE questions " not in line),
            encoding="utf-8")
        with self.assertRaises(self.builder.EngineBuildError) as raised:
            self.builder.build_engine(
                db_path=Path(self.tmp.name) / "engine.db", schema=broken)
        self.assertIn("缺表", str(raised.exception))


class HostDdlStatementListTest(unittest.TestCase):
    """``_DDL`` 拆成语句列表后，逐句执行建出来的宿主结构必须一条不漏。"""

    def test_01_every_object_is_built(self) -> None:
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)
        db.run_statements(con, db._DDL)
        names = {
            row[0]
            for row in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table','index')")
        }
        self.assertIn("questions", names)
        self.assertIn("question_tombstones", names)
        for index in ("idx_questions_created_at", "idx_questions_type",
                      "idx_questions_difficulty", "idx_questions_status"):
            self.assertIn(index, names, f"{index} 没建成：_DDL 拆句后漏了它")
        # 迁移路径共用同一批语句：DROP/RENAME 之后重建索引不能少条目
        self.assertEqual(len(db._QUESTIONS_INDEXES), 4)
        for statement in db._QUESTIONS_INDEXES:
            self.assertTrue(sqlite3.complete_statement(statement), statement)


_V1_QUESTIONS_DDL = """
CREATE TABLE questions (
    id              TEXT PRIMARY KEY,
    schema_version  TEXT NOT NULL,
    type            TEXT NOT NULL,
    stem            TEXT NOT NULL,
    options_json    TEXT,
    answer_json     TEXT,
    solution        TEXT,
    difficulty      TEXT NOT NULL,
    tags_json       TEXT,
    taxonomy_json   TEXT,
    source_json     TEXT,
    images_json     TEXT,
    extensions_json TEXT,
    status          TEXT NOT NULL,
    revision        INTEGER NOT NULL,
    author          TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
"""


def _seed_v1_db(path: Path, rows: list[tuple[str, str]]) -> None:
    """造一个 user_version=1 的旧库；difficulty 故意不设 CHECK，便于塞脏值触发迁移失败。"""
    con = sqlite3.connect(path)
    try:
        con.execute(_V1_QUESTIONS_DDL)
        for question_id, difficulty in rows:
            con.execute(
                "INSERT INTO questions (id, schema_version, type, stem, difficulty, "
                "status, revision, created_at, updated_at) "
                "VALUES (?, '1.0', 'single_choice', ?, ?, 'draft', 1, "
                "'2026-01-01T00:00:00', '2026-01-01T00:00:00')",
                (question_id, f"题干 {question_id}", difficulty),
            )
        con.execute("PRAGMA user_version = 1")
        con.commit()
    finally:
        con.close()


class InitDbTransactionTest(unittest.TestCase):
    """init_db 的建表/迁移必须真正处于显式事务，失败回滚后还能重新迁移。"""

    def setUp(self) -> None:
        from app.core.config import settings

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self._saved = (os.environ.get("JZO_DATA_DIR"), settings.workspace_id)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        settings.workspace_id = None
        self.addCleanup(self._restore)
        self.db_path = Path(db.database_path())

    def _restore(self) -> None:
        from app.core.config import settings

        settings.workspace_id = self._saved[1]
        if self._saved[0] is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = self._saved[0]

    def _tables(self) -> set[str]:
        con = sqlite3.connect(self.db_path)
        try:
            return {row[0] for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
        finally:
            con.close()

    def _version(self) -> int:
        con = sqlite3.connect(self.db_path)
        try:
            return int(con.execute("PRAGMA user_version").fetchone()[0])
        finally:
            con.close()

    def test_01_fresh_init_builds_schema_with_pragmas_intact(self) -> None:
        db.init_db()
        self.assertEqual(self._version(), db.SCHEMA_VERSION)
        self.assertEqual(self._tables(), {"questions", "question_tombstones"})
        self.assertEqual(db.BUSY_TIMEOUT_MS, int(db.BUSY_TIMEOUT_SECONDS * 1000))
        con = db.connect()
        try:
            self.assertEqual(con.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(con.execute("PRAGMA busy_timeout").fetchone()[0],
                             db.BUSY_TIMEOUT_MS)
            self.assertEqual(
                str(con.execute("PRAGMA journal_mode").fetchone()[0]).lower(), "wal")
        finally:
            con.close()

    def test_02_failed_v1_migration_rolls_back_ddl_and_retries_after_data_fix(self) -> None:
        _seed_v1_db(self.db_path, [("q_ok", "basic"), ("q_bad", "L9")])
        with self.assertRaises(sqlite3.IntegrityError):
            db.init_db()

        self.assertEqual(self._version(), 1, "失败后 user_version 必须还是旧值")
        tables = self._tables()
        self.assertNotIn("questions__v2", tables,
                         "失败后残留 questions__v2，下次启动会撞 table exists 永久打不开")
        self.assertIn("questions", tables)
        con = sqlite3.connect(self.db_path)
        try:
            rows = dict(con.execute("SELECT id, difficulty FROM questions"))
        finally:
            con.close()
        self.assertEqual(rows, {"q_ok": "basic", "q_bad": "L9"},
                         "回滚后旧表数据必须原样还在")

        # 不修数据再跑一遍：仍失败在 CHECK 上，而不是 table questions__v2 already exists
        with self.assertRaises(sqlite3.IntegrityError):
            db.init_db()
        self.assertNotIn("questions__v2", self._tables())

        con = sqlite3.connect(self.db_path)
        try:
            con.execute("UPDATE questions SET difficulty = 'hard' WHERE id = 'q_bad'")
            con.commit()
        finally:
            con.close()

        db.init_db()
        self.assertEqual(self._version(), db.SCHEMA_VERSION)
        tables = self._tables()
        self.assertNotIn("questions__v2", tables)
        con = sqlite3.connect(self.db_path)
        try:
            migrated = dict(con.execute("SELECT id, difficulty FROM questions"))
            versions = {row[0] for row in con.execute("SELECT schema_version FROM questions")}
            indexes = {row[0] for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'")}
        finally:
            con.close()
        self.assertEqual(migrated, {"q_ok": "L1", "q_bad": "L3"})
        self.assertEqual(versions, {"2.0"})
        for index in ("idx_questions_created_at", "idx_questions_type",
                      "idx_questions_difficulty", "idx_questions_status"):
            self.assertIn(index, indexes)
        stamp = Path(str(self.db_path) + ".pre-v2.bak")
        self.assertTrue(db._backup_is_sound(stamp), "迁移前备份必须是可用库")

    def test_03_empty_old_backup_is_replaced_atomically(self) -> None:
        _seed_v1_db(self.db_path, [("q1", "basic")])
        stamp = Path(str(self.db_path) + ".pre-v2.bak")
        stamp.write_bytes(b"")
        db.init_db()
        self.assertGreater(stamp.stat().st_size, 0)
        self.assertTrue(db._backup_is_sound(stamp))
        con = sqlite3.connect(stamp)
        try:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 1)
        finally:
            con.close()
        self.assertEqual([p.name for p in self.root.iterdir()
                          if p.name.startswith(f".{stamp.name}.")], [])

    def test_04_corrupt_old_backup_is_replaced_atomically(self) -> None:
        _seed_v1_db(self.db_path, [("q1", "basic")])
        stamp = Path(str(self.db_path) + ".pre-v2.bak")
        stamp.write_bytes(b"not a sqlite database")
        db.init_db()
        self.assertTrue(db._backup_is_sound(stamp), "损坏的旧 .bak 必须被有效备份替换")
        con = sqlite3.connect(stamp)
        try:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 1)
        finally:
            con.close()
        self.assertEqual([p.name for p in self.root.iterdir()
                          if p.name.startswith(f".{stamp.name}.")], [])

    def test_05_failed_atomic_replace_cleans_tmp_and_leaves_v1_intact(self) -> None:
        _seed_v1_db(self.db_path, [("q1", "basic")])
        stamp = Path(str(self.db_path) + ".pre-v2.bak")
        with mock.patch.object(db.os, "replace", side_effect=OSError("模拟替换失败")):
            with self.assertRaises(OSError):
                db.init_db()
        self.assertFalse(stamp.exists(), "原子替换失败不得留下半截 .bak")
        self.assertEqual([p.name for p in self.root.iterdir()
                          if p.name.startswith(f".{stamp.name}.")], [],
                         "临时备份文件必须清理干净")
        self.assertEqual(self._version(), 1)
        self.assertNotIn("questions__v2", self._tables())
        con = sqlite3.connect(self.db_path)
        try:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM questions").fetchone()[0], 1)
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
