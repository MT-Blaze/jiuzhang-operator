"""v20 结构升级（现随 v21 收口）：知识点—模块桥表 + 保守回填 + 录题自动带出模块。

v21 起模块字典换成 10 条高考题型板块、知识点种子整体作废（空表），
桥表与回填的读写在老师自建知识点上照旧；本文件断言的是「当前库版本」而不是历史版本。

钉五条：
1. 新建库 user_version 取 paths.SCHEMA_VERSION，knowledge_module_map 是 WITHOUT ROWID
   复合主键桥表，结构守卫（builder.BASE_TABLES）认它；
2. v19 副本 → 当前版本：只多一张桥表、行数一字不差、integrity_check ok、
   迁前落 .pre-v20.bak 与 .pre-v21.bak；
3. 二次迁移是空操作，不叠第二份备份；
4. 回填只认能确定的章节→模块：数字与脚本报告一致，二次执行新增 0 条；
5. 录题：全部知识点唯一指向同一个模块时 stems.module_id 自动带出，
   跨模块留空，老师显式指定优先。

运行：.venv/Scripts/python.exe -m unittest tests.test_bank_v20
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
        for name in ("backfill_v20", "builder", "migrate_v20", "paths", "service")
    }


def _version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def _count(conn: sqlite3.Connection, table: str) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM " + table).fetchone()[0])


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


class SchemaV20Test(unittest.TestCase):
    """v20 桥表结构 + 当前库版本（v21 起版本不再是 20）。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.modules = _engine_modules()
        cls.paths = cls.modules["paths"]
        cls.builder = cls.modules["builder"]

    def test_01_schema_declares_the_bridge_table_and_current_version(self) -> None:
        body = self.paths.schema_path().read_text(encoding="utf-8")
        self.assertIn(f"PRAGMA user_version = {self.paths.SCHEMA_VERSION};", body)
        block = body.split("CREATE TABLE knowledge_module_map", 1)[1].split(";", 1)[0]
        self.assertIn("PRIMARY KEY (module_id, knowledge_point_id)", block)
        self.assertIn("WITHOUT ROWID", block, "桥表与 chapter_knowledge_map 同构")
        self.assertNotIn("chapter_id", block, "章节与模块不直接映射，桥表里没有章节列")
        self.assertIn("ix_knowledge_module_map_knowledge_point", body)

    def test_02_engine_guard_knows_the_new_table(self) -> None:
        self.assertEqual(25, self.paths.SCHEMA_VERSION)
        self.assertEqual(46, len(self.builder.BASE_TABLES))
        self.assertIn("knowledge_module_map", self.builder.BASE_TABLES)

    def test_03_fresh_build_is_current_version_and_has_the_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fresh.db"
            report = self.builder.build_engine(db_path=path)
            self.assertTrue(report.created)
            con = sqlite3.connect(path)
            try:
                self.assertEqual(self.paths.SCHEMA_VERSION, _version(con))
                self.assertIn("knowledge_module_map", _tables(con))
                self.assertEqual(0, _count(con, "knowledge_module_map"))
                sql = con.execute(
                    "SELECT sql FROM sqlite_master WHERE name = 'knowledge_module_map'"
                ).fetchone()[0]
                self.assertIn("WITHOUT ROWID", sql)
                keys = [row[1] for row in con.execute(
                    "PRAGMA table_info(knowledge_module_map)") if row[5]]
                self.assertEqual(["module_id", "knowledge_point_id"], keys)
                self.assertEqual("ok", con.execute("PRAGMA integrity_check").fetchone()[0])
                self.assertEqual([], con.execute("PRAGMA foreign_key_check").fetchall())
            finally:
                con.close()


class MigrateV20Test(unittest.TestCase):
    """v19 副本 → 当前版本：原地迁移、行数不变、留备份、可重复执行。"""

    def setUp(self) -> None:
        self.modules = _engine_modules()
        self.builder = self.modules["builder"]
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def _make_v19(self, name: str = "v19.db") -> tuple[Path, dict[str, int]]:
        """新建库退回 v19 形状：桥表连同索引一起删掉、版本写回 19。"""
        path = self.dir / name
        self.builder.build_engine(db_path=path)
        con = sqlite3.connect(path)
        try:
            counts = {
                table: _count(con, table)
                for table in ("dim_knowledge_points", "chapter_knowledge_map",
                              "dim_modules", "dim_textbook_chapters")
            }
            con.execute("DROP TABLE knowledge_module_map")
            con.execute("PRAGMA user_version = 19")
            con.commit()
        finally:
            con.close()
        return path, counts

    def test_01_v19_copy_migrates_in_place(self) -> None:
        path, counts = self._make_v19()
        report = self.builder.build_engine(db_path=path)
        self.assertFalse(report.created, "合法 v19 库应原地迁移，不该重建")
        self.assertTrue(path.with_name(path.name + ".pre-v20.bak").is_file(),
                        "迁移前必须先落 .pre-v20.bak 备份")
        self.assertTrue(path.with_name(path.name + ".pre-v21.bak").is_file(),
                        "v21 迁移前必须先落 .pre-v21.bak 备份")
        self.assertTrue(path.with_name(path.name + ".pre-v22.bak").is_file(),
                        "v22 迁移前必须先落 .pre-v22.bak 备份")
        self.assertTrue(path.with_name(path.name + ".pre-v23.bak").is_file(),
                        "v23 迁移前必须先落 .pre-v23.bak 备份")
        self.assertTrue(path.with_name(path.name + ".pre-v24.bak").is_file(),
                        "v24 迁移前必须先落 .pre-v24.bak 备份")
        con = sqlite3.connect(path)
        try:
            self.assertEqual(self.modules["paths"].SCHEMA_VERSION, _version(con))
            self.assertIn("knowledge_module_map", _tables(con))
            for table, expected in counts.items():
                self.assertEqual(expected, _count(con, table), table)
            self.assertEqual("ok", con.execute("PRAGMA integrity_check").fetchone()[0])
            self.assertEqual([], con.execute("PRAGMA foreign_key_check").fetchall())
        finally:
            con.close()

    def test_02_second_migration_is_a_no_op(self) -> None:
        path, counts = self._make_v19("again.db")
        self.builder.build_engine(db_path=path)
        first = len(list(self.dir.glob(path.name + ".pre-v2*.bak*")))
        self.builder.build_engine(db_path=path)
        second = len(list(self.dir.glob(path.name + ".pre-v2*.bak*")))
        self.assertEqual(first, second, "二次迁移不许叠第二份备份")
        con = sqlite3.connect(path)
        try:
            self.assertEqual(self.modules["paths"].SCHEMA_VERSION, _version(con))
            for table, expected in counts.items():
                self.assertEqual(expected, _count(con, table), table)
        finally:
            con.close()


class BackfillV20Test(unittest.TestCase):
    """保守回填：只认能确定的章节→模块，其余一律留空，可重复执行。"""

    def setUp(self) -> None:
        self.modules = _engine_modules()
        self.builder = self.modules["builder"]
        self.backfill = self.modules["backfill_v20"]
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "backfill.db"
        self.builder.build_engine(db_path=self.db_path)
        con = sqlite3.connect(self.db_path)
        try:
            # 种子库里本来就有章节挂载：先清干净，回填数字才对得上本用例的夹具。
            con.execute("DELETE FROM chapter_knowledge_map")
            con.execute("DELETE FROM knowledge_module_map")
            con.commit()
            self.math = int(con.execute(
                "SELECT id FROM dict_subjects WHERE code = 'mathematics'").fetchone()[0])
            self.physics = int(con.execute(
                "SELECT id FROM dict_subjects WHERE code = 'physics'").fetchone()[0])
            self.modules_by_code = {
                str(row[1]): int(row[0])
                for row in con.execute("SELECT id, code FROM dim_modules")
            }
        finally:
            con.close()

    def _book(self, con: sqlite3.Connection, subject_id: int, tag: str) -> int:
        con.execute(
            "INSERT INTO dim_textbook_versions (id, name, code, sort_order, publisher,"
            " subject_id) VALUES (?, ?, ?, 0, '', ?)",
            (880000 + subject_id, "回填测试版本" + tag, "v20_" + tag, subject_id),
        )
        con.execute(
            "INSERT INTO dim_textbooks (id, name, code, sort_order, publisher,"
            " subject_id, version_id, volume_name) VALUES (?, ?, ?, 0, '', ?, ?, ?)",
            (881000 + subject_id, "回填测试册" + tag, "v20_book_" + tag, subject_id,
             880000 + subject_id, "必修一"),
        )
        return 881000 + subject_id

    def _chapter(self, con: sqlite3.Connection, book_id: int, cid: int, name: str) -> None:
        con.execute(
            "INSERT INTO dim_textbook_chapters (id, name, code, sort_order,"
            " textbook_id, parent_id) VALUES (?, ?, ?, 0, ?, NULL)",
            (cid, name, "v20_ch_" + str(cid), book_id),
        )

    def _point(self, con: sqlite3.Connection, subject_id: int, pid: int, name: str) -> None:
        con.execute(
            "INSERT INTO dim_knowledge_points (id, name, code, sort_order,"
            " subject_id, parent_id) VALUES (?, ?, ?, 0, ?, NULL)",
            (pid, name, "v20_kp_" + str(pid), subject_id),
        )

    def _link(self, con: sqlite3.Connection, chapter_id: int, point_id: int) -> None:
        con.execute(
            "INSERT INTO chapter_knowledge_map (chapter_id, knowledge_point_id,"
            " sort_order) VALUES (?, ?, 0)",
            (chapter_id, point_id),
        )

    def _fixture(self) -> dict[str, int]:
        """四个章节：能确定的 / 名字认不出模块的 / 命中两个模块的 / 别科章节。"""
        con = sqlite3.connect(self.db_path)
        try:
            con.execute("PRAGMA foreign_keys = ON")
            math_book = self._book(con, self.math, "m")
            physics_book = self._book(con, self.physics, "p")
            self._chapter(con, math_book, 990001, "6.5 三角函数与解三角形")
            self._chapter(con, math_book, 990002, "1.1 空间向量及其运算")
            # 章节名里没有模块全名（解析几何 ≠ 圆锥曲线）：这一章必须弃权，留给老师手选。
            self._chapter(con, math_book, 990003, "8.1 圆锥曲线")
            self._chapter(con, physics_book, 990004, "1. 质点 参考系")
            for pid, name in ((990101, "正弦定理"), (990102, "余弦定理")):
                self._point(con, self.math, pid, name)
                self._link(con, 990001, pid)
            for pid, name in ((990103, "空间向量坐标"), (990104, "空间向量应用")):
                self._point(con, self.math, pid, name)
                self._link(con, 990002, pid)
            self._point(con, self.math, 990105, "椭圆与双曲线")
            self._link(con, 990003, 990105)
            self._point(con, self.physics, 990106, "质点与参考系")
            self._link(con, 990004, 990106)
            con.commit()
        finally:
            con.close()
        return {
            "triangle": self.modules_by_code["trigonometry"],
            "plane_vector": self.modules_by_code["plane_vector"],
            "conic": self.modules_by_code["analytic_geometry"],
            "conic_all": self.modules_by_code["analytic_geometry"],
        }

    def test_01_backfill_only_takes_certain_chapter_module_pairs(self) -> None:
        modules = self._fixture()
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        try:
            report = self.backfill.run(con)
            self.assertEqual(2, report.filled, "只有「解三角形」这一章能确定模块")
            self.assertEqual(0, report.existing)
            self.assertEqual(4, report.skipped_points, "认不出的四行知识点必须留空")
            self.assertEqual(1, report.chapters_matched)
            self.assertEqual(3, report.chapters_skipped)
            self.assertEqual(2, report.table_rows)
            rows = {
                int(row[0]): int(row[1])
                for row in con.execute(
                    "SELECT knowledge_point_id, module_id FROM knowledge_module_map")
            }
            self.assertEqual({990101: modules["triangle"],
                              990102: modules["triangle"]}, rows)
            for point_id in (990103, 990104, 990105, 990106):
                self.assertNotIn(point_id, rows,
                                 "不确定的章节一律不回填（含别科章节与多模块同名的章节）")
        finally:
            con.close()

    def test_02_second_run_adds_nothing(self) -> None:
        self._fixture()
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        try:
            first = self.backfill.run(con)
            second = self.backfill.run(con)
            self.assertEqual(2, first.filled)
            self.assertEqual(0, second.filled, "重复执行必须新增 0 条")
            self.assertEqual(2, second.existing)
            self.assertEqual(first.table_rows, second.table_rows)
            self.assertEqual(first.skipped_points, second.skipped_points)
        finally:
            con.close()

    def test_03_chapter_whose_points_agree_spreads_to_the_rest(self) -> None:
        """「该章节下所有知识点都在同一个模块」这条：老师已确认的那一章，补齐剩余点。"""
        self._fixture()
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            math_book = int(conn.execute(
                "SELECT id FROM dim_textbooks WHERE code = 'v20_book_m'").fetchone()[0])
            self._chapter(conn, math_book, 990005, "9.9 综合复习")
            for pid in (990107, 990108):
                self._point(conn, self.math, pid, "数列综合" + str(pid))
                self._link(conn, 990005, pid)
            sequence = self.modules_by_code["sequence"]
            conn.execute(
                "INSERT INTO knowledge_module_map (module_id, knowledge_point_id,"
                " sort_order) VALUES (?, ?, 0)",
                (sequence, 990107),
            )
            conn.commit()
        finally:
            conn.close()
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        try:
            report = self.backfill.run(con)
            self.assertEqual(3, report.filled, "解三角形两点 + 综合复习的另一点")
            self.assertEqual(1, report.existing, "已挂模块的那一点只计数不重复写")
            mapped = {
                int(row[0]): int(row[1])
                for row in con.execute(
                    "SELECT knowledge_point_id, module_id FROM knowledge_module_map")
            }
            self.assertEqual(self.modules_by_code["sequence"], mapped.get(990108))
            self.assertEqual(self.modules_by_code["sequence"], mapped.get(990107))
            self.assertEqual(4, report.skipped_points, "认不出的四行仍然留空")
        finally:
            con.close()


class AutoModuleOnEntryTest(unittest.TestCase):
    """录题联调：选了模块下的知识点 → 保存 → stems.module_id 自动带出。"""

    def setUp(self) -> None:
        self.modules = _engine_modules()
        self.builder = self.modules["builder"]
        self.service = self.modules["service"]
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "entry.db"
        self.builder.build_engine(db_path=self.db_path)
        con = sqlite3.connect(self.db_path)
        try:
            self.module_ids = {
                str(row[1]): int(row[0])
                for row in con.execute("SELECT id, code FROM dim_modules")
            }
        finally:
            con.close()

    def _document(self, point_codes: list[str], **extra) -> dict:
        document = {
            "type": "fill_blank",
            "stem": "在三角形 ABC 中，已知 a=3，b=4，C=90°，求 c。",
            "difficulty": "L2",
            "quality": "NORMAL",
            "subject": "数学",
            "answer": {"kind": "expression", "content": "5", "final": "5"},
            "knowledge_point_ids": list(point_codes),
            "stem_key": "k-v20-" + str(len(point_codes)),
        }
        document.update(extra)
        return document

    def _stem_module(self, question_id: str) -> int | None:
        con = sqlite3.connect(self.db_path)
        try:
            row = con.execute(
                "SELECT s.module_id FROM stems s JOIN questions q ON q.stem_id = s.id"
                " WHERE q.id = ?",
                (question_id,),
            ).fetchone()
            return None if row is None or row[0] is None else int(row[0])
        finally:
            con.close()

    def _create(self, document: dict) -> str:
        return str(self.service.create_question(document, db_path=self.db_path).id)

    def test_01_single_module_is_brought_out_automatically(self) -> None:
        point = self.service.linkage_add_point_to_module(
            self.module_ids["trigonometry"], "正弦定理", db_path=self.db_path)
        question_id = self._create(self._document([point.code]))
        self.assertEqual(self.module_ids["trigonometry"],
                         self._stem_module(question_id))

    def test_02_cross_module_points_leave_it_empty(self) -> None:
        first = self.service.linkage_add_point_to_module(
            self.module_ids["trigonometry"], "正弦定理", db_path=self.db_path)
        second = self.service.linkage_add_point_to_module(
            self.module_ids["plane_vector"], "平面向量坐标", db_path=self.db_path)
        question_id = self._create(self._document([first.code, second.code]))
        self.assertIsNone(self._stem_module(question_id),
                          "跨模块不许瞎猜：留空让老师自己选")

    def test_03_teacher_choice_wins_over_the_derivation(self) -> None:
        point = self.service.linkage_add_point_to_module(
            self.module_ids["trigonometry"], "正弦定理", db_path=self.db_path)
        question_id = self._create(self._document(
            [point.code], module_code="plane_vector"))
        self.assertEqual(self.module_ids["plane_vector"],
                         self._stem_module(question_id),
                         "老师显式指定的模块优先，不被知识点覆盖")

    def test_04_module_bridge_rows_follow_the_point(self) -> None:
        point = self.service.linkage_add_point_to_module(
            self.module_ids["sequence"], "等差通项", db_path=self.db_path)
        linked = self.service.linkage_module_points(
            self.module_ids["sequence"], db_path=self.db_path)
        self.assertEqual([point.id], [item.id for item in linked])
        counts = {
            item.id: item.point_count
            for item in self.service.linkage_modules(subject_id=2, db_path=self.db_path)
        }
        self.assertEqual(1, counts[self.module_ids["sequence"]])


if __name__ == "__main__":
    unittest.main()
