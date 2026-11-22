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


if __name__ == "__main__":
    unittest.main()
