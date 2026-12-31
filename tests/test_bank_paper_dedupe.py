# -*- coding: utf-8 -*-
"""查重合并升级：来源卷判定、批次元数据回退、按来源卷分组与多来源保留。

覆盖：
1. ``compare_papers`` 纯函数边界：全同 / 空值 / 1 项不同 / 2 项不同 / 锚点缺失 /
   同文件 SHA / 同批次 / 全空；
2. 查重组按来源卷分组：同卷聚一组、不同卷分开、批次元数据回退补齐空列、
   跨卷混合统计，pending.db 变化让结果缓存失效；
3. 多来源保留：两张自然键相同但不同卷行的来源关系合并后都保留，多来源副本
   全量并入，不同卷也允许合并；
4. 入库链路：审批把批次号 / 原文件名 / SHA-256 写进 ``exams`` 显式列，老文档
   没写批次号时按卷名唯一匹配回退。

运行：``.venv/Scripts/python.exe -m unittest tests.test_bank_paper_dedupe``
"""

from __future__ import annotations

import importlib
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from tests import bank_v2_support  # noqa: E402

PLUGIN_ID = bank_v2_support.PLUGIN_ID
PLUGIN_SOURCE_DIR = bank_v2_support.plugin_source_dir()


def _doc(qid: str, stem: str, *, grade: str = "高一", source: dict | None = None,
         extensions: dict | None = None) -> dict:
    document = {
        "schema_version": "3.2",
        "type": "single_choice",
        "stem_key": "s_" + qid[2:],
        "prompt": "",
        "stem": stem,
        "difficulty": "L2",
        "grade": grade,
        "options": [{"key": "A", "content": "$1$"}, {"key": "B", "content": "$2$"}],
        "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
        "solution": "略。",
        "extensions": dict(extensions or {}),
    }
    if source:
        document["source"] = dict(source)
    return document


def _pending_db(tmp_dir: str) -> sqlite3.Connection:
    con = sqlite3.connect(str(Path(tmp_dir) / "pending.db"))
    con.execute(
        "CREATE TABLE IF NOT EXISTS batches ("
        "batch_id TEXT PRIMARY KEY, source_name TEXT NOT NULL DEFAULT '', "
        "source_sha256 TEXT NOT NULL DEFAULT '', meta_json TEXT NOT NULL DEFAULT '{}', "
        "created_at TEXT NOT NULL DEFAULT '', source_backup TEXT NOT NULL DEFAULT '')"
    )
    return con


def _put_batch(con: sqlite3.Connection, batch_id: str, meta: dict,
               source_name: str = "", sha: str = "", created_at: str = "") -> None:
    con.execute(
        "INSERT OR REPLACE INTO batches "
        "(batch_id, source_name, source_sha256, meta_json, created_at, source_backup) "
        "VALUES (?, ?, ?, ?, ?, '[]')",
        (batch_id, source_name, sha, json.dumps(meta, ensure_ascii=False),
         created_at or "2026-01-01T00:00:00+08:00"),
    )
    con.commit()


class _BankCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"), os.environ.get("JZO_PLUGINS_DIR"),
                       settings.workspace_id)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        settings.workspace_id = None
        self.addCleanup(self._restore_env)
        self.addCleanup(bank_v2_support.uninstall)
        self.service = bank_v2_support.install(PLUGIN_ID)
        package = self.service.__class__.__module__
        self.paper = importlib.import_module(package + ".bank_engine.compat_paper")
        self.exam_meta = importlib.import_module(package + ".bank_engine.compat_exam_meta")
        self.cache = importlib.import_module(package + ".bank_engine.compat_cache")
        self.cache.invalidate()
        self.db_path = Path(self.tmp.name) / "banks" / f"{PLUGIN_ID}.v2.db"

    def _restore_env(self) -> None:
        data_dir, plugins, workspace = self._saved
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        settings.workspace_id = workspace

    def _create(self, qid: str, stem: str, **kwargs):
        sources = kwargs.pop("sources", None)
        return bank_v2_support.create_question(
            PLUGIN_ID, _doc(qid, stem, **kwargs), sources=sources)

    def _sql(self, statement: str, params: tuple = ()) -> list[sqlite3.Row]:
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        try:
            rows = list(con.execute(statement, params))
            con.commit()
            return rows
        finally:
            con.close()

    def _ids(self):
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        try:
            return {
                "subject": int(con.execute(
                    "SELECT id FROM dict_subjects ORDER BY id LIMIT 1").fetchone()[0]),
                "grade": int(con.execute(
                    "SELECT id FROM dict_grades ORDER BY id LIMIT 1").fetchone()[0]),
                "grade2": int(con.execute(
                    "SELECT id FROM dict_grades ORDER BY id LIMIT 1 OFFSET 1").fetchone()[0]),
                "exam_type": int(con.execute(
                    "SELECT id FROM dict_exam_types ORDER BY id LIMIT 1").fetchone()[0]),
                "level": int(con.execute(
                    "SELECT id FROM dict_exam_levels ORDER BY id LIMIT 1").fetchone()[0]),
                "region": int(con.execute(
                    "SELECT id FROM dim_regions ORDER BY id LIMIT 1").fetchone()[0]),
                "region2": int(con.execute(
                    "SELECT id FROM dim_regions ORDER BY id LIMIT 1 OFFSET 1").fetchone()[0]),
            }
        finally:
            con.close()


class ComparePapersTest(_BankCase):
    def test_01_all_same_and_symmetric(self) -> None:
        left = {"subject": "数学", "grade": "高一", "year": 2024, "exam_type": "月考",
                "exam_level": "学校统考", "region": "黑龙江"}
        right = dict(left, year="2024", subject=" 数 学 ")
        result = self.paper.compare_papers(left, right)
        self.assertEqual(result["verdict"], "same")
        self.assertEqual(result["label"], "同一套卷")
        self.assertEqual(result["confidence"], "definite")
        self.assertEqual(result["differing"], [])
        self.assertEqual(result, self.paper.compare_papers(right, left))

    def test_02_one_difference_is_suspected_same(self) -> None:
        left = {"subject": "数学", "grade": "高一", "year": 2024,
                "exam_type": "月考", "exam_level": "学校统考", "region": "黑龙江"}
        right = dict(left, year=2025)
        result = self.paper.compare_papers(left, right)
        self.assertEqual(result["verdict"], "same")
        self.assertEqual(result["confidence"], "suspected")
        self.assertEqual(result["differing"], ["year"])
        self.assertIn("年份", result["note"])

    def test_03_two_differences_is_different(self) -> None:
        left = {"subject": "数学", "grade": "高一", "year": 2024,
                "exam_type": "月考", "exam_level": "学校统考", "region": "黑龙江"}
        right = dict(left, year=2025, region="吉林")
        result = self.paper.compare_papers(left, right)
        self.assertEqual(result["verdict"], "different")
        self.assertEqual(result["differing"], ["year", "region"])

    def test_04_empty_fields_do_not_veto(self) -> None:
        left = {"subject": "数学", "grade": "高一", "year": 2024}
        right = {"subject": "数学", "grade": "高一", "year": 2024,
                 "exam_type": "期中", "exam_level": "", "region": None}
        result = self.paper.compare_papers(left, right)
        self.assertEqual(result["verdict"], "same", "一方缺失的字段不参与否决")
        self.assertEqual(result["missing"], ["exam_type", "exam_level", "region"])

    def test_05_missing_or_different_anchor_is_different(self) -> None:
        left = {"subject": "数学", "grade": "高一", "year": 2024}
        no_grade = {"subject": "数学", "year": 2024, "exam_type": "月考"}
        self.assertEqual(self.paper.compare_papers(left, no_grade)["reason"],
                         "anchor_missing")
        other_grade = dict(left, grade="高二")
        self.assertEqual(self.paper.compare_papers(left, other_grade)["reason"],
                         "anchor_diff")
        other_subject = dict(left, subject="物理")
        self.assertEqual(self.paper.compare_papers(left, other_subject)["verdict"],
                         "different", "学科不同即便只差 1 项也不算同卷")

    def test_06_same_file_sha_and_same_batch_short_circuit(self) -> None:
        diff = {"subject": "数学", "grade": "高一", "year": 2024, "region": "黑龙江"}
        other = {"subject": "物理", "grade": "高二", "year": 2020, "region": "吉林"}
        same_file = self.paper.compare_papers(
            dict(diff, file_sha256="AB" * 32), dict(other, file_sha256="ab" * 32))
        self.assertEqual(same_file["reason"], "same_file")
        same_batch = self.paper.compare_papers(
            dict(diff, batch_id="B-001"), dict(other, batch_id="B-001"))
        self.assertEqual(same_batch["reason"], "same_batch")

    def test_07_all_empty_is_incomparable_different(self) -> None:
        result = self.paper.compare_papers({}, {})
        self.assertEqual(result["verdict"], "different")
        self.assertEqual(len(result["missing"]), 6)


class PaperGroupingTest(_BankCase):
    def _setup_batch_meta(self):
        con = _pending_db(self.tmp.name)
        _put_batch(con, "B-901", {
            "year": 2024, "region_id": 65, "exam_level_id": 7, "month": 3,
            "semester": "上学期", "subject_id": 2, "grade_id": 10,
            "exam_type_id": 6, "source_name": "【数学】测试卷甲.pdf",
        }, source_name="【数学】测试卷甲", sha="a" * 64)
        con.close()

    def test_01_same_paper_grouped_and_batch_meta_fills_empty_columns(self) -> None:
        self._setup_batch_meta()
        source_a = {"paper_title": "【数学】测试卷甲", "question_no": "1", "year": 2024,
                    "exam_type": "月考", "region": "黑龙江", "school": "大庆实验中学"}
        ext = {"org.jiuzhang.editor": {
            "exam_level_id": 7, "source_batch_id": "B-901",
            "source_file_name": "【数学】测试卷甲.pdf", "source_file_sha256": "a" * 64}}
        first = self._create("q_pa000001", "同卷题 $x+1=2$ 求 $x$。", source=source_a,
                             extensions=ext)
        second = self._create("q_pa000002", "同卷题 $x+1=2$ 求 $x$。", source=source_a)
        # 模拟历史卷：核心列在 exams 上为空，必须回退到批次公共元数据。
        self._sql(
            "UPDATE exams SET region_id = NULL, exam_level_id = NULL, month = NULL, "
            "semester = NULL, file_sha256 = NULL WHERE name = ?",
            ("【数学】测试卷甲",),
        )
        third = self._create(
            "q_pa000003", "同卷题 $x+1=2$ 求 $x$。", grade="高二",
            source={"paper_title": "【数学】测试卷乙", "question_no": "1", "year": 2024,
                    "exam_type": "月考", "region": "吉林", "school": "哈尔滨三中"},
            extensions={"org.jiuzhang.editor": {"exam_level_id": 7}},
        )
        report = self.service.duplicate_groups()
        self.assertEqual(report["group_count"], 1)
        self.assertEqual(report["mixed_paper_group_count"], 1)
        self.assertEqual(report["same_paper_group_count"], 0)
        group = report["groups"][0]
        self.assertEqual(group["paper_classification"], "mixed")
        papers = group["paper_groups"]
        self.assertEqual(len(papers), 2)
        paper_a = next(p for p in papers if p["title"] == "【数学】测试卷甲")
        paper_b = next(p for p in papers if p["title"] == "【数学】测试卷乙")
        reference = next(p for p in papers if p["is_reference"])
        other = paper_b if reference is paper_a else paper_a
        self.assertIn(group["ids"][0], reference["document_ids"],
                      "基准卷组对应组内第一道题（默认保留项）的来源卷")
        self.assertEqual(reference["label"], "同一套卷")
        self.assertEqual(reference["confidence"], "exact")
        self.assertEqual(set(paper_a["document_ids"]), {first["id"], second["id"]})
        self.assertEqual(paper_a["meta"]["subject"], "数学")
        self.assertEqual(paper_a["meta"]["grade"], "高一")
        self.assertEqual(paper_a["meta"]["year"], 2024)
        self.assertEqual(paper_a["meta"]["exam_type"], "月考")
        self.assertEqual(paper_a["meta"]["exam_level"], "学校统考", "层级从批次元数据回退")
        self.assertEqual(paper_a["meta"]["region"], "黑龙江", "地区从批次元数据回退")
        self.assertEqual(paper_a["meta_sources"]["exam_level"], "batch")
        self.assertEqual(paper_a["meta_sources"]["region"], "batch")
        self.assertIn("exam_level", paper_a["fallback_fields"])
        self.assertEqual(other["label"], "不同卷")
        self.assertEqual(other["verdict"], "different")
        self.assertEqual(paper_b["document_ids"], [third["id"]])
        self.assertEqual(paper_b["meta"]["grade"], "高二")
        self.assertIn("grade", other["differing"])

        # 批次元数据改了 → pending.db 指纹变了 → 查重缓存必须失效重算。
        con = _pending_db(self.tmp.name)
        time.sleep(0.02)
        _put_batch(con, "B-901", {
            "year": 2024, "region_id": 65, "exam_level_id": 1, "month": 3,
            "semester": "上学期", "subject_id": 2, "grade_id": 10,
            "exam_type_id": 6, "source_name": "【数学】测试卷甲.pdf",
        }, source_name="【数学】测试卷甲", sha="a" * 64)
        con.close()
        refreshed = self.service.duplicate_groups()
        refreshed_a = next(p for p in refreshed["groups"][0]["paper_groups"]
                           if p["title"] == "【数学】测试卷甲")
        self.assertNotEqual(
            refreshed_a["meta"]["exam_level"], paper_a["meta"]["exam_level"],
            "pending.db 变化后查重结果不能返回旧缓存")

    def test_02_same_metadata_across_two_exam_rows_clusters_as_same_paper(self) -> None:
        base = {"paper_title": "卷丙", "question_no": "1", "year": 2024,
                "exam_type": "月考", "region": "黑龙江", "school": "大庆实验中学"}
        first = self._create("q_pc000001", "聚簇题 $x+2=3$ 求 $x$。", source=base,
                             extensions={"org.jiuzhang.editor": {"exam_level_id": 7}})
        second = self._create("q_pc000002", "聚簇题 $x+2=3$ 求 $x$。",
                              source=dict(base, paper_title="卷丙二", year=2025),
                              extensions={"org.jiuzhang.editor": {"exam_level_id": 7}})
        report = self.service.duplicate_groups()
        group = report["groups"][0]
        papers = group["paper_groups"]
        self.assertEqual(len(papers), 1, "核心字段只差年份的两种卷行按同卷聚成一组")
        paper = papers[0]
        self.assertEqual(paper["label"], "同一套卷")
        self.assertEqual(paper["confidence"], "suspected")
        self.assertEqual(set(paper["titles"]), {"卷丙", "卷丙二"})
        self.assertEqual(set(paper["document_ids"]), {first["id"], second["id"]})
        self.assertEqual(group["paper_classification"], "same")
        self.assertEqual(report["same_paper_group_count"], 1)
        self.assertEqual(report["mixed_paper_group_count"], 0)

    def test_03_multi_source_question_lands_under_main_paper(self) -> None:
        main = {"paper_title": "卷丁", "question_no": "1", "year": 2024,
                "exam_type": "月考", "region": "黑龙江", "school": "大庆实验中学"}
        extra = {"paper_title": "卷戊", "question_no": "9", "year": 2022,
                 "exam_type": "期中"}
        first = self._create("q_pd000001", "多源题 $x+3=4$ 求 $x$。", source=main,
                             sources=[extra],
                             extensions={"org.jiuzhang.editor": {"exam_level_id": 7}})
        second = self._create("q_pd000002", "多源题 $x+3=4$ 求 $x$。", source=main,
                              extensions={"org.jiuzhang.editor": {"exam_level_id": 7}})
        report = self.service.duplicate_groups()
        group = report["groups"][0]
        papers = group["paper_groups"]
        self.assertEqual(len(papers), 1, "只含被归入聚簇的卷，不生成空小组")
        self.assertEqual(papers[0]["title"], "卷丁")
        self.assertEqual(set(papers[0]["document_ids"]), {first["id"], second["id"]})
        self.assertEqual(group["paper_classification"], "same")
        self.assertEqual(group["doc_notes"][first["id"]]["other_titles"], ["卷戊"])

    def test_04_group_without_sources_is_unsourced(self) -> None:
        self._create("q_pe000001", "无源题 $x+4=5$ 求 $x$。")
        self._create("q_pe000002", "无源题 $x+4=5$ 求 $x$。")
        report = self.service.duplicate_groups()
        group = report["groups"][0]
        self.assertEqual(group["paper_classification"], "unsourced")
        self.assertEqual(group["paper_groups"][0]["title"], "未标注来源")
        self.assertEqual(group["paper_groups"][0]["verdict"], "unknown")
        self.assertEqual(report["same_paper_group_count"], 0)
        self.assertEqual(report["mixed_paper_group_count"], 0)


class MergeSourcesTest(_BankCase):
    def _insert_exam(self, name: str, *, stem_subject_id: int, grade_id: int,
                     year: int = 2024, stage: str = "a") -> int:
        ids = self._ids()
        cursor = sqlite3.connect(self.db_path).execute(
            "INSERT INTO exams (name, year, region_id, exam_org_id, exam_level_id, "
            "month, exam_type_id, mock_round, grade_id, semester, subject_id, "
            "file_sha256, file_name, source_batch_id) "
            "VALUES (?, ?, ?, NULL, ?, 1, ?, NULL, ?, NULL, ?, ?, ?, ?)",
            (name, year, ids["region"], ids["level"], ids["exam_type"], grade_id,
             stem_subject_id, stage * 64, name + ".pdf", "B-" + stage.upper()),
        )
        exam_id = int(cursor.lastrowid)
        cursor.connection.commit()
        cursor.connection.close()
        return exam_id

    def _stem_of(self, question_id: str) -> str:
        return str(self._sql(
            "SELECT stem_id FROM questions WHERE id = ?", (question_id,))[0]["stem_id"])

    def _link(self, stem_id: str, exam_id: int, question_no: str) -> None:
        con = sqlite3.connect(self.db_path)
        try:
            con.execute(
                "INSERT OR REPLACE INTO stem_exams (stem_id, exam_id, question_no) "
                "VALUES (?, ?, ?)", (stem_id, exam_id, question_no))
            con.commit()
        finally:
            con.close()

    def _exam_links(self, stem_id: str) -> list[sqlite3.Row]:
        return self._sql(
            "SELECT exam_id, question_no FROM stem_exams WHERE stem_id = ? "
            "ORDER BY exam_id", (stem_id,))

    def test_01_merge_keeps_distinct_exam_rows_with_same_natural_key(self) -> None:
        ids = self._ids()
        first = self._create("q_mg000002", "合并题 $x+5=6$ 求 $x$。")
        second = self._create("q_mg000003", "合并题 $x+5=6$ 求 $x$。")
        stem_first = self._stem_of(first["id"])
        stem_second = self._stem_of(second["id"])
        subject = int(self._sql(
            "SELECT subject_id FROM stems WHERE id = ?", (stem_first,)
        )[0]["subject_id"])
        exam_a = self._insert_exam("同键卷甲", stem_subject_id=subject,
                                   grade_id=ids["grade"], stage="a")
        exam_b = self._insert_exam("同键卷乙", stem_subject_id=subject,
                                   grade_id=ids["grade"], stage="b")
        self._link(stem_first, exam_a, "1")
        self._link(stem_second, exam_b, "2")
        report = self.service.merge_questions(first["id"], [second["id"]])
        self.assertEqual(report["merged"], [second["id"]])
        links = self._exam_links(stem_first)
        self.assertEqual({int(row["exam_id"]) for row in links}, {exam_a, exam_b},
                         "自然键相同的两张卷行的关系都必须保留，不能折叠成一张")
        sources = self.service.question_sources(first["id"])["items"]
        self.assertEqual({item["paper_title"] for item in sources},
                         {"同键卷甲", "同键卷乙"})
        rows = self._sql("SELECT id, name, source_batch_id FROM exams WHERE id IN (?, ?)"
                         " ORDER BY id", (exam_a, exam_b))
        self.assertEqual([(int(row["id"]), row["name"], row["source_batch_id"])
                          for row in rows],
                         [(exam_a, "同键卷甲", "B-A"), (exam_b, "同键卷乙", "B-B")],
                         "合并不得改写原卷行名称/批次")

    def test_02_copy_multi_source_all_exams_survive_and_different_paper_merges(self) -> None:
        ids = self._ids()
        first = self._create("q_mg000011", "多源合并题 $x+6=7$ 求 $x$。")
        second = self._create("q_mg000012", "多源合并题 $x+6=7$ 求 $x$。")
        subject = int(self._sql(
            "SELECT subject_id FROM stems WHERE id = ?", (self._stem_of(first["id"]),)
        )[0]["subject_id"])
        exam_a = self._insert_exam("卷甲", stem_subject_id=subject,
                                   grade_id=ids["grade"], stage="a")
        exam_b = self._insert_exam("卷乙", stem_subject_id=subject,
                                   grade_id=ids["grade2"], stage="b")
        exam_c = self._insert_exam("卷丙", stem_subject_id=subject,
                                   grade_id=ids["grade2"], stage="c")
        self._link(self._stem_of(first["id"]), exam_a, "1")
        self._link(self._stem_of(second["id"]), exam_b, "2")
        self._link(self._stem_of(second["id"]), exam_c, "3")
        report = self.service.merge_questions(first["id"], [second["id"]])
        self.assertEqual(report["questions_after"], 1)
        links = self._exam_links(self._stem_of(first["id"]))
        self.assertEqual({int(row["exam_id"]) for row in links},
                         {exam_a, exam_b, exam_c},
                         "不同卷也允许合并，但主副本的全部来源卷都必须保留")
        sources = self.service.question_sources(first["id"])["items"]
        self.assertEqual({item["paper_title"] for item in sources},
                         {"卷甲", "卷乙", "卷丙"})

    def test_03_create_question_writes_batch_link_and_file_columns(self) -> None:
        created = self._create(
            "q_mg000021", "批次入库题 $x+7=8$ 求 $x$。",
            source={"paper_title": "批次入库卷", "question_no": "1", "year": 2024,
                    "exam_type": "月考", "region": "黑龙江", "school": "大庆实验中学"},
            extensions={"org.jiuzhang.editor": {
                "exam_level_id": 7, "source_batch_id": "B-777",
                "source_file_name": "批次入库卷.pdf",
                "source_file_sha256": "c" * 64}},
        )
        stem = self._stem_of(created["id"])
        rows = self._sql(
            "SELECT e.source_batch_id, e.file_name, e.file_sha256 FROM stem_exams se "
            "JOIN exams e ON e.id = se.exam_id WHERE se.stem_id = ?", (stem,))
        self.assertEqual((rows[0]["source_batch_id"], rows[0]["file_name"],
                          rows[0]["file_sha256"]),
                         ("B-777", "批次入库卷.pdf", "c" * 64))


class ApproveBatchLinkTest(unittest.TestCase):
    """审批入库把 batch_id / 原文件名 / SHA 写进 exams 显式列。"""

    def setUp(self) -> None:
        from tests.test_pending_pool import PoolCase

        self._pool_case = PoolCase("run")
        self._pool_case.setUp()
        self.addCleanup(self._pool_case.doCleanups)
        self.service = self._pool_case.service
        self.db_path = self._pool_case.db_path

    def test_approve_engine_persists_batch_source_on_exam(self) -> None:
        from tests.test_pending_pool import _doc as pool_doc

        document = pool_doc(source={
            "paper_title": "【数学】审批卷", "question_no": "1", "year": 2024,
            "exam_type": "月考", "region": "黑龙江", "school": "大庆实验中学"})
        saved = self.service.save_draft(
            [{"question": document}], source_name="【数学】审批卷.pdf",
            source_sha256="d" * 64)
        self._pool_case._settle_dedupe_threads()
        batch_id = str(saved["batch_id"])
        pending_id = str(saved["saved_ids"][0])
        result = self.service.approve(pending_id, PLUGIN_ID, engine=True)
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        try:
            rows = list(con.execute(
                "SELECT e.source_batch_id, e.file_name, e.file_sha256 FROM stem_exams se "
                "JOIN exams e ON e.id = se.exam_id JOIN questions q ON q.stem_id = se.stem_id "
                "WHERE q.id = ?", (result["question_id"],)))
        finally:
            con.close()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source_batch_id"], batch_id)
        self.assertEqual(rows[0]["file_name"], "【数学】审批卷.pdf")
        self.assertEqual(rows[0]["file_sha256"], "d" * 64)


if __name__ == "__main__":
    unittest.main()
