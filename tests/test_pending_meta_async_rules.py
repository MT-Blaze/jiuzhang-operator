"""批次公共元数据 2026-12-27 拍板规则的回归（P0/P1 + 追加口径）。

覆盖：
- 学科退出批次公共元数据：旧 meta_json 读取忽略、新写入不带、题目按全局学科继承；
- 空值语义：缺失 / 空串 / null / 空数组 = 没填，不覆盖也不清空既有批次与题目字段；
- 批次权威整批覆盖：待审题公共字段以批次最新值为准，题号/题干/题型/难度不动；
- 学校按实体 ID 引用：改字典名后待审与题库题目读侧立刻显示新名称；
- 后台异步同步 + 合并幂等：连续 PATCH 最终只落最后一版，状态可查询；
- 预计算缓存 / 轻量进度接口不返回整份 meta。

运行：.venv/Scripts/python.exe -m unittest tests.test_pending_meta_async_rules
"""

from __future__ import annotations

import copy
import json
import sqlite3
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.test_pending_meta_autofill import _AutofillCase  # noqa: E402
from app.core.pending import service  # noqa: E402
from app.core.pending.meta import dictionary, sync_jobs, workspace_globals  # noqa: E402

PLUGIN_ID = "org.jiuzhang.bank-engine"


def _question(index: int = 1, *, source: dict | None = None) -> dict:
    document = {
        "type": "single_choice",
        "stem": f"第 {index} 题：已知 $x^2 + {index} = 0$，求 $x$ 的值。",
        "difficulty": "L2",
        "options": [
            {"key": "A", "content": "$1$"},
            {"key": "B", "content": "$2$"},
            {"key": "C", "content": "$3$"},
            {"key": "D", "content": "$4$"},
        ],
        "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
        "solution": "由题意可得。",
    }
    if source:
        document["source"] = dict(source)
    return document


class AsyncRulesCase(_AutofillCase):
    def setUp(self) -> None:
        super().setUp()
        from tests import bank_v2_support as bank
        self.bank = bank
        self.addCleanup(sync_jobs.flush, 10.0)
        self._raw_before = (sync_jobs.INLINE_WAIT_SECONDS,)
        self.addCleanup(setattr, sync_jobs, "INLINE_WAIT_SECONDS", self._raw_before[0])

    def _save(self, docs: list[dict]) -> tuple[str, list[str]]:
        saved = service.save_draft([{"question": doc} for doc in docs],
                                   source_name="2024年月考数学.pdf")
        return str(saved["batch_id"]), [str(item) for item in saved["saved_ids"]]

    def _meta_row_batch(self, batch_id: str) -> dict:
        con = sqlite3.connect(str(self._db_path()))
        try:
            row = con.execute(
                "SELECT meta_json, meta_cache_json FROM batches WHERE batch_id = ?",
                (batch_id,),
            ).fetchone()
        finally:
            con.close()
        return {"raw": json.loads(row[0] or "{}"), "cache": row[1] or ""}

    def _db_path(self) -> Path:
        from app.core.pending import db as pending_db
        return pending_db.pending_db_path()

    def _bank_db(self) -> sqlite3.Connection:
        from tests import bank_v2_support
        return sqlite3.connect(str(bank_v2_support.engine_db_path()))

    def _source(self, pending_id: str) -> dict:
        return dict(service.get_pending(pending_id)["question"].get("source") or {})

    def _card(self, batch_id: str) -> dict:
        for card in service.batch_list()["batches"]:
            if card["batch_id"] == batch_id:
                return card
        self.fail("找不到批次卡片 " + batch_id)

    def test_01_subject_leaves_batch_meta_and_questions_inherit_workspace(self) -> None:
        batch_id, ids = self._save([_question(1)])
        meta = self._meta_row_batch(batch_id)
        raw = meta["raw"]
        raw["subject"] = "数学"
        raw["subject_id"] = 2
        con = sqlite3.connect(str(self._db_path()))
        try:
            con.execute("UPDATE batches SET meta_json = ? WHERE batch_id = ?",
                        (json.dumps(raw, ensure_ascii=False), batch_id))
            con.commit()
        finally:
            con.close()
        card = self._card(batch_id)
        self.assertNotIn("subject", card["meta"])
        self.assertNotIn("subject_id", card["meta"])

        result = service.set_batch_meta(batch_id, {
            "grade": "高三", "subject": "物理", "subject_id": 4,
            "exam_level": "学校统考", "exam_type": "月考", "year": 2024,
        })
        self.assertNotIn("subject", result["meta"])
        self.assertNotIn("subject_id", result["meta"])
        saved_raw = self._meta_row_batch(batch_id)["raw"]
        self.assertNotIn("subject", saved_raw)
        self.assertNotIn("subject_id", saved_raw)
        sync_jobs.flush(10.0)

        workspace_globals.remember({"subject_id": 2})
        approved = service.approve(ids[0], PLUGIN_ID, force=True)
        con = self._bank_db()
        try:
            row = con.execute(
                "SELECT s.subject_id FROM stems s JOIN questions q ON q.stem_id = s.id"
                " WHERE q.id = ?", (approved["question_id"],),
            ).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row)
        self.assertEqual(int(row[0]), 2, "题目入库按工作区全局 subject_id 继承学科")

    def test_02_empty_values_never_overwrite_or_clear(self) -> None:
        batch_id, ids = self._save([_question(2, source={
            "paper_title": "旧卷名", "year": 2020, "exam_type": "月考",
            "region": "旧地区", "question_no": "7",
        })])
        service.set_batch_meta(batch_id, {
            "display_name": "2025 新卷名", "year": 2025, "region": "黑龙江",
            "exam_type": "模拟考", "grade": "高三", "exam_level": "学校统考",
        })
        sync_jobs.flush(10.0)
        before = self._card(batch_id)["meta"]
        source_before = self._source(ids[0])
        self.assertEqual(source_before["paper_title"], "2025 新卷名")
        self.assertEqual(source_before["year"], 2025)
        self.assertEqual(source_before["region"], "黑龙江")
        self.assertEqual(source_before["question_no"], "7")

        service.set_batch_meta(batch_id, {
            "region": "", "year": None, "exam_type": "", "grade": "",
            "display_name": "", "school_ids": [], "exam_level": "",
        })
        sync_jobs.flush(10.0)
        after = self._card(batch_id)["meta"]
        source_after = self._source(ids[0])
        for key in ("display_name", "year", "region", "exam_type", "grade", "exam_level"):
            self.assertEqual(after.get(key), before.get(key), "空值不许清空批次字段 " + key)
        for key in ("paper_title", "year", "region", "exam_type"):
            self.assertEqual(source_after.get(key), source_before.get(key),
                             "空值不许清空题目公共字段 " + key)
        self.assertEqual(source_after.get("question_no"), "7")
        self.assertIn("第 2 题", service.get_pending(ids[0])["question"]["stem"])

    def test_03_batch_authority_overwrites_whole_batch_and_keeps_private_fields(self) -> None:
        batch_id, ids = self._save([
            _question(3, source={
                "paper_title": "旧卷", "year": 2019, "exam_type": "月考",
                "region": "旧区", "question_no": "5",
            }),
            _question(4, source={
                "paper_title": "旧卷", "year": 2019, "exam_type": "月考",
                "region": "旧区", "question_no": "6",
            }),
        ])
        service.set_batch_meta(batch_id, {
            "display_name": "2025 联考卷", "year": 2025, "region": "黑龙江",
            "exam_type": "模拟考", "grade": "高三", "exam_level": "学校统考",
        })
        sync_jobs.flush(10.0)
        for pending_id, number in zip(ids, ("5", "6")):
            source = self._source(pending_id)
            self.assertEqual(source["paper_title"], "2025 联考卷")
            self.assertEqual(source["year"], 2025)
            self.assertEqual(source["region"], "黑龙江")
            self.assertEqual(source["exam_type"], "模拟考")
            self.assertEqual(source["question_no"], number)
            question = service.get_pending(pending_id)["question"]
            self.assertEqual(question.get("grade"), "高三")
            self.assertEqual(question["type"], "single_choice")
            self.assertEqual(question["difficulty"], "L2")
            self.assertEqual(len(question["options"]), 4)

        # 模拟老师单题改了公共字段：下一次批次 PATCH 必须整批覆盖回去。
        con = sqlite3.connect(str(self._db_path()))
        try:
            row = con.execute(
                "SELECT doc_json FROM pending_questions WHERE id = ?", (ids[0],)
            ).fetchone()
            doc = json.loads(row[0])
            doc["source"]["year"] = 1999
            doc["source"]["exam_type"] = "单题旧值"
            doc["grade"] = "高一"
            con.execute("UPDATE pending_questions SET doc_json = ? WHERE id = ?",
                        (json.dumps(doc, ensure_ascii=False), ids[0]))
            con.commit()
        finally:
            con.close()
        service.set_batch_meta(batch_id, {"month": 6})
        sync_jobs.flush(10.0)
        source = self._source(ids[0])
        self.assertEqual(source["year"], 2025, "批次权威覆盖单题改过的公共字段")
        self.assertEqual(source["exam_type"], "模拟考")
        self.assertEqual(service.get_pending(ids[0])["question"].get("grade"), "高三")
        self.assertEqual(source["question_no"], "5")

    def test_04_school_is_referenced_by_id_and_rename_derives_everywhere(self) -> None:
        created = dictionary.create_school("哈尔滨市第三中学校", "哈三中", "黑龙江")
        school_id = str(created["school"]["id"])
        batch_id, ids = self._save([_question(5), _question(8)])
        service.set_batch_meta(batch_id, {
            "display_name": "2024 哈三中月考数学", "year": 2024, "region": "黑龙江",
            "exam_type": "月考", "grade": "高三", "exam_level": "学校统考",
            "school_ids": [school_id],
        })
        sync_jobs.flush(10.0)
        source = self._source(ids[0])
        self.assertEqual(source.get("school_id"), school_id)
        self.assertEqual(source.get("school"), "哈三中")
        self.assertEqual(source.get("exam_org_name"), "哈尔滨市第三中学校")
        approved = service.approve(ids[0], PLUGIN_ID, force=True)
        question_id = approved["question_id"]
        before_bank = self.bank.get_question(PLUGIN_ID, question_id)
        self.assertEqual(before_bank["source"].get("school"), "哈三中")
        self.assertEqual(before_bank["source"].get("exam_org_name"), "哈尔滨市第三中学校")

        dictionary.update_school(school_id, "哈尔滨市第三中学（新）", "哈三中新", "黑龙江")
        # 改字典名后：待审题读侧与题库读侧都按 ID 取到新名字，不需要逐题回写。
        source_after = self._source(ids[1])
        self.assertEqual(source_after.get("school"), "哈三中新")
        self.assertEqual(source_after.get("exam_org_name"), "哈尔滨市第三中学（新）")
        after_bank = self.bank.get_question(PLUGIN_ID, question_id)
        self.assertEqual(after_bank["source"].get("school"), "哈三中新")
        self.assertEqual(after_bank["source"].get("exam_org_name"), "哈尔滨市第三中学（新）")
        card_meta = self._card(batch_id)["meta"]
        self.assertEqual(card_meta["school_details"][0]["short_name"], "哈三中新")
        self.assertEqual(card_meta["school_details"][0]["full_name"], "哈尔滨市第三中学（新）")
        self.assertTrue(self._meta_row_batch(batch_id)["cache"], "批展示快照应已落盘缓存")

    def test_05_async_sync_coalesces_to_latest_and_exposes_light_progress(self) -> None:
        batch_id, ids = self._save([_question(6), _question(7)])
        sync_jobs.INLINE_WAIT_SECONDS = 0.0
        first = service.set_batch_meta(batch_id, {
            "display_name": "第一版", "year": 2021, "exam_type": "月考",
            "region": "黑龙江", "grade": "高一", "exam_level": "学校统考",
        })
        service.set_batch_meta(batch_id, {"year": 2022, "region": "大庆"})
        last = service.set_batch_meta(batch_id, {"year": 2023, "region": "哈尔滨"})
        self.assertTrue(first.get("pending_sync") or first.get("sync", {}).get("state") in ("done", "running"))
        self.assertIn("sync", last)
        sync_jobs.flush(10.0)
        status = sync_jobs.status(batch_id)
        self.assertIsNotNone(status)
        self.assertFalse(status["failed"])
        self.assertTrue(status["pending"] is False)
        for pending_id in ids:
            source = self._source(pending_id)
            self.assertEqual(source["year"], 2023, "旧任务不许覆盖新值，最终以最后一版为准")
            self.assertEqual(source["region"], "哈尔滨")
            self.assertEqual(source["paper_title"], "第一版")
        progress = service.batch_progress([batch_id])["batches"]
        self.assertEqual(len(progress), 1)
        self.assertNotIn("meta", progress[0], "轻量进度接口不重复传整份公共元数据")
        self.assertIn("meta_sync", progress[0])
        self.assertEqual(progress[0]["meta_sync"]["state"], "done")



    def test_06_approved_multisource_only_overwrites_matching_paper(self) -> None:
        batch_id, ids = self._save([_question(9, source={"question_no": "4"})])
        service.set_batch_meta(batch_id, {
            "display_name": "本卷数学", "year": 2024, "region": "黑龙江",
            "exam_type": "月考", "grade": "高三", "exam_level": "学校统考",
        })
        sync_jobs.flush(10.0)
        approved = service.approve(ids[0], PLUGIN_ID, force=True)
        qid = approved["question_id"]
        self.bank.update_question(PLUGIN_ID, qid, {}, sources=[{
            "paper_title": "另一张卷", "question_no": "9", "year": 2021,
            "exam_type": "月考",
        }])
        before = self.bank.get_question(PLUGIN_ID, qid)
        service.set_batch_meta(batch_id, {
            "display_name": "本卷数学（改）", "year": 2025, "region": "大庆",
        })
        sync_jobs.flush(10.0)
        after = self.bank.get_question(PLUGIN_ID, qid)
        self.assertEqual(after["stem"], before["stem"])
        self.assertEqual(after["options"], before["options"])
        self.assertEqual(after["answer"], before["answer"])
        self.assertEqual(after["grade"], "高三")
        sources = {item["paper_title"]: item for item in
                   self.bank.question_sources(PLUGIN_ID, qid)["items"]}
        self.assertIn("本卷数学（改）", sources)
        self.assertIn("另一张卷", sources)
        self.assertEqual(sources["本卷数学（改）"].get("year"), 2025)
        self.assertEqual(sources["本卷数学（改）"].get("region"), "大庆")
        self.assertEqual(sources["本卷数学（改）"].get("question_no"), "4")
        self.assertEqual(sources["另一张卷"].get("year"), 2021, "其他卷的来源不许被覆盖")
        self.assertEqual(sources["另一张卷"].get("exam_type"), "月考")
        self.assertEqual(sources["另一张卷"].get("question_no"), "9")

if __name__ == "__main__":
    unittest.main()
