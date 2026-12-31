"""v18 教材多版本地基契约（沿用 v15 的多版本口径，原 v0.8.2 契约等价改写）。

v18 起题目拆成 ``stems`` + ``questions`` 两层；本文件守的仍是版本/目录/考点并集，
题目侧只按新两层模型各插一行。v15 不再有 ``topics`` / ``node_topic_map`` 那套 v1 表，版本身份搬到
``dim_textbook_versions`` → ``dim_textbooks`` → ``dim_textbook_chapters``，
考点 ``dim_exam_points`` 只按学科归并、**不带 textbook_id**，跨版本共享；
旧 ``tb_`` ID 经 ``legacy_textbook_map`` 稳定换算。守住的底线：

1. **考点是并集**：``dim_exam_points`` 没有 textbook_id 列，考点不属于任何单一版本；
2. **版本目录单挂**：章/节经 ``textbook_id`` 只属于一册，外键与自环 CHECK 生效；
3. **旧 ID 稳定映射**：``legacy_textbook_map`` 一册一行，重启/迁移不重排；
4. **v14→v15 升级无损且幂等**：审核字段、扩展表、旧 ID 映射补齐，题目行数不变；
5. **换教材版本不复制考点**：新版本只加自己的目录与映射行。

原用例 → 新用例映射见各测试 docstring。运行：
``.venv/Scripts/python.exe -m unittest tests.test_bank_multiversion``
"""

from __future__ import annotations

import importlib
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root, settings  # noqa: E402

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
        for name in ("builder", "paths", "legacy_textbook")
    }


def _watch_columns(conn: sqlite3.Connection, table: str) -> set[tuple]:
    info = {row[1]: (row[2], row[3], row[5]) for row in conn.execute(
        f"PRAGMA table_info({table})")}
    fks = {
        (row[3], row[2], row[4], row[5]) for row in conn.execute(
            f"PRAGMA foreign_key_list({table})")
    }
    indexes = {row[1] for row in conn.execute(f"PRAGMA index_list({table})")}
    return {("col", name, *info[name]) for name in info} | {("fk", *item) for item in fks} | {
        ("idx", name) for name in indexes}


class MultiversionSchemaTest(unittest.TestCase):
    """冻结结构本身的口径。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.modules = _engine_modules()
        cls.schema = cls.modules["paths"].schema_path().read_text(encoding="utf-8")

    def test_01_schema_declares_versions_books_chapters_and_union_exam_points(self) -> None:
        """原 #01：并集与版本归属由结构声明，考点不带 textbook_id。"""
        for table in ("dim_textbook_versions", "dim_textbooks",
                      "dim_textbook_chapters", "dim_knowledge_points",
                      "legacy_textbook_map"):
            self.assertIn(f"CREATE TABLE {table}", self.schema)
        # v26 考点链路四表已删；知识点不带 textbook_id，跨版本共享。
        for dropped in ("dim_exam_points", "knowledge_exam_map",
                        "question_exam_map", "exam_focus_nodes"):
            self.assertNotIn(f"CREATE TABLE {dropped}", self.schema)
        knowledge = self.schema.split("CREATE TABLE dim_knowledge_points", 1)[1]
        knowledge = knowledge.split(";", 1)[0]
        self.assertNotIn("textbook_id", knowledge, "知识点是并集，不许绑版本")

    def test_02_engine_layer_knows_the_v18_tables(self) -> None:
        """原 #02：结构守卫和版本号认 v18 新表（含两层题目模型与四类新对象）。"""
        paths = self.modules["paths"]
        builder = self.modules["builder"]
        self.assertEqual(paths.SCHEMA_VERSION, 30)
        for table in ("dim_textbook_versions", "dim_textbooks", "dim_textbook_chapters",
                      "dim_knowledge_points", "legacy_textbook_map",
                      "stems", "stem_options", "stem_exams", "dim_modules",
                      "question_usage", "question_tag_states"):
            self.assertIn(table, builder.BASE_TABLES,
                          f"结构守卫没把 {table} 当必需表，缺表库会被静默打开")
        for table in ("question_options", "question_exams", "question_statistics",
                      "dim_exam_points", "knowledge_exam_map",
                      "question_exam_map", "exam_focus_nodes"):
            self.assertNotIn(table, builder.BASE_TABLES, f"已删除 {table}")

    def test_03_constraints_reject_real_violations(self) -> None:
        """原 #03：真插违规记录必须被拒，CHECK/UNIQUE 不是摆设。"""
        builder = self.modules["builder"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fresh.db"
            builder.build_engine(db_path=path)
            con = sqlite3.connect(path)
            con.execute("PRAGMA foreign_keys = ON")
            try:
                subject = int(con.execute(
                    "SELECT id FROM dict_subjects ORDER BY id LIMIT 1").fetchone()[0])
                con.execute(
                    "INSERT INTO dim_textbook_versions (id, name, code, sort_order, publisher,"
                    " subject_id) VALUES (19001, '测试版A', 'test_a', 0, '', ?)", (subject,))
                con.execute(
                    "INSERT INTO dim_textbooks (id, name, code, sort_order, publisher,"
                    " subject_id, grade_id, version_id, volume_name)"
                    " VALUES (19101, '测试版A·必修一', 'test_a_1', 0, '', ?, NULL, 19001, '必修一')",
                    (subject,))
                # 章节点自环：parent 指向自己必须被 CHECK 拒
                with self.assertRaises(sqlite3.IntegrityError):
                    con.execute(
                        "INSERT INTO dim_textbook_chapters (id, name, code, sort_order,"
                        " textbook_id, parent_id)"
                        " VALUES (19201, 'A章', 'test_a_ch1', 0, 19101, 19201)")
                # 同一册旧 ID 只能映射一次
                con.execute(
                    "INSERT INTO legacy_textbook_map (legacy_id, textbook_id)"
                    " VALUES ('tb_aaaaaaaa', 19101)")
                with self.assertRaises(sqlite3.IntegrityError):
                    con.execute(
                        "INSERT INTO legacy_textbook_map (legacy_id, textbook_id)"
                        " VALUES ('tb_bbbbbbbb', 19101)")
                # 知识点编码全局唯一
                con.execute(
                    "INSERT INTO dim_knowledge_points"
                    " (id, name, code, sort_order, subject_id, parent_id)"
                    " VALUES (19301, '共享知识点', 'kp_00019301', 0, ?, NULL)", (subject,))
                with self.assertRaises(sqlite3.IntegrityError):
                    con.execute(
                        "INSERT INTO dim_knowledge_points"
                        " (id, name, code, sort_order, subject_id, parent_id)"
                        " VALUES (19302, '重复知识点', 'kp_00019301', 1, ?, NULL)", (subject,))
                con.rollback()
            finally:
                con.close()


class UpgradeStructureTest(unittest.TestCase):
    """v14 → v15 升级：无损、幂等、与新建库同构。"""

    def setUp(self) -> None:
        self.modules = _engine_modules()
        self.builder = self.modules["builder"]
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def _fresh(self, name: str = "fresh.db") -> Path:
        path = self.dir / name
        self.builder.build_engine(db_path=path)
        return path

    def _question_count(self, path: Path) -> int:
        con = sqlite3.connect(path)
        try:
            return int(con.execute("SELECT COUNT(*) FROM questions").fetchone()[0])
        finally:
            con.close()

    def test_04_legacy_v14_is_backed_up_and_rebuilt(self) -> None:
        """原 v14→v15 历史迁移层已退役：老库先整库备份，再按当前结构重建，绝不静默覆盖。"""
        path = self._fresh()
        con = sqlite3.connect(path)
        try:
            subject, qtype, difficulty, quality = (
                int(con.execute(f"SELECT id FROM {table} ORDER BY id LIMIT 1").fetchone()[0])
                for table in ("dict_subjects", "dict_question_types",
                              "dict_difficulties", "dict_question_qualities")
            )
            con.execute(
                "INSERT INTO stems (id, subject_id, stem, format_id)"
                " VALUES ('s_v14keep0001', ?, '旧题', ?)",
                (subject, qtype))
            con.execute(
                "INSERT INTO questions (id, stem_id, ordinal, prompt,"
                " difficulty_id, quality_id) VALUES ('q_v14keep0001',"
                " 's_v14keep0001', 1, '', ?, ?)",
                (difficulty, quality))
            con.execute("DROP TABLE question_extensions")
            con.execute("DROP TABLE legacy_textbook_map")
            con.execute("DROP TABLE bank_meta")
            con.execute("PRAGMA user_version = 14")
            con.commit()
        finally:
            con.close()

        report = self.builder.build_engine(db_path=path)
        self.assertTrue(report.created, "v14 历史兼容层已退役，按备份后重建处理")
        backups = list(self.dir.glob(path.name + ".invalid-*.bak"))
        self.assertEqual(1, len(backups), "重建前必须先留 .invalid-*.bak")
        saved = sqlite3.connect(backups[0])
        try:
            self.assertEqual(1, int(saved.execute(
                "SELECT COUNT(*) FROM questions WHERE id = 'q_v14keep0001'"
            ).fetchone()[0]), "备份里必须保留原题")
        finally:
            saved.close()
        con = sqlite3.connect(path)
        try:
            self.assertEqual(self.modules["paths"].SCHEMA_VERSION,
                             int(con.execute("PRAGMA user_version").fetchone()[0]))
            names = {row[0] for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
            for table in ("question_extensions", "legacy_textbook_map", "bank_meta",
                          "stems", "stem_options", "stem_exams"):
                self.assertIn(table, names, f"重建后缺表 {table}")
            books = int(con.execute("SELECT COUNT(*) FROM dim_textbooks").fetchone()[0])
            mapped = int(con.execute(
                "SELECT COUNT(*) FROM legacy_textbook_map").fetchone()[0])
            self.assertEqual(books, mapped, "每册教材都必须有旧 ID 映射")
            self.assertEqual([], con.execute("PRAGMA foreign_key_check").fetchall())
            self.assertEqual("ok", con.execute("PRAGMA integrity_check").fetchone()[0])
        finally:
            con.close()

    def test_05_upgrade_is_idempotent(self) -> None:
        """原 #05：二次运行零改动，不重复叠映射行。"""
        path = self._fresh()
        self.builder.build_engine(db_path=path)
        con = sqlite3.connect(path)
        try:
            first = int(con.execute(
                "SELECT COUNT(*) FROM legacy_textbook_map").fetchone()[0])
            before = self._question_count(path)
        finally:
            con.close()
        second = self.builder.build_engine(db_path=path)
        self.assertFalse(second.created)
        con = sqlite3.connect(path)
        try:
            self.assertEqual(first, int(con.execute(
                "SELECT COUNT(*) FROM legacy_textbook_map").fetchone()[0]))
        finally:
            con.close()
        self.assertEqual(before, self._question_count(path))

    def test_06_migrated_library_is_structurally_identical_to_fresh(self) -> None:
        """原 #06：迁移出的 v15 对象与新建库逐列/逐外键/逐索引同构。"""
        fresh = self._fresh("fresh.db")
        migrated = self._fresh("migrated.db")
        con = sqlite3.connect(migrated)
        try:
            con.execute("DROP TABLE question_extensions")
            con.execute("DROP TABLE legacy_textbook_map")
            con.execute("DROP TABLE bank_meta")
            con.execute("PRAGMA user_version = 14")
            con.commit()
        finally:
            con.close()
        self.builder.build_engine(db_path=migrated)

        for table in ("question_extensions", "legacy_textbook_map", "bank_meta"):
            con_fresh = sqlite3.connect(fresh)
            try:
                expected = _watch_columns(con_fresh, table)
            finally:
                con_fresh.close()
            con_migrated = sqlite3.connect(migrated)
            try:
                actual = _watch_columns(con_migrated, table)
            finally:
                con_migrated.close()
            self.assertEqual(expected, actual, f"{table} 迁移后与新建库结构不一致")

    def test_07_second_textbook_reuses_the_same_knowledge_points(self) -> None:
        """原 #07：新版本接入只加自己的目录与映射，知识点按学科共享、不复制。"""
        path = self._fresh()
        con = sqlite3.connect(path)
        con.execute("PRAGMA foreign_keys = ON")
        try:
            subject = int(con.execute(
                "SELECT id FROM dict_subjects ORDER BY id LIMIT 1").fetchone()[0])
            con.execute(
                "INSERT INTO dim_textbook_versions (id, name, code, sort_order, publisher,"
                " subject_id) VALUES (19002, '测试版B', 'test_b', 0, '', ?)", (subject,))
            con.execute(
                "INSERT INTO dim_textbooks (id, name, code, sort_order, publisher,"
                " subject_id, grade_id, version_id, volume_name)"
                " VALUES (19102, '测试版B·必修一', 'test_b_1', 0, '', ?, NULL, 19002, '必修一')",
                (subject,))
            con.execute(
                "INSERT INTO legacy_textbook_map (legacy_id, textbook_id)"
                " VALUES ('tb_bbbbbbbb', 19102)")
            con.execute(
                "INSERT INTO dim_textbook_chapters (id, name, code, sort_order,"
                " textbook_id, parent_id) VALUES (19202, 'B章', 'test_b_ch1', 0, 19102, NULL)")
            con.execute(
                "INSERT INTO dim_knowledge_points"
                " (id, name, code, sort_order, subject_id, parent_id)"
                " VALUES (19302, '共享知识点乙', 'kp_00019302', 0, ?, NULL)", (subject,))
            con.commit()
            columns = {row[1] for row in con.execute(
                "PRAGMA table_info(dim_knowledge_points)")}
            self.assertNotIn("textbook_id", columns, "知识点是学科并集，不许绑教材版本")
            # 知识点不随第二册教材复制：仍是同一行共享。
            self.assertEqual(1, con.execute(
                "SELECT COUNT(*) FROM dim_knowledge_points WHERE code = 'kp_00019302'"
            ).fetchone()[0])
            self.assertEqual([], con.execute("PRAGMA foreign_key_check").fetchall())
        finally:
            con.close()

    def test_08_unrecognised_structure_is_backed_up_and_rebuilt(self) -> None:
        """原 #08：认不出的老库不硬迁，先留备份再按 v18 重建。"""
        path = self.dir / "wide.db"
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE bank_questions (id TEXT PRIMARY KEY, raw TEXT NOT NULL)")
        con.execute("INSERT INTO bank_questions VALUES ('q_1', '{}')")
        con.execute("PRAGMA user_version = 1")
        con.commit()
        con.close()
        report = self.builder.build_engine(db_path=path)
        self.assertTrue(report.created, "无法迁移的库应重建，而不是硬升级")
        backups = list(self.dir.glob("wide.db.invalid-*.bak"))
        self.assertEqual(1, len(backups), "重建前必须留下 .invalid-*.bak 备份")
        con = sqlite3.connect(path)
        try:
            self.assertEqual(self.modules["paths"].SCHEMA_VERSION,
                             int(con.execute("PRAGMA user_version").fetchone()[0]))
            names = {row[0] for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
            self.assertIn("question_extensions", names)
            self.assertNotIn("bank_questions", names)
        finally:
            con.close()

    def test_09_fresh_build_matches_seed_contract(self) -> None:
        """原 #09（种子对账）：全量种子计数必须与发版清单一致。"""
        path = self._fresh()
        con = sqlite3.connect(path)
        try:
            counts = self.builder.validate_connection(con, require_seeds=True)
        finally:
            con.close()
        self.assertGreater(counts["dict_subjects"], 0)
        self.assertGreater(counts["dim_textbooks"], 0)


if __name__ == "__main__":
    unittest.main()
