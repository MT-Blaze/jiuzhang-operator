"""考试层级从 extensions 落 exams.exam_level_id 的回归用例。

批次面板选的层级 ID 在契约里没有格子（``source`` 白名单没有 ``exam_level``，写进去整批
题会「同步后不合契约」被静默跳过），录题插件只能写进
``extensions["org.jiuzhang.editor"]``。题库入口必须优先读这一格，否则
``exams.exam_level_id`` 永远是 NULL——等于老师在面板上白选。

运行：``.venv/Scripts/python.exe -m unittest tests.test_bank_exam_level``
"""

from __future__ import annotations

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

PLUGIN_ID = "org.jiuzhang.bank-engine"
EDITOR_EXTENSION = "org.jiuzhang.editor"
# 种子 EXAM_LEVEL_ROWS：1 全国统考 / 2 省级联考 / 3 省内统考……
PROVINCIAL_LEVEL_ID = 3


def _document(key: str, stem: str, level_slot: dict | None) -> dict:
    """一道能直接过契约校验的选择题；层级只从 extensions 注入，source 里一个字都不放。"""
    document = {
        "schema_version": "1.0",
        "id": f"q_test_{key}",
        "stem_key": f"s_test_{key}",
        "prompt": "",
        "type": "single_choice",
        "stem": stem,
        "difficulty": "L2",
        "options": [
            {"key": "A", "content": "$1$"},
            {"key": "B", "content": "$2$"},
            {"key": "C", "content": "$3$"},
            {"key": "D", "content": "$4$"},
        ],
        "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
        "solution": "由 $x^2-1=0$ 得 $x=\\pm 1$。",
        "source": {"exam_type": "模拟考", "year": 2024},
        "meta": {
            "created_at": "2026-12-05T08:00:00+08:00",
            "updated_at": "2026-12-05T08:00:00+08:00",
            "revision": 1,
            "status": "published",
        },
    }
    if level_slot is not None:
        document["extensions"] = {EDITOR_EXTENSION: level_slot}
    return document


class ExamLevelExtensionTest(unittest.TestCase):
    """入口读 extensions、writer 落外键的整条链路：真库、真写、真查。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (settings.workspace_id, os.environ.get("JZO_DATA_DIR"))
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        settings.workspace_id = None
        self.addCleanup(self._restore_settings)
        self.addCleanup(bank_v2_support.uninstall)
        bank_v2_support.init_bank()
        self.db_path = bank_v2_support.engine_db_path()

    def _restore_settings(self) -> None:
        workspace_id, data_dir = self._saved
        settings.workspace_id = workspace_id
        if data_dir is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = data_dir

    def _exam_level_id(self, question_id: str) -> int | None:
        """题目 → 题干 → 卷：v18 两层模型下唯一合法的取卷路径。"""
        con = sqlite3.connect(self.db_path)
        try:
            row = con.execute(
                "SELECT e.exam_level_id FROM questions q"
                " JOIN stems s ON s.id = q.stem_id"
                " JOIN stem_exams se ON se.stem_id = s.id"
                " JOIN exams e ON e.id = se.exam_id"
                " WHERE q.id = ? ORDER BY e.id DESC",
                (question_id,),
            ).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, f"题目 {question_id} 没有挂上任何卷")
        return None if row[0] is None else int(row[0])

    def test_01_extension_exam_level_id_lands_in_exams_exam_level_id(self) -> None:
        created = bank_v2_support.create_question(
            PLUGIN_ID,
            _document("level_id", "层级 ID 落库题：求 $\\varnothing$ 的子集个数。", {
                "exam_level": "省内统考",
                "exam_level_id": PROVINCIAL_LEVEL_ID,
            }),
        )
        self.assertEqual(self._exam_level_id(created["id"]), PROVINCIAL_LEVEL_ID,
                         "批次面板选的层级 ID 必须落进 exams.exam_level_id")

    def test_02_level_name_alone_still_resolves_by_dictionary(self) -> None:
        """兼容：老草稿只带名字（没有 ID），按字典名字匹配照旧落库。"""
        created = bank_v2_support.create_question(
            PLUGIN_ID,
            _document("level_name", "层级只带名字题：求 $2^{10}$ 的值。",
                      {"exam_level": "省内统考"}),
        )
        self.assertEqual(self._exam_level_id(created["id"]), PROVINCIAL_LEVEL_ID)

    def test_03_dirty_level_id_logs_and_stays_null(self) -> None:
        """字典里没有的 ID：记警告、落 NULL，不抛异常打断整批入库。"""
        with self.assertLogs(level="WARNING") as captured:
            created = bank_v2_support.create_question(
                PLUGIN_ID,
                _document("level_dirty", "脏层级 ID 题：求 $\\sqrt{81}$ 的值。", {
                    "exam_level": "省内统考",
                    "exam_level_id": 999,
                }),
            )
        self.assertIsNone(self._exam_level_id(created["id"]),
                          "字典里没有的层级 ID 只能落 NULL，不能瞎猜")
        self.assertTrue(
            any("999" in line for line in captured.output),
            f"脏 ID 必须留下可排查的日志：{captured.output}",
        )


if __name__ == "__main__":
    unittest.main()
