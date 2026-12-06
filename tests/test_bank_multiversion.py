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
                      "dim_textbook_chapters", "dim_exam_points",
                      "legacy_textbook_map"):
            self.assertIn(f"CREATE TABLE {table}", self.schema)
        exam_points = self.schema.split("CREATE TABLE dim_exam_points", 1)[1]
        exam_points = exam_points.split(";", 1)[0]
        self.assertNotIn("textbook_id", exam_points, "考点是并集，不许绑版本")

    def test_02_engine_layer_knows_the_v18_tables(self) -> None:
        """原 #02：结构守卫和版本号认 v18 新表（含两层题目模型与四类新对象）。"""
        paths = self.modules["paths"]
        builder = self.modules["builder"]
        self.assertEqual(paths.SCHEMA_VERSION, 24)
        for table in ("dim_textbook_versions", "dim_textbooks", "dim_textbook_chapters",
                      "dim_exam_points", "legacy_textbook_map",
                      "stems", "stem_options", "stem_exams", "dim_modules",
                      "question_usage", "question_tag_states"):
            self.assertIn(table, builder.BASE_TABLES,
                          f"结构守卫没把 {table} 当必需表，缺表库会被静默打开")
        for table in ("question_options", "question_exams", "question_statistics"):
            self.assertNotIn(table, builder.BASE_TABLES, f"v18 已删除 {table}")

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
                # 考点编码全局唯一
                con.execute(
                    "INSERT INTO dim_exam_points (id, name, code, sort_order, subject_id)"
                    " VALUES (19301, '共享考点', 'tp_kx00019301', 0, ?)", (subject,))
                with self.assertRaises(sqlite3.IntegrityError):
                    con.execute(
                        "INSERT INTO dim_exam_points (id, name, code, sort_order, subject_id)"
                        " VALUES (19302, '重复考点', 'tp_kx00019301', 1, ?)", (subject,))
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

    def test_04_upgrade_backfills_v15_objects_without_losing_rows(self) -> None:
        """原 #04：升级不丢题，补齐扩展表与旧 ID 映射，版本最后才写。"""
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
            before = int(con.execute("SELECT COUNT(*) FROM questions").fetchone()[0])
        finally:
            con.close()

        report = self.builder.build_engine(db_path=path)
        self.assertFalse(report.created, "合法 v14 库应原地升级，不该重建")
        con = sqlite3.connect(path)
        try:
            self.assertEqual(self.modules["paths"].SCHEMA_VERSION,
                             int(con.execute("PRAGMA user_version").fetchone()[0]))
            names = {row[0] for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
            for table in ("question_extensions", "legacy_textbook_map", "bank_meta",
                          "stems", "stem_options", "stem_exams"):
                self.assertIn(table, names, f"升级后缺表 {table}")
            columns = {row[1] for row in con.execute("PRAGMA table_info(questions)")}
            for column in ("status", "revision", "author", "schema_version"):
                self.assertIn(column, columns)
            self.assertEqual(before, int(con.execute(
                "SELECT COUNT(*) FROM questions").fetchone()[0]), "升级改变了题目行数")
            books = int(con.execute("SELECT COUNT(*) FROM dim_textbooks").fetchone()[0])
            mapped = int(con.execute("SELECT COUNT(*) FROM legacy_textbook_map").fetchone()[0])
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

    def test_07_second_textbook_reuses_the_same_exam_points(self) -> None:
        """原 #07：新版本接入只加自己的目录与映射，考点零复制。"""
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
                "INSERT INTO dim_exam_points (id, name, code, sort_order, subject_id)"
                " VALUES (19302, '共享考点乙', 'tp_kx00019302', 0, ?)", (subject,))
            con.commit()
            self.assertEqual(19302, con.execute(
                "SELECT MAX(id) FROM dim_exam_points").fetchone()[0])
            # 考点总数由两本教材共享，不随版本增加而复制
            self.assertEqual(1, con.execute(
                "SELECT COUNT(*) FROM dim_exam_points WHERE code LIKE 'tp_kx000193%'"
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


class TopicVersionScopeTest(unittest.TestCase):
    """大纲树按教材版本过滤：目录节点分版本，考点并集照常出现。"""

    TB_A = "tb_aaaaaaaa"
    TB_B = "tb_bbbbbbbb"

    def setUp(self) -> None:
        from tests import bank_v2_support  # noqa: PLC0415

        self.bank = bank_v2_support
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (settings.workspace_id, os.environ.get("JZO_DATA_DIR"))
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        settings.workspace_id = None
        self.addCleanup(self._restore_settings)
        self.addCleanup(bank_v2_support.uninstall)
        bank_v2_support.init_bank()
        self.path = Path(self.tmp.name) / "banks" / f"{PLUGIN_ID}.v2.db"
        con = sqlite3.connect(self.path)
        con.execute("PRAGMA foreign_keys = ON")
        try:
            subject = int(con.execute(
                "SELECT id FROM dict_subjects ORDER BY id LIMIT 1").fetchone()[0])
            con.executemany(
                "INSERT INTO dim_textbook_versions (id, name, code, sort_order, publisher,"
                " subject_id) VALUES (?, ?, ?, ?, '', ?)",
                [(19001, "测试版A", "test_a", 0, subject),
                 (19002, "测试版B", "test_b", 1, subject)],
            )
            con.executemany(
                "INSERT INTO dim_textbooks (id, name, code, sort_order, publisher, subject_id,"
                " grade_id, version_id, volume_name) VALUES (?, ?, ?, ?, '', ?, NULL, ?, ?)",
                [(19101, "人教A版·必修一", "test_a_1", 0, subject, 19001, "必修一"),
                 (19102, "苏教版·必修一", "test_b_1", 1, subject, 19002, "必修一")],
            )
            con.executemany(
                "INSERT INTO legacy_textbook_map (legacy_id, textbook_id) VALUES (?, ?)",
                [(self.TB_A, 19101), (self.TB_B, 19102)],
            )
            con.executemany(
                "INSERT INTO dim_textbook_chapters (id, name, code, sort_order, textbook_id,"
                " parent_id) VALUES (?, ?, ?, ?, ?, NULL)",
                [(19201, "A章", "test_a_ch1", 0, 19101),
                 (19202, "B章", "test_b_ch1", 0, 19102)],
            )
            # 共享考点不挂任何章节：跨版本并集
            con.execute(
                "INSERT INTO dim_exam_points (id, name, code, sort_order, subject_id)"
                " VALUES (19301, '共享考点', 'tp_kx00019301', 0, ?)", (subject,))
            con.commit()
        finally:
            con.close()

    def _restore_settings(self) -> None:
        workspace_id, data_dir = self._saved
        settings.workspace_id = workspace_id
        if data_dir is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = data_dir

    def test_01_root_list_follows_selected_textbook(self) -> None:
        """原 TopicScope#01：选了版本只看该版本目录，不选则全列。"""
        only_a = self.bank.topics(PLUGIN_ID, textbook_id=self.TB_A)
        self.assertEqual([item["name"] for item in only_a], ["人教A版·必修一"])
        self.assertEqual(only_a[0]["textbook_id"], self.TB_A)
        only_b = self.bank.topics(PLUGIN_ID, textbook_id=self.TB_B)
        self.assertEqual([item["name"] for item in only_b], ["苏教版·必修一"])
        everything = {item["name"] for item in self.bank.topics(PLUGIN_ID)}
        self.assertIn("人教A版·必修一", everything)
        self.assertIn("苏教版·必修一", everything)
        books = self.bank.textbooks(PLUGIN_ID)
        default_id = next(item["id"] for item in books if item["is_default"])
        self.assertIn(default_id, {item["id"] for item in books})

    def test_02_search_keeps_shared_exam_points_but_hides_other_version_outline(self) -> None:
        """原 TopicScope#02：共享考点换版本仍命中，别的版本目录不串台。"""
        shared_a = self.bank.topics(PLUGIN_ID, search="共享", textbook_id=self.TB_A)
        shared_b = self.bank.topics(PLUGIN_ID, search="共享", textbook_id=self.TB_B)
        self.assertEqual([item["name"] for item in shared_a], ["共享考点"])
        self.assertEqual([item["name"] for item in shared_b], ["共享考点"],
                         "考点是并集，不属于任何单一版本，换版本搜索仍应命中")
        self.assertEqual(self.bank.topics(PLUGIN_ID, search="B章", textbook_id=self.TB_A), [])
        self.assertEqual([item["name"] for item in self.bank.topics(
            PLUGIN_ID, search="B章", textbook_id=self.TB_B)], ["B章"])

    def test_03_invalid_textbook_id_is_rejected(self) -> None:
        """原 TopicScope#03。"""
        from jzo_plugin_sdk.errors import BankError  # noqa: PLC0415

        with self.assertRaises(BankError):
            self.bank.topics(PLUGIN_ID, textbook_id="tb_zzzzzzzz")

    def test_04_search_is_literal_not_pinyin(self) -> None:
        """原 TopicScope#04 的 v15 口径：只认原文子串，不再做首字母检索。"""
        self.assertEqual(self.bank.topics(PLUGIN_ID, search="gx"), [],
                         "v15 大纲搜索不再认拼音首字母")
        self.assertEqual(self.bank.topics(PLUGIN_ID, search="zhang"), [])
        self.assertEqual([item["name"] for item in self.bank.topics(
            PLUGIN_ID, search="共享")], ["共享考点"])


if __name__ == "__main__":
    unittest.main()
