"""批次公共元数据预填：文件名 → 值 + 字典 ID + 每字段来源，建批次那一刻落库。

钉六条：
- 学年区间 → 考试实际发生的自然年（下学期跨年取结束年；无月无学期取起始年并标「猜」）；
- 月份 / 学期 / 年份自洽：月份说了算，冲突时学期降级成「猜」并记 warning；
- 认出来的名字要带真字典 ID（年级 / 学科 / 考试类型 / 地区），字典里没有就留空；
- 建批次即落 meta_json，老师点进这一批面板直接读现成的值；
- 幂等：预填过一次的批次不重跑；
- 不覆盖：老师改过的字段（source=manual）以后任何自动值都不许再碰。

运行：``.venv/Scripts/python.exe -m unittest tests.test_pending_meta_autofill``
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from tests import bank_v2_support  # noqa: E402
from tests import editor_v2_support  # noqa: F401,E402  - 挂 editor 后端的旧路径别名

from app.core.pending import service  # noqa: E402
from app.core.pending.meta import autofill, autofill_store  # noqa: E402

DICT_NAMES = {
    "grades": ["高一", "高二", "高三"],
    "subjects": ["语文", "数学", "英语", "物理", "化学"],
    "regions": ["全国", "黑龙江", "大庆", "哈尔滨"],
}


class _AutofillCase(unittest.TestCase):
    """临时工作区 + 真插件引擎：预填查的是真字典，不 mock 任何 ID。"""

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
        autofill_store._DICT_DATA = None
        autofill_store._DICT_AT = 0.0

    def _restore(self) -> None:
        workspace_id, data_dir, plugins = self._saved
        settings.workspace_id = workspace_id
        for key, value in (("JZO_DATA_DIR", data_dir), ("JZO_PLUGINS_DIR", plugins)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _meta(self, batch_id: str) -> dict:
        from app.core.pending import db as pending_db

        text = pending_db.pending_db_path()
        con = sqlite3.connect(str(text))
        try:
            row = con.execute(
                "SELECT meta_json FROM batches WHERE batch_id = ?", (batch_id,)
            ).fetchone()
        finally:
            con.close()
        return json.loads(row[0] or "{}")


class ParseTest(unittest.TestCase):
    """纯函数：不碰库、不碰引擎，一眼看得出每个字段是从文件名哪一段来的。"""

    def _parse(self, name: str, moment: datetime | None = None) -> dict:
        parsed = autofill.parse_source_name(name, dict_names=DICT_NAMES, file_time=moment)
        return {key: (value["value"], value["source"])
                for key, value in parsed["fields"].items()}

    def test_01_academic_year_follows_the_real_exam_year(self) -> None:
        # 大连实验中学这卷：2022-2023 学年 + 下学期 → 考在 2023 年。
        found = self._parse("大庆实验中学2022-2023学年高一下学期阶段考试.docx")
        self.assertEqual(found["year"], (2023, "filename"))
        self.assertEqual(found["semester"], ("下学期", "filename"))
        self.assertEqual(found["grade"], ("高一", "filename"))
        self.assertEqual(found["region"], ("大庆", "filename"))
        self.assertEqual(found["school"], ("大庆实验中学", "filename"))

    def test_02_month_wins_over_semester_and_marks_the_guess(self) -> None:
        # 下学期 + 3 月：月份与学期一致，年份取结束年。
        found = self._parse("2022-2023学年 高一下学期 3月月考.docx")
        self.assertEqual(found["year"], (2023, "filename"))
        self.assertEqual(found["semester"], ("下学期", "filename"))
        self.assertEqual(found["month"], (3, "filename"))
        # 上学期 + 12 月：年份取起始年。
        found = self._parse("2022-2023学年 高一上学期 12月月考.docx")
        self.assertEqual(found["year"], (2022, "filename"))
        self.assertEqual(found["semester"], ("上学期", "filename"))
        # 1 月仍算上学期（跨年），年份要落到结束年。
        found = self._parse("2022-2023学年 高一 1月期末.docx")
        self.assertEqual(found["year"], (2023, "filename"))
        self.assertEqual(found["semester"], ("上学期", "filename"))
        self.assertEqual(found["month"], (1, "filename"))

    def test_03_conflicting_semester_is_downgraded_not_trusted(self) -> None:
        parsed = autofill.parse_source_name(
            "2022-2023学年 高一上学期 5月月考.docx", dict_names=DICT_NAMES)
        fields = parsed["fields"]
        self.assertEqual(fields["month"]["value"], 5)
        self.assertEqual(fields["semester"]["value"], "下学期", "以月份为准")
        self.assertEqual(fields["semester"]["source"], "filename-guess")
        self.assertEqual(fields["year"]["value"], 2023)
        self.assertTrue(parsed["warnings"], "冲突要留下话")

    def test_04_year_span_without_month_is_marked_as_guess(self) -> None:
        found = self._parse("2022-2023学年高一阶段考试.docx")
        self.assertEqual(found["year"], (2022, "filename-guess"))
        self.assertEqual(found["semester"], ("下学期", "filename")) if "semester" in found else None

    def test_05_grad_year_is_the_graduation_year(self) -> None:
        found = self._parse("XX市2024届高三第一次模拟考试.pdf")
        self.assertEqual(found["year"], (2023, "filename-guess"))
        self.assertEqual(found["grade"], ("高三", "filename"))
        self.assertEqual(found["exam_type"], ("模拟考", "filename"))
        self.assertEqual(found["mock_round"], (1, "filename"))

    def test_06_no_year_falls_back_to_file_time_with_a_warning(self) -> None:
        parsed = autofill.parse_source_name(
            "高二数学期末试卷.docx", dict_names=DICT_NAMES,
            file_time=datetime(2024, 7, 1))
        self.assertEqual(parsed["fields"]["year"]["value"], 2024)
        self.assertEqual(parsed["fields"]["year"]["source"], "file-time")
        self.assertTrue(parsed["warnings"])

    def test_07_file_time_cross_check_flags_a_suspicious_year(self) -> None:
        parsed = autofill.parse_source_name(
            "哈尔滨三中2024年6月月考数学.docx", dict_names=DICT_NAMES,
            file_time=datetime(2020, 1, 1))
        self.assertEqual(parsed["fields"]["year"]["value"], 2024)
        self.assertTrue(parsed["fields"]["year"]["conflict"], "差三年必须标出来")

    def test_08_unknown_words_are_never_invented(self) -> None:
        # 字典里没有「道里区」，也不认「阶段考试」这种字典外的类型：宁缺勿造。
        parsed = autofill.parse_source_name(
            "道里区2023年高二年级阶段考试.docx", dict_names=DICT_NAMES)
        self.assertNotIn("region", parsed["fields"])
        self.assertNotIn("exam_type", parsed["fields"])
        self.assertEqual(parsed["fields"]["grade"]["value"], "高二")


    def test_09_bracket_subject_province_suffix_and_academic_level(self) -> None:
        """真文件名：【数学】2024年7月黑龙江省…学业水平合格性考试（含答案）.pdf

        钉四件事：全角方括号里的学科要认；「黑龙江省」按「黑龙江」归一；
        「合格性考试」归到学业水平；7 月由月份推出下学期。
        """
        name = "【数学】2024年7月黑龙江省普通高中学业水平合格性考试试题(含答案).pdf"
        parsed = autofill.parse_source_name(name, dict_names=DICT_NAMES)
        fields = parsed["fields"]
        self.assertEqual(fields["subject"]["value"], "数学")
        self.assertEqual(fields["year"]["value"], 2024)
        self.assertEqual(fields["month"]["value"], 7)
        self.assertEqual(fields["region"]["value"], "黑龙江省", "展示文本照原文走")
        self.assertEqual(fields["exam_type"]["value"], "学业水平")
        self.assertEqual(fields["semester"]["value"], "下学期", "7 月是下学期")
        self.assertNotIn("body", fields, "考试主体拿不准就留空，不瞎填")

    def test_10_subject_may_sit_at_the_tail_and_variants_are_covered(self) -> None:
        cases = [
            ("【语文】2023年6月黑龙江省普通高中学业水平合格性考试", {
                "subject": "语文", "year": 2023, "month": 6, "region": "黑龙江省",
                "exam_type": "学业水平", "semester": "下学期"}),
            ("2024年黑龙江省高考数学真题", {
                "subject": "数学", "year": 2024, "region": "黑龙江省", "exam_type": "高考"}),
            ("哈尔滨市第三中学2023-2024学年高三上学期期末考试数学", {
                "subject": "数学", "year": 2023, "region": "哈尔滨市", "exam_type": "期末",
                "grade": "高三", "semester": "上学期", "body": "哈尔滨市第三中学"}),
        ]
        for name, expected in cases:
            fields = autofill.parse_source_name(name, dict_names=DICT_NAMES)["fields"]
            for key, value in expected.items():
                self.assertIn(key, fields, name + " 缺字段 " + key)
                self.assertEqual(fields[key]["value"], value, name + " 的 " + key)
        fields = autofill.parse_source_name(cases[1][0], dict_names=DICT_NAMES)["fields"]
        self.assertNotIn("month", fields, "没写月份就不许猜月份")

    def test_11_the_display_name_default_only_drops_the_file_extension(self) -> None:
        """卷名默认值只去扩展名：大小写不敏感，名字里其余的字一个都不动。"""
        cases = [
            ("2024~2025学年哈尔滨三中高三期中及答案0507.pdf",
             "2024~2025学年哈尔滨三中高三期中及答案0507"),
            ("2025届东北三省三校一模数学（含答案）.DOCX",
             "2025届东北三省三校一模数学（含答案）"),
            ("高一数学月考试卷 2024.9.docx", "高一数学月考试卷 2024.9"),
            ("2023-2024学年上学期期末考试数学.JPG",
             "2023-2024学年上学期期末考试数学"),
            ("期中复习提纲.md", "期中复习提纲"),
        ]
        for raw, expected in cases:
            self.assertEqual(autofill.display_name_of(raw), expected, raw)
        self.assertEqual(autofill.display_name_of(".pdf"), ".pdf",
                         "只剩后缀时原样退回，绝不把卷名清空")
        self.assertEqual(autofill.display_name_of("2024.9月考"), "2024.9月考",
                         "名字中间的点不是文件后缀，一个字都不许少")

    def test_12_exam_level_keywords_hit_the_renamed_dictionary(self) -> None:
        """层级按 2026-12-05 改名后的 7 个名字认：关键词 / 具体学校 / 市域三种口径。"""
        cases = [
            ("哈三中2024-2025学年高三上学期期中考试数学.pdf", "学校统考"),
            # 省高考要保住地区：判成全国统考会被 sync 层把参考地区与主体清空。
            ("2024年黑龙江省高考数学真题.pdf", "省内统考"),
            ("2024年高考数学新高考I卷.pdf", "全国统考"),
            ("2024年新课标卷数学.pdf", "全国统考"),
            ("XX市2024届高三第一次模拟考试.pdf", "市级统考"),
            ("2025届东北三省三校省级联考数学.pdf", "省级联考"),
            ("2024年哈尔滨市省内统考高二数学.pdf", "省内统考"),
            ("2024年大庆市市级联考高二数学.pdf", "市级联考"),
            ("2024年哈尔滨市市级统考高二数学.pdf", "市级统考"),
            ("2024年道里区区县统考高二数学.pdf", "区县统考"),
        ]
        for name, expected in cases:
            found = self._parse(name)
            self.assertIn("exam_level", found, name)
            self.assertEqual(found["exam_level"], (expected, "filename"), name)
        self.assertNotIn("exam_level", self._parse("2022-2023学年高一阶段考试.docx"),
                         "什么层级线索都没有就不许瞎填")

class PrefillTest(_AutofillCase):
    """落库：建批次即写 meta_json，带真字典 ID；幂等、不覆盖手填。"""

    def test_10_create_batch_writes_values_ids_and_sources(self) -> None:
        result = service.create_batch(
            source_name="大庆实验中学2022-2023学年高一下学期阶段考试.docx")
        meta = self._meta(result["batch_id"])
        self.assertEqual(meta["year"], 2023)
        self.assertEqual(meta["semester"], "下学期")
        self.assertEqual(meta["academic_year"], "2022-2023",
                         "下学期考在学年结束年：2022-2023 学年 = (2023-1)-2023")
        self.assertEqual(meta["region_id"], 71, "大庆是 dim_regions 的 71 号")
        self.assertEqual(meta["grade_id"], 10, "高一是 dict_grades 的 g10")
        self.assertEqual(meta["school_ids"], ["sch_a9098c8a17e"],
                         "大庆实验中学在 dim_schools 里是 237 号（code sch_a9098c8a17e）")
        for name in ("region", "grade", "subject", "exam_type", "body"):
            self.assertNotIn(name, meta, "名称字符串不进库，只存主键与派生标准名")
        # 卷名不再自动拼：原文件名带后缀留底档，正式名默认是去掉扩展名的那一个。
        original = "大庆实验中学2022-2023学年高一下学期阶段考试.docx"
        self.assertEqual(meta["source_name"], original)
        self.assertEqual(meta["display_name"], "大庆实验中学2022-2023学年高一下学期阶段考试")
        self.assertNotIn("standard_name", meta)
        block = meta["autofill"]
        self.assertEqual(block["source_name"], "大庆实验中学2022-2023学年高一下学期阶段考试.docx")
        self.assertEqual(block["fields"]["year"]["source"], "filename")
        self.assertEqual(block["fields"]["grade"]["id_source"], "dictionary")
        self.assertIn("year", block["applied"])

    def test_11_exam_type_and_subject_get_dictionary_ids(self) -> None:
        result = service.create_batch(source_name="高二数学期末试卷.docx")
        meta = self._meta(result["batch_id"])
        self.assertEqual(meta["exam_type_id"], 5, "期末是 dict_exam_types 的 5 号")
        self.assertEqual(meta["subject_id"], 2, "数学是 dict_subjects 的 2 号")
        self.assertEqual(meta["grade_id"], 11, "高二是 dict_grades 的 g11")
        for name in ("region", "grade", "subject", "exam_type", "body"):
            self.assertNotIn(name, meta, "名称字符串不进库")

    def test_12_prefill_is_idempotent(self) -> None:
        result = service.create_batch(
            source_name="大庆实验中学2022-2023学年高一下学期阶段考试.docx")
        before = self._meta(result["batch_id"])
        again = autofill_store.prefill_batch(
            result["batch_id"], "另一个完全不同的名字 2020-2021学年高三上学期.docx")
        self.assertFalse(again["applied"])
        self.assertEqual(again["reason"], "already_filled")
        self.assertEqual(self._meta(result["batch_id"]), before, "重跑不许动一个字")

    def test_13_manual_fields_are_never_overwritten(self) -> None:
        result = service.create_batch(
            source_name="大庆实验中学2022-2023学年高一下学期阶段考试.docx")
        batch_id = result["batch_id"]
        # 老师把年份改成 2021：set_batch_meta 要把它记成 manual。
        service.set_batch_meta(batch_id, {"year": 2021})
        edited = self._meta(batch_id)
        self.assertEqual(edited["year"], 2021)
        self.assertEqual(edited["autofill"]["fields"]["year"]["source"], "manual")
        # 再解析一遍同一份文件名：手填的年份一个字都不许被覆盖。
        autofill_store.prefill_batch(
            batch_id, "大庆实验中学2022-2023学年高一下学期阶段考试.docx")
        after = self._meta(batch_id)
        self.assertEqual(after["year"], 2021, "source=manual 的字段永不被自动值覆盖")
        self.assertEqual(after["autofill"]["fields"]["year"]["source"], "manual")

    def test_14_dict_timeout_degrades_to_filename_rules_only(self) -> None:
        original_snapshot = autofill_store.dict_snapshot
        original_deferred = autofill_store._deferred_prefill
        autofill_store.dict_snapshot = lambda **kwargs: (None, 0.12)
        autofill_store._deferred_prefill = lambda *args, **kwargs: None
        self.addCleanup(setattr, autofill_store, "dict_snapshot", original_snapshot)
        self.addCleanup(setattr, autofill_store, "_deferred_prefill", original_deferred)
        result = service.create_batch(source_name="2022-2023学年 高一下学期 3月月考数学.docx")
        meta = self._meta(result["batch_id"])
        self.assertEqual(meta["year"], 2023, "文件名规则命中的字段先写")
        self.assertEqual(meta["month"], 3)
        self.assertEqual(meta["semester"], "下学期")
        self.assertNotIn("grade_id", meta, "字典没到就没有 ID，绝不猜")
        self.assertTrue(meta["autofill"]["degraded"])

    def test_15_save_draft_on_a_new_batch_also_prefills(self) -> None:
        question = {
            "type": "solution", "difficulty": "L2",
            "stem": "第 1 题：已知 $x+1=2$，求 $x$。",
            "answer": {"kind": "text", "content": "$x=1$"},
        }
        result = service.save_draft(
            [{"question": question}], source_name="哈尔滨三中2024年6月月考数学.docx")
        meta = self._meta(result["batch_id"])
        self.assertEqual(meta["year"], 2024)
        self.assertEqual(meta["month"], 6)
        self.assertEqual(meta["region_id"], 66, "哈尔滨是 dim_regions 的 66 号")


    def test_17_exam_level_id_lands_from_the_filename(self) -> None:
        """文件名认出层级 → 批次 meta 直接落 dict_exam_levels 主键，名称不进库。"""
        result = service.create_batch(
            source_name="哈三中2024-2025学年高三上学期期中考试数学.pdf")
        meta = self._meta(result["batch_id"])
        self.assertEqual(meta["exam_level_id"], 7, "学校统考是 dict_exam_levels 的 7 号")
        self.assertNotIn("exam_level", meta, "名称字符串不进库，只存主键")
        self.assertEqual(meta["autofill"]["fields"]["exam_level"]["id_source"],
                         "dictionary")
        self.assertIn("exam_level", meta["autofill"]["applied"])

    def test_16_province_suffix_keeps_text_but_shares_one_region_id(self) -> None:
        """「黑龙江省」照原文展示，ID 必须与「黑龙江」是同一个（地区只有一份 ID）。"""
        first = service.create_batch(
            source_name="【数学】2024年7月黑龙江省普通高中学业水平合格性考试试题(含答案).pdf")
        meta = self._meta(first["batch_id"])
        self.assertEqual(meta["region_id"], 65, "黑龙江是 dim_regions 的 65 号")
        self.assertNotIn("region", meta, "名称（含「省」字）不进库，只存 ID")
        self.assertEqual(meta["year"], 2024)
        self.assertEqual(meta["month"], 7)
        self.assertEqual(meta["semester"], "下学期")
        self.assertEqual(meta["exam_type_id"], 2, "学业水平是 dict_exam_types 的 2 号")
        self.assertEqual(meta["subject_id"], 2)
        self.assertEqual(meta.get("body", ""), "", "拿不准的考试主体留空，不瞎填")
        self.assertEqual(meta.get("school_ids") or [], [])

        second = service.create_batch(source_name="2024年黑龙江省高考数学真题.docx")
        other = self._meta(second["batch_id"])
        self.assertEqual(other["region_id"], meta["region_id"], "带不带「省」都是同一个地区 ID")
        self.assertNotIn("month", other, "没写月份就不猜月份")


class GlobalDefaultsTest(_AutofillCase):
    """上传那一刻的全局设置兜底：文件名字面没学科时，用老师选的学科补上。"""

    def test_01_the_subject_falls_back_to_the_global_setting(self) -> None:
        from app.core.pending.meta import autofill_globals

        result = service.create_batch(
            source_name="哈三中2022-2023学年高一下学期期中考试.pdf")
        batch_id = result["batch_id"]
        self.assertNotIn("subject_id", self._meta(batch_id), "文件名里没有学科")
        report = autofill_globals.apply_global_defaults(
            batch_id, {"stage": "高中", "subject_id": 2, "version_id": 3})
        self.assertTrue(report["applied"])
        meta = self._meta(batch_id)
        self.assertEqual(meta["subject_id"], 2, "全局设置选的数学 = dict_subjects 2")
        self.assertEqual(meta["autofill"]["fields"]["subject"]["source"], "globals")
        self.assertEqual(meta["autofill"]["globals"]["stage"], "高中")
        self.assertEqual(meta["autofill"]["globals"]["version_id"], 3)
        # 幂等：再跑一次不再动它，也不会被手填过的值顶掉。
        again = autofill_globals.apply_global_defaults(batch_id, {"subject_id": 2})
        self.assertFalse(again["applied"])
        self.assertEqual(again["reason"], "subject_kept")

    def test_02_a_file_name_subject_beats_the_global_setting(self) -> None:
        from app.core.pending.meta import autofill_globals

        result = service.create_batch(source_name="高二数学期末试卷.pdf")
        batch_id = result["batch_id"]
        report = autofill_globals.apply_global_defaults(batch_id, {"subject_id": 1})
        self.assertFalse(report["applied"], "文件名已经说了数学，不许被全局设置改掉")
        self.assertEqual(self._meta(batch_id)["subject_id"], 2)

class SchoolRegionTest(_AutofillCase):
    """学校字典命中之后：主键、参考地区（市级 + 父省）、层级与学年一次都对上。"""

    def test_01_ha_san_zhong_fills_school_region_level_and_year(self) -> None:
        """用户口径的原样一例：哈三中 2022-2023 学年高一下学期期中考试。"""
        name = "哈三中2022-2023学年高一下学期期中考试.pdf"
        result = service.create_batch(source_name=name)
        meta = self._meta(result["batch_id"])
        self.assertEqual(meta["school_ids"], ["sch_b84fa1fe44d"],
                         "哈三中 = dim_schools 258（code sch_b84fa1fe44d）")
        self.assertEqual(meta["school_id"], "sch_b84fa1fe44d")
        self.assertEqual(meta["region_id"], 66, "参考地区 = 学校所在地哈尔滨（66）")
        self.assertEqual(meta["exam_level_id"], 7, "学校 + 期中 → 学校统考")
        self.assertEqual(meta["year"], 2023)
        self.assertEqual(meta["semester"], "下学期")
        self.assertEqual(meta["grade_id"], 10, "高一")
        self.assertEqual(meta["academic_year"], "2022-2023")
        self.assertNotIn("school", meta, "校名不进库，只存字典 ID")

    def test_02_the_school_region_climbs_to_its_province(self) -> None:
        """市级地区反查得到父级省：参考地区只存市，省由父级联动出来。"""
        from app.core.pending.meta import autofill_store, dictionary

        result = service.create_batch(
            source_name="哈三中2022-2023学年高一下学期期中考试.pdf")
        meta = self._meta(result["batch_id"])
        hydrated = dictionary.decorate_meta(autofill_store.hydrate_names(meta))
        self.assertEqual(hydrated["region"], "哈尔滨", "展示文本按字典行反查")
        rows = dictionary.get_schools([meta["school_id"]])
        self.assertEqual(rows[0]["full_name"], "哈尔滨市第三中学校",
                         "引擎学校字典里的那一行要登记进工作区字典")
        self.assertEqual(rows[0]["short_name"], "哈三中")

    def test_03_the_region_falls_back_to_place_names_without_a_school(self) -> None:
        """学校认不出时，地区照旧按文件名里的地名认（老口径不动）。"""
        result = service.create_batch(
            source_name="2024年黑龙江省高考数学真题.pdf")
        meta = self._meta(result["batch_id"])
        self.assertEqual(meta["region_id"], 65, "黑龙江是 65 号")
        self.assertEqual(meta.get("school_ids") or [], [], "没有学校线索就不认学校")
        self.assertEqual(meta["exam_level_id"], 3, "省高考 → 省内统考（保住地区）")

    def test_04_the_list_title_drops_the_extension_the_archive_keeps_it(self) -> None:
        """批次列表读 batches.source_name 这一列：建批次时就写去后缀的卷名。"""
        from app.core.pending import db as pending_db

        name = "2024~2025学年哈尔滨三中高三期中及答案0507.pdf"
        result = service.create_batch(source_name=name)
        batch_id = result["batch_id"]
        con = sqlite3.connect(str(pending_db.pending_db_path()))
        try:
            title = con.execute(
                "SELECT source_name FROM batches WHERE batch_id = ?", (batch_id,)
            ).fetchone()[0]
        finally:
            con.close()
        self.assertEqual(title, "2024~2025学年哈尔滨三中高三期中及答案0507",
                         "列表首行不许挂着 .pdf")
        meta = self._meta(batch_id)
        self.assertEqual(meta["source_name"], name, "原文件名底档一个字都不动")
        self.assertEqual(meta["autofill"]["source_name"], name)

    def test_05_a_teacher_renamed_title_is_not_overwritten_by_a_later_prefill(self) -> None:
        """老师改过卷名（列里已经是新名字）：再预填一次也不许把标题改回去。"""
        from app.core.pending import db as pending_db

        result = service.create_batch(
            source_name="哈三中2022-2023学年高一下学期期中考试.pdf")
        batch_id = result["batch_id"]
        service.set_batch_meta(batch_id, {"display_name": "我自己起的卷名"})
        autofill_store = __import__(
            "app.core.pending.meta.autofill_store", fromlist=["prefill_batch"])
        autofill_store.prefill_batch(
            batch_id, "哈三中2022-2023学年高一下学期期中考试.pdf")
        con = sqlite3.connect(str(pending_db.pending_db_path()))
        try:
            title = con.execute(
                "SELECT source_name FROM batches WHERE batch_id = ?", (batch_id,)
            ).fetchone()[0]
        finally:
            con.close()
        self.assertEqual(title, "我自己起的卷名")

class LegacyDisplayNameTest(unittest.TestCase):
    """老批次 meta 里已经存着带 .pdf 的 display_name：读出来也要去扩展名。"""

    def test_01_reading_a_legacy_batch_strips_the_extension(self) -> None:
        from app.core.pending.meta import dictionary

        meta = dictionary.decorate_meta({
            "display_name": "旧批次期中及答案0507.pdf",
            "source_name": "旧批次期中及答案0507.pdf",
        })
        self.assertEqual(meta["display_name"], "旧批次期中及答案0507")
        self.assertEqual(meta["source_name"], "旧批次期中及答案0507.pdf",
                         "原文件名底档一个字都不动")

if __name__ == "__main__":
    unittest.main()
