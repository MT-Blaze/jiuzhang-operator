"""批次公共元数据的「老师手动明确清空」与学校-地区一致性回归（2026-12-27）。

覆盖：
- 普通空值仍是「没填」：不带 cleared_fields 的空串不清批次字段也不清题目继承字段；
- 显式清空 body（学校简称 / 自由填写）：清掉批次 body / school_id / school_ids，
  并同步清掉待审题与已入库题的 source.body / school / exam_org_name / school_*；
- 显式清空 region / grade / exam_level / exam_type / year / month / semester：
  批次字段与主键、题目根字段 grade 与编辑器扩展主键一起清掉；
- 学校实体所在地是地区权威：只要选了学校，地区按学校实体所在地落；
  显式清空地区时允许留空，绝不填与学校矛盾的地区；
- 显式清空的字段留痕 source=cleared，后续自动预填 / 上一批兜底不许回填。

运行：``.venv/Scripts/python.exe -m unittest tests.test_pending_meta_explicit_clear``
"""

from __future__ import annotations

import json
import sqlite3
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.test_pending_meta_autofill import _AutofillCase  # noqa: E402
from app.core.pending import service  # noqa: E402
from app.core.pending.meta import autofill_store, dictionary, sync_jobs  # noqa: E402

PLUGIN_ID = "org.jiuzhang.bank-engine"
SCHOOL_ID = "sch_7c93522a999"   # 大庆铁人中学，region_id=71 大庆
SCHOOL_REGION = 71
QIQIHAR_REGION = 67
HEILONGJIANG_REGION = 65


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


class ExplicitClearCase(_AutofillCase):
    def setUp(self) -> None:
        super().setUp()
        from tests import bank_v2_support as bank
        self.bank = bank
        self.addCleanup(sync_jobs.flush, 10.0)

    def _save(self, docs: list[dict]) -> tuple[str, list[str]]:
        saved = service.save_draft([{"question": doc} for doc in docs],
                                   source_name="2024齐齐哈尔三模数学试题.pdf")
        return str(saved["batch_id"]), [str(item) for item in saved["saved_ids"]]

    def _source(self, pending_id: str) -> dict:
        return dict(service.get_pending(pending_id)["question"].get("source") or {})

    def _slot(self, pending_id: str) -> dict:
        question = service.get_pending(pending_id)["question"]
        return dict((question.get("extensions") or {}).get("org.jiuzhang.editor") or {})

    def _meta(self, batch_id: str) -> dict:
        return super()._meta(batch_id)

    def _card(self, batch_id: str) -> dict:
        for card in service.batch_list()["batches"]:
            if card["batch_id"] == batch_id:
                return card
        self.fail("找不到批次卡片 " + batch_id)

    def test_01_empty_value_without_marker_is_still_noop(self) -> None:
        batch_id, ids = self._save([_question(1)])
        service.set_batch_meta(batch_id, {"body": "东北育才", "year": 2024,
                                          "exam_level": "市级统考", "exam_type": "模拟考"})
        sync_jobs.flush(10.0)
        self.assertEqual(self._source(ids[0]).get("body"), "东北育才")
        # 普通 PATCH 带空 body、空 school_ids，但没有 cleared_fields：没填不动。
        service.set_batch_meta(batch_id, {"body": "", "school_ids": [], "school_id": ""})
        sync_jobs.flush(10.0)
        self.assertEqual(self._source(ids[0]).get("body"), "东北育才")
        self.assertEqual(self._card(batch_id)["meta"].get("body"), "东北育才")

    def test_02_explicit_clear_body_clears_pending_and_approved(self) -> None:
        batch_id, ids = self._save([
            _question(2, source={
                "paper_title": "旧卷", "body": "东北育才", "school": "东北育才",
                "school_id": "sch_fa94ffb398d", "school_ids": ["sch_fa94ffb398d"],
                "exam_org_name": "东北育才学校", "question_no": "7", "year": 2024,
            }),
            _question(3, source={"question_no": "8", "year": 2024}),
        ])
        service.set_batch_meta(batch_id, {
            "display_name": "2024齐齐哈尔三模数学试题", "year": 2024,
            "exam_type": "模拟考", "exam_level": "市级统考", "body": "东北育才",
        })
        sync_jobs.flush(10.0)
        self.assertEqual(self._source(ids[0]).get("body"), "东北育才")
        approved = service.approve(ids[0], PLUGIN_ID, force=True)
        question_id = approved["question_id"]
        self.assertEqual(self.bank.get_question(PLUGIN_ID, question_id)["source"].get("body"),
                         "东北育才")

        result = service.set_batch_meta(batch_id, {
            "body": "", "school_ids": [], "school_id": "",
            "cleared_fields": ["body"],
        })
        sync_jobs.flush(10.0)
        meta = self._meta(batch_id)
        self.assertEqual(meta.get("body") or "", "")
        self.assertEqual(meta.get("school_ids") or [], [])
        self.assertEqual(meta.get("school_id") or "", "")
        self.assertIn("body", meta.get("cleared_fields") or [])
        self.assertEqual(((meta.get("autofill") or {}).get("fields") or {})
                         .get("body", {}).get("source"), "cleared")
        self.assertEqual(((meta.get("autofill") or {}).get("fields") or {})
                         .get("school", {}).get("source"), "cleared")
        # 另一条待审题也清掉继承字段，私有的 question_no 不动。
        source = self._source(ids[1])
        for key in ("body", "school", "school_id", "school_ids", "exam_org_name"):
            self.assertNotIn(key, source)
        self.assertEqual(source.get("question_no"), "8")
        # 已入库题同步清掉。
        bank_source = self.bank.get_question(PLUGIN_ID, question_id)["source"]
        for key in ("body", "school", "school_id", "school_ids", "exam_org_name"):
            self.assertNotIn(key, bank_source)
        self.assertEqual(result.get("meta", {}).get("body") or "", "")
        # 显式清空后自动预填 / 上一批兜底都不许把旧学校带回来。
        autofill_store.prefill_batch(batch_id, "大庆铁人中学2024-2025学年高一下学期期中考试数学.pdf",
                                     force=True)
        after = self._meta(batch_id)
        self.assertEqual(after.get("body") or "", "")
        self.assertEqual(after.get("school_ids") or [], [])

    def test_03_school_id_clear_removes_ids_and_names(self) -> None:
        batch_id, ids = self._save([_question(4)])
        short = dictionary.get_schools([SCHOOL_ID])[0]["short_name"]
        service.set_batch_meta(batch_id, {
            "school_ids": [SCHOOL_ID], "body": short,
            "region": "齐齐哈尔", "region_id": QIQIHAR_REGION,
            "exam_type": "模拟考", "exam_level": "学校统考", "year": 2024,
        })
        sync_jobs.flush(10.0)
        source = self._source(ids[0])
        self.assertEqual(source.get("school_ids"), [SCHOOL_ID])
        self.assertEqual(source.get("school_id"), SCHOOL_ID)
        self.assertEqual(source.get("body"), short)

        service.set_batch_meta(batch_id, {
            "school_ids": [], "school_id": "", "body": "",
            "cleared_fields": ["school_ids"],
        })
        sync_jobs.flush(10.0)
        meta = self._meta(batch_id)
        self.assertEqual(meta.get("school_ids") or [], [])
        self.assertEqual(meta.get("school_id") or "", "")
        self.assertEqual(meta.get("body") or "", "")
        source = self._source(ids[0])
        for key in ("body", "school", "school_id", "school_ids", "exam_org_name"):
            self.assertNotIn(key, source)

    def test_04_explicit_clear_clears_ids_root_and_extension_fields(self) -> None:
        batch_id, ids = self._save([_question(5)])
        service.set_batch_meta(batch_id, {
            "display_name": "2024年月考数学", "year": 2024, "month": 10,
            "semester": "上学期", "region": "黑龙江", "region_id": HEILONGJIANG_REGION,
            "grade": "高三", "grade_id": 12, "exam_type": "月考", "exam_type_id": 6,
            "exam_level": "学校统考", "exam_level_id": 7,
        })
        sync_jobs.flush(10.0)
        source = self._source(ids[0])
        self.assertEqual(source.get("region"), "黑龙江")
        self.assertEqual(source.get("exam_type"), "月考")
        slot = self._slot(ids[0])
        self.assertEqual(slot.get("region_id"), HEILONGJIANG_REGION)
        self.assertEqual(slot.get("exam_level"), "学校统考")
        self.assertEqual(slot.get("exam_level_id"), 7)

        cleared = ["region", "grade", "exam_type", "exam_level", "year", "month", "semester"]
        service.set_batch_meta(batch_id, {
            "region": "", "region_id": "", "grade": "", "grade_id": "",
            "exam_type": "", "exam_type_id": "", "exam_level": "", "exam_level_id": "",
            "year": "", "month": "", "semester": "",
            "cleared_fields": cleared,
        })
        sync_jobs.flush(10.0)
        meta = self._meta(batch_id)
        for key in ("region", "region_id", "grade", "grade_id", "exam_type",
                    "exam_type_id", "exam_level", "exam_level_id", "year", "month", "semester"):
            self.assertIn(meta.get(key), (None, "", []), key + " 应已清空")
        self.assertEqual(sorted(meta.get("cleared_fields") or []), sorted(cleared))
        source = self._source(ids[0])
        for key in ("region", "exam_type", "year", "month", "semester"):
            self.assertNotIn(key, source)
        question = service.get_pending(ids[0])["question"]
        self.assertNotIn("grade", question)
        slot = self._slot(ids[0])
        for key in ("region_id", "grade_id", "exam_type_id", "exam_level", "exam_level_id"):
            self.assertNotIn(key, slot)

    def test_05_school_entity_location_is_authoritative_over_region(self) -> None:
        batch_id, ids = self._save([_question(6)])
        short = dictionary.get_schools([SCHOOL_ID])[0]["short_name"]
        service.set_batch_meta(batch_id, {
            "school_ids": [SCHOOL_ID], "body": short,
            "region": "齐齐哈尔", "region_id": QIQIHAR_REGION,
            "exam_type": "模拟考", "exam_level": "学校统考", "year": 2024,
        })
        sync_jobs.flush(10.0)
        meta = self._meta(batch_id)
        self.assertEqual(meta.get("region_id"), SCHOOL_REGION,
                         "选了大庆铁人中学，地区应落学校所在地大庆（71），不许留齐齐哈尔")
        card = self._card(batch_id)["meta"]
        self.assertEqual(card.get("region"), "大庆")
        source = self._source(ids[0])
        self.assertEqual(source.get("region"), "大庆")
        self.assertEqual(self._slot(ids[0]).get("region_id"), SCHOOL_REGION)

        # 显式清空地区时，学校可以保留，但地区必须留空，绝不填矛盾值。
        service.set_batch_meta(batch_id, {
            "region": "", "region_id": "", "cleared_fields": ["region"],
        })
        sync_jobs.flush(10.0)
        meta = self._meta(batch_id)
        self.assertIsNone(meta.get("region_id"))
        self.assertEqual(meta.get("region") or "", "")
        source = self._source(ids[0])
        self.assertNotIn("region", source)
        self.assertNotIn("region_id", self._slot(ids[0]))
        self.assertEqual(source.get("school_id"), SCHOOL_ID)

    def test_07_explicit_clear_syncs_approved_region_grade_level(self) -> None:
        batch_id, ids = self._save([_question(7)])
        service.set_batch_meta(batch_id, {
            "display_name": "2024年月考数学", "year": 2024, "month": 10,
            "region": "黑龙江", "region_id": HEILONGJIANG_REGION,
            "grade": "高三", "grade_id": 12, "exam_type": "月考",
            "exam_level": "学校统考", "exam_level_id": 7,
        })
        sync_jobs.flush(10.0)
        approved = service.approve(ids[0], PLUGIN_ID, force=True)
        question_id = approved["question_id"]
        before = self.bank.get_question(PLUGIN_ID, question_id)
        self.assertEqual(before["source"].get("region"), "黑龙江")
        service.set_batch_meta(batch_id, {
            "region": "", "region_id": "", "grade": "", "grade_id": "",
            "exam_level": "", "exam_level_id": "",
            "cleared_fields": ["region", "grade", "exam_level"],
        })
        sync_jobs.flush(10.0)
        after = self.bank.get_question(PLUGIN_ID, question_id)
        self.assertNotIn("region", after.get("source") or {})
        self.assertNotIn("grade", after.get("grade") or "")
        slot = ((after.get("extensions") or {}).get("org.jiuzhang.editor") or {})
        for key in ("region_id", "grade_id", "exam_level", "exam_level_id"):
            self.assertNotIn(key, slot)

    def test_06_prefill_with_school_keeps_region_consistent(self) -> None:
        result = service.create_batch(
            source_name="大庆铁人中学2024-2025学年高一下学期期中考试数学.pdf")
        meta = self._meta(result["batch_id"])
        self.assertEqual(meta.get("school_ids"), [SCHOOL_ID])
        self.assertEqual(meta.get("region_id"), SCHOOL_REGION)
        self.assertNotIn("region", meta, "名称不进库，只有主键")


if __name__ == "__main__":
    unittest.main()
