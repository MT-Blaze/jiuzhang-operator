"""改卷名只保存卷名：不重算/不改动学校、地区、考试层级（2026-12-27 反馈）。

钉住：
- ``name_only: true`` 的 PATCH 只更新 ``display_name``（卷名）与题目 ``paper_title``；
  即使 payload 里顺带塞了别的字段/清空标记，后端也只认卷名，其余字段原样保留；
- 卷名改成含别的学校/地区字样的名字，后端也不解析、不回填、不覆盖已确认值；
- 待审题与已入库题的学校/地区/考试层级/body/source 不随改卷名变动；
- 自动留痕 ``autofill`` 原样保留、不重跑预填。

运行：``.venv/Scripts/python.exe -m unittest tests.test_pending_meta_name_only``
"""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.test_pending_meta_autofill import _AutofillCase  # noqa: E402
from app.core.pending import service  # noqa: E402
from app.core.pending.meta import dictionary, sync_jobs  # noqa: E402

PLUGIN_ID = "org.jiuzhang.bank-engine"
SCHOOL_ID = "sch_7c93522a999"   # 大庆铁人中学（大庆 71）
SCHOOL_REGION = 71


def _question(index: int = 1) -> dict:
    return {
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


class NameOnlySaveTest(_AutofillCase):
    def setUp(self) -> None:
        super().setUp()
        from tests import bank_v2_support as bank
        self.bank = bank
        self.addCleanup(sync_jobs.flush, 10.0)

    def _save(self) -> tuple[str, list[str]]:
        saved = service.save_draft([{"question": _question(1)}, {"question": _question(2)}],
                                   source_name="2024大庆三模数学试题.pdf")
        return str(saved["batch_id"]), [str(item) for item in saved["saved_ids"]]

    def _meta(self, batch_id: str) -> dict:
        return super()._meta(batch_id)

    def _source(self, pending_id: str) -> dict:
        return dict(service.get_pending(pending_id)["question"].get("source") or {})

    def test_name_only_keeps_every_other_field_and_doc_value(self) -> None:
        batch_id, ids = self._save()
        short = dictionary.get_schools([SCHOOL_ID])[0]["short_name"]
        service.set_batch_meta(batch_id, {
            "display_name": "旧卷名 2024大庆三模数学试题",
            "year": 2024, "region": "大庆", "region_id": SCHOOL_REGION,
            "grade": "高三", "grade_id": 12, "exam_type": "模拟考",
            "exam_level": "市级统考", "exam_level_id": 5,
            "school_ids": [SCHOOL_ID], "body": short,
        })
        sync_jobs.flush(10.0)
        approved = service.approve(ids[0], PLUGIN_ID, force=True)
        question_id = approved["question_id"]
        before_meta = self._meta(batch_id)
        before_source = self._source(ids[1])
        before_bank = self.bank.get_question(PLUGIN_ID, question_id)
        self.assertEqual(before_meta.get("school_ids"), [SCHOOL_ID])
        self.assertEqual(before_meta.get("region_id"), SCHOOL_REGION)
        self.assertEqual(before_meta.get("exam_level_id"), 5)
        self.assertEqual(before_source.get("body"), short)

        # 卷名改成完全不同的学校/城市字样，还故意附带别的字段与清空标记：
        # name_only PATCH 只认卷名，其他一律不碰。
        result = service.set_batch_meta(batch_id, {
            "display_name": "哈尔滨市第三中学2025年高考模拟卷",
            "name_only": True,
            "region": "哈尔滨", "region_id": 66,
            "school_ids": [], "school_id": "", "body": "",
            "exam_level": "全国统考", "exam_level_id": 1,
            "cleared_fields": ["body", "region", "exam_level"],
        })
        sync_jobs.flush(10.0)
        after_meta = self._meta(batch_id)
        self.assertEqual(after_meta.get("display_name"), "哈尔滨市第三中学2025年高考模拟卷")
        for key in ("year", "region", "region_id", "grade", "grade_id", "exam_type",
                    "exam_level", "exam_level_id", "school_ids", "school_id", "body"):
            self.assertEqual(after_meta.get(key), before_meta.get(key),
                             "改卷名不许动字段：" + key)
        self.assertEqual(after_meta.get("cleared_fields"), before_meta.get("cleared_fields"),
                         "改卷名不消费/不新增清空标记")
        self.assertEqual(after_meta.get("autofill"), before_meta.get("autofill"),
                         "改卷名不重跑预填、不改预填留痕")
        self.assertNotIn("_name_only", after_meta)
        self.assertNotIn("_name_only", result.get("meta") or {})

        after_source = self._source(ids[1])
        for key in ("paper_title",):
            self.assertEqual(after_source.get(key), "哈尔滨市第三中学2025年高考模拟卷")
        for key in ("region", "school", "school_ids", "school_id", "body",
                    "exam_org_name", "exam_level", "exam_type", "year"):
            self.assertEqual(after_source.get(key), before_source.get(key),
                             "待审题的归属字段不随卷名改变：" + key)
        slot_before = ((service.get_pending(ids[1])["question"].get("extensions") or {})
                       .get("org.jiuzhang.editor") or {})
        self.assertEqual(slot_before.get("region_id"), SCHOOL_REGION)

        after_bank = self.bank.get_question(PLUGIN_ID, question_id)
        self.assertEqual(after_bank["source"].get("paper_title"),
                         "哈尔滨市第三中学2025年高考模拟卷")
        for key in ("region", "school", "school_ids", "school_id", "body",
                    "exam_org_name", "exam_type", "year"):
            self.assertEqual(after_bank["source"].get(key),
                             before_bank["source"].get(key),
                             "已入库题的归属字段不随卷名改变：" + key)
        slot_bank = ((after_bank.get("extensions") or {}).get("org.jiuzhang.editor") or {})
        self.assertEqual(slot_bank.get("region_id"), SCHOOL_REGION)

        # 再点一次/重复改名保持幂等，不回写旧卷名。
        service.set_batch_meta(batch_id, {
            "display_name": "哈尔滨市第三中学2025年高考模拟卷（改）", "name_only": True,
        })
        sync_jobs.flush(10.0)
        again = self._meta(batch_id)
        self.assertEqual(again.get("display_name"), "哈尔滨市第三中学2025年高考模拟卷（改）")
        for key in ("region_id", "school_ids", "exam_level_id", "body"):
            self.assertEqual(again.get(key), before_meta.get(key))

    def test_name_only_does_not_call_prefill_or_parse_filename(self) -> None:
        batch_id, _ids = self._save()
        service.set_batch_meta(batch_id, {
            "display_name": "原卷", "year": 2024, "region": "大庆",
            "region_id": SCHOOL_REGION, "grade": "高三", "grade_id": 12,
            "exam_type": "模拟考", "exam_level": "市级统考", "exam_level_id": 5,
        })
        sync_jobs.flush(10.0)
        before = self._meta(batch_id)
        service.set_batch_meta(batch_id, {
            "display_name": "2025安徽合肥八中高三最后一卷", "name_only": True,
        })
        sync_jobs.flush(10.0)
        after = self._meta(batch_id)
        for key in ("region_id", "school_ids", "body", "exam_level_id",
                    "exam_type_id", "grade_id", "year"):
            self.assertEqual(after.get(key), before.get(key),
                             "后端不许根据新卷名重新猜预填：" + key)
        # 直接只传 display_name 的旧式调用也按「只改卷名」处理。
        service.set_batch_meta(batch_id, {"display_name": "只改卷名的第二次"})
        sync_jobs.flush(10.0)
        direct = self._meta(batch_id)
        self.assertEqual(direct.get("display_name"), "只改卷名的第二次")
        for key in ("region_id", "school_ids", "body", "exam_level_id",
                    "exam_type_id", "grade_id", "year"):
            self.assertEqual(direct.get(key), before.get(key),
                             "只传卷名也不许重算预填：" + key)


if __name__ == "__main__":
    unittest.main()
