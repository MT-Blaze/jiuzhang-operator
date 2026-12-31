"""v21 结构升级：模块字典按高考题型板块重做（10 条），知识点种子整体作废。

钉五条：
1. 模块种子与迁移里冻结的 10 行逐字一致，名称与用户拍板的板块表逐字一致；
2. 新建库走到当前结构版本（v23 起是 23）、dim_modules 10 行、知识点与两张桥表 0 行，教材章节 3519 行；
3. v20 副本 → v21：模块 18→10 行（id 连续 1..10）、知识点与其映射表清零、
   stems.module_id 先摘干净、教材结构一行不动、迁前落 .pre-v21.bak；
4. 迁移账目（删前逐表行数）与夹具一致，integrity / foreign_key 双绿；
5. 二次迁移是空操作，不叠第二份备份，不重跑删写。

运行：.venv/Scripts/python.exe -m unittest tests.test_bank_v21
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
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"
_SAVED_PLUGINS_ENV: str | None = None

# 用户拍板的高考题型板块表（逐字）：顺序即模块排序。
EXPECTED_MODULES: tuple[tuple[str, str], ...] = (
    ("set_logic", "集合与常用逻辑用语"),
    ("function_derivative", "函数与导数"),
    ("trigonometry", "三角函数与解三角形"),
    ("plane_vector", "平面向量"),
    ("sequence", "数列"),
    ("inequality", "等式与不等式"),
    ("solid_geometry", "立体几何"),
    ("analytic_geometry", "解析几何"),
    ("probability_stats", "计数原理与概率统计"),
    ("complex_number", "复数"),
)

# v20 历史字典的三个代表行（只保留被 v21 删掉/改义的 code），只为造旧库。
OLD_MODULE_ROWS: tuple[tuple[int, str, str, int, int], ...] = (
    (2, "function_concept", "函数概念与性质", 2, 2),
    (6, "triangle_solution", "解三角形", 6, 2),
    (18, "new_definition", "新定义与结构不良", 18, 2),
)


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
    names = ("builder", "migrate_v21", "paths", "seeds.module_seed", "service")
    return {name: importlib.import_module(package + "." + name) for name in names}


def _version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def _count(conn: sqlite3.Connection, table: str) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM " + table).fetchone()[0])


def _modules(conn: sqlite3.Connection) -> list[tuple[int, str, str, int, int]]:
    return [
        (int(row[0]), str(row[1]), str(row[2]), int(row[3]), int(row[4]))
        for row in conn.execute(
            "SELECT id, code, name, sort_order, subject_id FROM dim_modules ORDER BY id"
        )
    ]


class ModuleDictionaryTest(unittest.TestCase):
    """10 条板块字典：种子与迁移冻结行一致，名称逐字对得上用户的表。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.modules = _engine_modules()
        cls.paths = cls.modules["paths"]
        cls.builder = cls.modules["builder"]

    def test_01_seed_and_migration_rows_are_identical(self) -> None:
        frozen = self.modules["migrate_v21"].MODULE_ROWS
        seeded = self.modules["seeds.module_seed"].MODULE_ROWS
        self.assertEqual(tuple(seeded), tuple(frozen), "种子与迁移冻结口径必须逐字一致")
        self.assertEqual(10, len(frozen))

    def test_02_codes_and_names_match_the_agreed_board_table(self) -> None:
        MODULE_ROWS = self.modules["migrate_v21"].MODULE_ROWS

        self.assertEqual(
            EXPECTED_MODULES,
            tuple((row[1], row[2]) for row in MODULE_ROWS),
            "模块 code 与名称必须逐字等于用户拍板的板块表",
        )
        self.assertEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
                         [row[0] for row in MODULE_ROWS], "id 必须连续 1..10")
        self.assertEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
                         [row[3] for row in MODULE_ROWS], "sort_order 必须 1..10")
        self.assertEqual({2}, {row[4] for row in MODULE_ROWS}, "模块只属数学（学科 2）")

    def test_03_schema_declares_current_version(self) -> None:
        # v22 起这里跟着 SCHEMA_VERSION 走：schema.sql 的版本号就是单源常量。
        body = self.paths.schema_path().read_text(encoding="utf-8")
        self.assertIn(f"PRAGMA user_version = {self.paths.SCHEMA_VERSION};", body)
        self.assertEqual(30, self.paths.SCHEMA_VERSION)

    def test_04_fresh_build_has_ten_modules_and_empty_knowledge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fresh.db"
            report = self.builder.build_engine(db_path=path)
            self.assertTrue(report.created)
            con = sqlite3.connect(path)
            try:
                self.assertEqual(self.paths.SCHEMA_VERSION, _version(con))
                self.assertEqual(10, _count(con, "dim_modules"))
                self.assertEqual(
                    tuple(EXPECTED_MODULES),
                    tuple((row[1], row[2]) for row in _modules(con)),
                )
                self.assertEqual(0, _count(con, "dim_knowledge_points"))
                self.assertEqual(0, _count(con, "chapter_knowledge_map"))
                self.assertEqual(0, _count(con, "knowledge_module_map"))
                self.assertEqual(3519, _count(con, "dim_textbook_chapters"),
                                 "教材章节结构必须原样保留")
                self.assertEqual("ok", con.execute("PRAGMA integrity_check").fetchone()[0])
                self.assertEqual([], con.execute("PRAGMA foreign_key_check").fetchall())
            finally:
                con.close()


class EditorFallbackTest(unittest.TestCase):
    """前端离线兜底常量必须与 10 条板块表逐字一致（真源仍是引擎 meta）。"""

    def test_editor_module_fallback_matches_the_board_table(self) -> None:
        path = (PLUGIN_SOURCE_DIR / "org.jiuzhang.editor" / "dist" / "core_state.js")
        if not path.is_file():
            self.skipTest("编辑器插件不在当前源码树")
        body = path.read_text(encoding="utf-8")
        block = body.split("var MODULE_FALLBACK = [", 1)[1].split("];", 1)[0]
        pairs = re.findall(r'\{ code: "([a-z_]+)", name: "([^"]+)" \}', block)
        self.assertEqual(list(EXPECTED_MODULES), pairs)


class ModuleOptionsAndEntryTest(unittest.TestCase):
    """录题端的模块下拉只剩 10 项；知识点空着也能手选模块并正确落 stems.module_id。"""

    def setUp(self) -> None:
        self.modules = _engine_modules()
        self.builder = self.modules["builder"]
        self.service = self.modules["service"]
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "entry.db"
        self.builder.build_engine(db_path=self.db_path)

    def test_01_module_options_are_exactly_the_ten_boards(self) -> None:
        items = self.service.modules(subject_id=2, db_path=self.db_path)
        self.assertEqual(list(EXPECTED_MODULES),
                         [(item.code, item.name) for item in items])

    def test_02_no_module_is_offered_for_other_subjects(self) -> None:
        self.assertEqual((), self.service.modules(subject_id=4, db_path=self.db_path),
                         "v21 的 10 个板块只属数学")

    def test_03_manual_module_lands_on_stems_with_empty_knowledge(self) -> None:
        document = {
            "type": "fill_blank",
            "stem": "从 1、2、3 中任取两个数，求积为偶数的概率。",
            "difficulty": "L2",
            "quality": "NORMAL",
            "subject": "数学",
            "answer": {"kind": "expression", "content": "1", "final": "1"},
            "module_code": "probability_stats",
            "stem_key": "k-v21-entry",
        }
        created = self.service.create_question(document, db_path=self.db_path)
        con = sqlite3.connect(self.db_path)
        try:
            row = con.execute(
                "SELECT s.module_id, m.code FROM questions q "
                "JOIN stems s ON s.id = q.stem_id "
                "LEFT JOIN dim_modules m ON m.id = s.module_id WHERE q.id = ?",
                (created.id,),
            ).fetchone()
            self.assertEqual((9, "probability_stats"), (int(row[0]), str(row[1])))
            self.assertEqual(0, _count(con, "question_knowledge_map"),
                             "知识点空表时录题不写知识点关系")
        finally:
            con.close()


class MigrateV21Test(unittest.TestCase):
    """v20 副本 → v21：删旧模块/清知识点/保留教材结构，可重复执行。"""

    def setUp(self) -> None:
        self.modules = _engine_modules()
        self.builder = self.modules["builder"]
        self.migrate = self.modules["migrate_v21"]
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def _make_v20(self, name: str = "v20.db") -> tuple[Path, dict[str, int]]:
        """新建库退回 v20 形状：旧模块字典 + 知识点/映射 + 挂模块的题干。"""
        path = self.dir / name
        self.builder.build_engine(db_path=path)
        con = sqlite3.connect(path)
        con.execute("PRAGMA foreign_keys = ON")
        try:
            con.execute("DELETE FROM dim_modules")
            con.executemany(
                "INSERT INTO dim_modules (id, code, name, sort_order, subject_id) "
                "VALUES (?, ?, ?, ?, ?)",
                OLD_MODULE_ROWS,
            )
            con.executemany(
                "INSERT INTO dim_knowledge_points "
                "(id, name, code, sort_order, subject_id, parent_id) "
                "VALUES (?, ?, ?, ?, 2, ?)",
                [
                    (900001, "函数", "v21_kp_root", 1, None),
                    (900002, "函数的性质", "v21_kp_child", 2, 900001),
                    (900003, "三角恒等变换", "v21_kp_other", 3, None),
                ],
            )
            chapter_id = int(con.execute(
                "SELECT c.id FROM dim_textbook_chapters c "
                "JOIN dim_textbooks b ON b.id = c.textbook_id "
                "WHERE b.subject_id = 2 ORDER BY c.id LIMIT 1"
            ).fetchone()[0])
            con.executemany(
                "INSERT INTO chapter_knowledge_map "
                "(chapter_id, knowledge_point_id, sort_order) VALUES (?, ?, ?)",
                [(chapter_id, 900001, 0), (chapter_id, 900002, 1)],
            )
            con.execute(
                "INSERT INTO knowledge_module_map (module_id, knowledge_point_id, sort_order) "
                "VALUES (2, 900001, 0)"
            )
            con.execute(
                "INSERT INTO stems (id, subject_id, stem, format_id, module_id) "
                "VALUES ('s_v21migrate01', 2, '旧模块标记的题干', 1, 6)"
            )
            con.execute(
                "INSERT INTO questions (id, stem_id, ordinal, prompt, difficulty_id, quality_id) "
                "VALUES ('q_v21migrate01', 's_v21migrate01', 1, '', 2, 2)"
            )
            con.execute(
                "INSERT INTO question_knowledge_map (question_id, knowledge_point_id) "
                "VALUES ('q_v21migrate01', 900003)"
            )
            con.execute("PRAGMA user_version = 20")
            con.commit()
            counts = {
                table: _count(con, table)
                for table in ("dim_modules", "dim_knowledge_points",
                              "chapter_knowledge_map", "knowledge_module_map",
                              "question_knowledge_map", "dim_textbook_chapters",
                              "dim_textbooks", "dim_textbook_versions")
            }
        finally:
            con.close()
        return path, counts

    def test_01_v20_copy_migrates_in_place(self) -> None:
        path, before = self._make_v20()
        report = self.builder.build_engine(db_path=path)
        self.assertFalse(report.created, "合法 v20 库应原地迁移，不该重建")
        self.assertTrue(path.with_name(path.name + ".pre-v21.bak").is_file(),
                        "迁移前必须先落 .pre-v21.bak 备份")
        self.assertIsNotNone(self.migrate.last_report())
        con = sqlite3.connect(path)
        try:
            # builder 会一路升到当前结构版本（v24 起是 24）。
            self.assertEqual(self.modules["paths"].SCHEMA_VERSION, _version(con))
            self.assertEqual(10, _count(con, "dim_modules"))
            self.assertEqual(
                tuple(EXPECTED_MODULES),
                tuple((row[1], row[2]) for row in _modules(con)),
            )
            for table in ("dim_knowledge_points", "chapter_knowledge_map",
                          "knowledge_module_map", "question_knowledge_map"):
                self.assertEqual(0, _count(con, table), table)
            self.assertEqual(0, int(con.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' "
                "AND name = 'knowledge_exam_map'").fetchone()[0]), "v26 已删考点桥表")
            self.assertEqual(0, int(con.execute(
                "SELECT COUNT(*) FROM stems WHERE module_id IS NOT NULL").fetchone()[0]),
                "旧模块号不复用同一含义，题干上的旧标记必须摘掉")
            for table in ("dim_textbook_chapters", "dim_textbooks", "dim_textbook_versions"):
                self.assertEqual(before[table], _count(con, table), table + " 不许动")
            self.assertEqual("ok", con.execute("PRAGMA integrity_check").fetchone()[0])
            self.assertEqual([], con.execute("PRAGMA foreign_key_check").fetchall())
        finally:
            con.close()
        self.assertEqual(before["dim_modules"], 3)
        self.assertEqual(before["dim_knowledge_points"], 3)
        self.assertEqual(before["chapter_knowledge_map"], 2)
        self.assertEqual(before["knowledge_module_map"], 1)
        self.assertEqual(before["question_knowledge_map"], 1)

    def test_02_report_counts_what_was_deleted(self) -> None:
        path, before = self._make_v20("reported.db")
        self.builder.build_engine(db_path=path)
        report = self.migrate.last_report()
        assert report is not None
        self.assertEqual(before["dim_modules"], report.modules_before)
        self.assertEqual(10, report.modules_after)
        self.assertEqual(1, report.stems_module_cleared)
        self.assertEqual(before["dim_knowledge_points"],
                         report.deleted["dim_knowledge_points"])
        self.assertEqual(before["chapter_knowledge_map"],
                         report.deleted["chapter_knowledge_map"])
        self.assertEqual(before["knowledge_module_map"],
                         report.deleted["knowledge_module_map"])
        self.assertEqual(before["dim_textbook_chapters"],
                         report.watch_after["dim_textbook_chapters"])
        self.assertEqual(before["dim_textbook_chapters"],
                         report.watch_before["dim_textbook_chapters"])

    def test_03_sql_error_aborts_instead_of_rebuilding(self) -> None:
        path, before = self._make_v20("abort.db")
        with mock.patch.object(self.migrate, "_replace_modules",
                               side_effect=sqlite3.OperationalError("boom")):
            with self.assertRaises(RuntimeError):
                self.builder.build_engine(db_path=path)
        con = sqlite3.connect(path)
        try:
            self.assertEqual(20, _version(con), "失败后原库必须仍是 v20")
            self.assertEqual(before["dim_modules"], _count(con, "dim_modules"))
            self.assertEqual(before["dim_knowledge_points"],
                             _count(con, "dim_knowledge_points"))
            self.assertEqual(before["chapter_knowledge_map"],
                             _count(con, "chapter_knowledge_map"))
        finally:
            con.close()
        self.assertEqual([], list(self.dir.glob("abort.db.invalid-*.bak")),
                         "删数据迁移失败不许走「备份后重建」那条路")

    def test_04_second_migration_is_a_no_op(self) -> None:
        path, _ = self._make_v20("again.db")
        self.builder.build_engine(db_path=path)
        first = len(list(self.dir.glob(path.name + ".pre-v21.bak*")))
        report = self.migrate.last_report()
        second_report = self.builder.build_engine(db_path=path)
        self.assertFalse(second_report.created)
        second = len(list(self.dir.glob(path.name + ".pre-v21.bak*")))
        self.assertEqual(first, second, "二次迁移不许叠第二份备份")
        self.assertIs(report, self.migrate.last_report(), "空跑不覆盖上一轮账目")
        con = sqlite3.connect(path)
        try:
            self.assertEqual(self.modules["paths"].SCHEMA_VERSION, _version(con))
            self.assertEqual(10, _count(con, "dim_modules"))
            self.assertEqual(0, _count(con, "dim_knowledge_points"))
            self.assertEqual(0, con.execute(
                "SELECT COUNT(*) FROM stems WHERE module_id IS NOT NULL").fetchone()[0])
            # 库已在 v22：再拿 v21 迁移器硬跑就是降级，必须被拒绝。
            with self.assertRaises(RuntimeError):
                self.migrate.upgrade(con)
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
