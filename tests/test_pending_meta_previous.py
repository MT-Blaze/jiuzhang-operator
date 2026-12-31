"""建批兜底：原本空着的公共字段，用最近一个已存在批次的同名字段值填上。

钉四件事：
- 上一批手动填过的年级（如 B-199 的高三），下一批文件名没给年级时自动补上；
- 已识别出的字段、老师手改过的字段绝不被上一批覆盖；
- 学期 / 学年跟着上一批补空，由年份 + 学期推导，不编造；
- 无学期类型（高考 / 模拟考）不借学期 / 月份。

运行：``.venv/Scripts/python.exe -m unittest tests.test_pending_meta_previous``
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests import editor_v2_support  # noqa: F401,E402 - 挂 editor 后端旧路径别名
from tests.test_pending_meta_autofill import _AutofillCase  # noqa: E402
from app.core.pending import service  # noqa: E402
from app.core.pending.meta import autofill_store  # noqa: E402


class PreviousBatchFallbackTest(_AutofillCase):
    def test_01_previous_manual_grade_fills_the_next_blank(self) -> None:
        first = service.create_batch(source_name="2024大庆三模数学原卷.pdf")
        service.set_batch_meta(first["batch_id"], {"grade": "高三", "grade_id": 12})
        second = service.create_batch(source_name="2024年6月月考数学.pdf")
        meta = self._meta(second["batch_id"])
        self.assertEqual(meta.get("grade_id"), 12, "上一批手动填的高三要补到空白的年级")
        trace = meta["autofill"]["fields"]["grade"]
        self.assertEqual(trace["source"], "previous")
        self.assertIn("grade", meta["autofill"]["applied"])
        self.assertEqual(autofill_store.hydrate_names(meta).get("grade"), "高三")
        self.assertEqual(meta.get("month"), 6, "本批识别出的月份不被上一批覆盖")
        self.assertEqual(meta["autofill"]["fields"]["month"]["source"], "filename")

    def test_02_parsed_value_beats_the_previous_batch(self) -> None:
        first = service.create_batch(source_name="2024大庆三模数学原卷.pdf")
        service.set_batch_meta(first["batch_id"], {"grade": "高三", "grade_id": 12})
        second = service.create_batch(source_name="高二数学期末试卷.docx")
        meta = self._meta(second["batch_id"])
        self.assertEqual(meta.get("grade_id"), 11, "文件名认出的高二压过上一批的高三")
        self.assertEqual(meta["autofill"]["fields"]["grade"]["source"], "filename")

    def test_03_a_teacher_edit_on_the_new_batch_is_never_overwritten(self) -> None:
        first = service.create_batch(source_name="2024大庆三模数学原卷.pdf")
        service.set_batch_meta(first["batch_id"], {"grade": "高三", "grade_id": 12})
        second = service.create_batch(source_name="2024年6月月考数学.pdf")
        self.assertEqual(self._meta(second["batch_id"]).get("grade_id"), 12)
        service.set_batch_meta(second["batch_id"], {"grade": "高二", "grade_id": 11})
        autofill_store.prefill_batch(second["batch_id"], "2024年6月月考数学.pdf", force=True)
        after = self._meta(second["batch_id"])
        self.assertEqual(after.get("grade_id"), 11, "老师新改的高二不许被上一批顶回去")
        self.assertEqual(after["autofill"]["fields"]["grade"]["source"], "manual")

    def test_04_semester_and_academic_year_are_borrowed_when_blank(self) -> None:
        service.create_batch(source_name="2022-2023学年高一下学期3月月考数学.pdf")
        second = service.create_batch(source_name="高二数学月考.pdf")
        meta = self._meta(second["batch_id"])
        self.assertEqual(meta.get("year"), 2023)
        self.assertEqual(meta.get("semester"), "下学期")
        self.assertEqual(meta.get("academic_year"), "2022-2023",
                         "上一批的年份 + 学期补齐后照旧推导学年")
        fields = meta["autofill"]["fields"]
        self.assertEqual(fields["year"]["source"], "previous")
        self.assertEqual(fields["semester"]["source"], "previous")

    def test_05_no_semester_type_does_not_borrow_semester_or_month(self) -> None:
        service.create_batch(source_name="2022-2023学年高一下学期3月月考数学.pdf")
        second = service.create_batch(source_name="2024年高考数学新高考I卷.pdf")
        meta = self._meta(second["batch_id"])
        self.assertNotIn("semester", meta, "高考无学期：不借上一批的学期")
        self.assertNotIn("month", meta, "高考无月份：不借上一批的月份")

    def test_06_identity_fields_are_not_borrowed_from_previous_batch(self) -> None:
        """地区 / 学校 / 考试层级是身份字段：上一批是东北育才，这一批是东三省联考，
        不能跨批张冠李戴；识别不出就留空。"""
        from app.core.pending.meta import autofill_previous

        meta = autofill_previous.apply_previous_defaults({}, [{
            "region_id": 71, "region": "大庆", "body": "东北育才",
            "school_id": "sch_x", "school_ids": ["sch_x"],
            "exam_level_id": 7, "exam_level": "学校统考",
            "grade": "高三", "grade_id": 12,
            "exam_type": "模拟考", "exam_type_id": 3,
        }], dicts=None)
        self.assertEqual(meta.get("grade_id"), 12, "年级仍可借上一批")
        for key in ("region_id", "region", "body", "school_id", "school_ids",
                    "exam_level_id", "exam_level"):
            self.assertNotIn(key, meta, "身份字段不许从上一批借：" + key)

    def test_07_level_zero_region_is_left_blank_not_guessed(self) -> None:
        """「东三省」是 level 0 跨省大区，三级联动填不进去：留空，不硬塞 ID。"""
        from app.core.pending.meta import autofill

        fields = {"region": {"value": "东三省", "source": "filename"}}
        dicts = {"regions": [{"id": 370, "name": "东三省", "level": 0}],
                 "grades": [], "subjects": [], "exam_types": [],
                 "exam_levels": [], "schools": []}
        autofill.resolve_ids(fields, dicts, flat="东三省（黑吉辽蒙）2025届高三三模数学.pdf")
        self.assertIsNone(fields["region"].get("id"))
        self.assertEqual(fields["region"].get("value"), "")
        self.assertEqual(fields["region"].get("id_source"), "unmatched")


if __name__ == "__main__":
    unittest.main()
