"""题库引擎派生题源补学校字典号：``_source_from_exam`` 的 school_id / school_ids。

钉两条：

- 卷子上挂了学校（批次元数据里的 sch_ 号落成 ``exam_school_map``）时，从考试派生出来的
  ``source`` 必须同时带 ``school``（校名）、``school_id``（单个）与 ``school_ids``（数组）；
- 形状不合的字典号（历史库里没有 sch_ 形状的 code）静默丢掉，不抛错、也不写进来源对象。

运行：``.venv/Scripts/python.exe -m unittest tests.test_bank_engine_source_school``
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from tests import bank_v2_support  # noqa: E402

PLUGIN_ID = bank_v2_support.PLUGIN_ID
SCHOOL_CODE = "sch_test0001"
BAD_CODE = "weird-code-01"


def _doc(stem: str) -> dict:
    """一道合契约 3.0 的单选题：只换题干就能造出两道不同的题。"""
    return {
        "type": "single_choice",
        "stem_key": "s_srcschool0001",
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
        "solution": "由题意直接代入即得。",
        "source": {
            "exam_type": "一模",
            "year": 2024,
            "paper_title": "学校编码回读探针卷",
            "question_no": "1",
            "school_id": SCHOOL_CODE,
            "school_ids": [SCHOOL_CODE],
        },
    }


class SourceSchoolIdTest(unittest.TestCase):
    """临时工作区 + 真插件引擎；每条用例结束清掉登记能力。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (settings.workspace_id, os.environ.get("JZO_DATA_DIR"),
                       os.environ.get("JZO_PLUGINS_DIR"))
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(bank_v2_support.plugin_source_dir())
        settings.workspace_id = None
        self.addCleanup(self._restore)
        self.service = bank_v2_support.install()
        self.addCleanup(bank_v2_support.uninstall)
        self.db_path = bank_v2_support.engine_db_path()

    def _restore(self) -> None:
        workspace_id, data_dir, plugins = self._saved
        settings.workspace_id = workspace_id
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _insert_school(self, name: str, short_name: str, code: str) -> int:
        con = sqlite3.connect(self.db_path)
        try:
            cursor = con.execute(
                "INSERT INTO dim_schools (name, short_name, code) VALUES (?, ?, ?)",
                (name, short_name, code),
            )
            con.commit()
            return int(cursor.lastrowid)
        finally:
            con.close()

    def _exam_id_of(self, question_id: str) -> int:
        con = sqlite3.connect(self.db_path)
        try:
            row = con.execute(
                "SELECT se.exam_id FROM stem_exams se JOIN questions q "
                "ON q.stem_id = se.stem_id WHERE q.id = ?",
                (question_id,),
            ).fetchone()
            self.assertIsNotNone(row, "题目必须挂上一张卷")
            return int(row[0])
        finally:
            con.close()

    def _drop_source_snapshot(self, question_id: str) -> None:
        """把写题时留下的来源快照抹掉，逼读路径从 stem_exams → exams 现场还原。"""
        con = sqlite3.connect(self.db_path)
        try:
            con.execute(
                "DELETE FROM question_extensions WHERE question_id = ? AND namespace IN (?, ?)",
                (question_id, "org.jiuzhang.bank-engine.source",
                 "org.jiuzhang.bank-engine.sources"),
            )
            con.commit()
        finally:
            con.close()

    def test_01_derived_source_carries_school_name_and_ids(self) -> None:
        self._insert_school("哈尔滨市第三中学", "哈三中", SCHOOL_CODE)
        created = bank_v2_support.create_question(PLUGIN_ID, _doc("学校编码探针题：求 $1+1$。"))
        self._drop_source_snapshot(created["id"])
        loaded = bank_v2_support.get_question(PLUGIN_ID, created["id"])
        source = loaded.get("source") or {}
        print("\n[派生 source]", json.dumps(source, ensure_ascii=False))
        self.assertEqual("哈三中", source.get("school"))
        self.assertEqual(SCHOOL_CODE, source.get("school_id"))
        self.assertEqual([SCHOOL_CODE], source.get("school_ids"))

    def test_02_badly_shaped_school_code_is_dropped_silently(self) -> None:
        self._insert_school("哈尔滨市第三中学", "哈三中", SCHOOL_CODE)
        created = bank_v2_support.create_question(PLUGIN_ID, _doc("脏学校号探针题：求 $2+2$。"))
        self._drop_source_snapshot(created["id"])
        exam_id = self._exam_id_of(created["id"])
        bad_school_id = self._insert_school("编码形状不合的学校", "怪校", BAD_CODE)
        con = sqlite3.connect(self.db_path)
        try:
            con.execute("INSERT INTO exam_school_map (exam_id, school_id) VALUES (?, ?)",
                        (exam_id, bad_school_id))
            con.commit()
        finally:
            con.close()
        loaded = bank_v2_support.get_question(PLUGIN_ID, created["id"])
        source = loaded.get("source") or {}
        print("\n[脏 school 号时派生 source]", json.dumps(source, ensure_ascii=False))
        self.assertEqual([SCHOOL_CODE], source.get("school_ids"), "形状不合的号必须丢掉")
        self.assertNotIn(BAD_CODE, source.get("school_ids") or [])
        self.assertEqual(SCHOOL_CODE, source.get("school_id"))


if __name__ == "__main__":
    unittest.main()
