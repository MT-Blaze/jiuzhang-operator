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
import time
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
        self._warm_dict_snapshot()

    def _warm_dict_snapshot(self) -> None:
        """先把引擎字典快照捂热，再让用例去建批次。

        引擎侧 bank.provider.dictionaries() 从 2026-12-05 起带全量拼音
        （dict_pinyin.with_pinyin：370 个区划 + 347 所学校各算全称/简称），一次调用
        要 200–300ms，超过 autofill 的 100ms 软预算就会被判**降级**：这一批只写
        文件名规则命中的字段（meta 里没有 region_id / exam_type_id …），后台
        _deferred_prefill 稍后再补——产品路径有这条补写兜底，单元测试没有等的余量。
        这里直接取一次塞进缓存（dict_snapshot 的软预算等不到就只能返回 None，
        那个 worker 的返回值超时即丢，反复 force 也进不了缓存）；预算是产品口径，
        不因测试而调大（主公 2026-12-05 明确：走引擎侧缓存，不抬阈值）。
        """
        found = autofill_store._fetch_dicts()
        if found is not None:
            autofill_store._DICT_DATA = found
            autofill_store._DICT_AT = time.monotonic()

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
        """层级按 2026-12-05 改名后的 7 个名字认：具体学校 / 关键词 / 市域三种口径。

        口径顺序（2026-12-05 主公定稿）：**校名最优先，再看层级关键词**。
        文件名字面出现某所学校的全称或简称 → 学校统考，不看考试类型；
        校名一个都没有，才轮到省内 / 省级 / 市级 / 区县 / 全国这些关键词。
        """
        cases = [
            ("哈三中2024-2025学年高三上学期期中考试数学.pdf", "学校统考"),
            # 见校名即学校统考：类型认成「模拟考」、字面一个层级词都没有，也照样判学校统考。
            ("大庆实验中学2022-2023学年高一下学期阶段考试.pdf", "学校统考"),
            # 校名压过层级关键词：同一份文件里既有「大庆市市级统考」又有校名 → 学校统考。
            ("大庆实验中学2024年大庆市市级统考高二数学.pdf", "学校统考"),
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

    def test_13_exam_type_follows_the_2026_12_05_priority(self) -> None:
        """类型优先顺序：期中/期末 → 模拟考一族 → 高考 → 学业水平 → 其余 → 学校统考兜底月考。

        关键一条：校名不会把「一模」「高考」抢走——学校统考只是**兜底**，
        上面五档全落空时才判月考（「阶段考试」这种含糊说法才吃这一档）。
        """
        cases = [
            # 期中 / 期末最高，连「期中模拟考」也是期中。
            ("哈三中2024-2025学年高三上学期期中考试数学.pdf", "期中"),
            ("哈三中2024-2025学年高三上学期期末考试数学.pdf", "期末"),
            ("XX市2024届高三期中模拟考试.pdf", "期中"),
            ("高二数学期末试卷.docx", "期末"),
            # 模拟考一族排在月考之前：校名 + 一模是模拟考，不是月考。
            ("哈三中2024届高三一模.pdf", "模拟考"),
            ("XX市2024届高三第一次模拟考试.pdf", "模拟考"),
            ("2025届东北三省三校省级联考数学.pdf", "模拟考"),
            # 校名 + 高考仍是高考（高考排在兜底之前）。
            ("哈三中2024年高考数学.pdf", "高考"),
            ("2024年黑龙江省高考数学真题.pdf", "高考"),
            ("【数学】2024年7月黑龙江省普通高中学业水平合格性考试试题(含答案).pdf",
             "学业水平"),
            # 字面写着「月考」照旧认（不靠兜底）。
            ("2022-2023学年高一下学期3月月考数学.pdf", "月考"),
            # 兜底：校名 + 没有任何类型字样 → 月考。
            ("大庆实验中学2022-2023学年高一下学期阶段考试.pdf", "月考"),
        ]
        for name, expected in cases:
            found = self._parse(name)
            self.assertEqual(found["exam_type"], (expected, "filename"), name)

    def test_14_the_month_falls_back_to_the_file_time(self) -> None:
        """文件名没写月份 → 源文件时间的月份，来源标 file-time；拿不到就留空。"""
        moment = datetime(2024, 3, 15, 10, 0)
        found = self._parse("2022-2023学年高一下学期期中考试.pdf", moment)
        self.assertEqual(found["month"], (3, "file-time"), "文件名没月份 → 文件时间的月份")
        # 文件名写了月份，文件时间不许插嘴。
        found = self._parse("2022-2023学年高一上学期12月月考.pdf", moment)
        self.assertEqual(found["month"], (12, "filename"))
        # 没有文件时间：留空，绝不用「当前时间」瞎填一个月份。
        self.assertNotIn("month", self._parse("2022-2023学年高一下学期期中考试.pdf"))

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
        self.assertNotIn("subject_id", meta, "学科不再写入批次公共元数据")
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
        self.assertNotIn("subject_id", meta, "学科不再写入批次公共元数据")
        self.assertEqual(meta.get("body", ""), "", "拿不准的考试主体留空，不瞎填")
        self.assertEqual(meta.get("school_ids") or [], [])

        second = service.create_batch(source_name="2024年黑龙江省高考数学真题.docx")
        other = self._meta(second["batch_id"])
        self.assertEqual(other["region_id"], meta["region_id"], "带不带「省」都是同一个地区 ID")
        self.assertNotIn("month", other, "没写月份就不猜月份")


class GlobalDefaultsTest(_AutofillCase):
    """上传那一刻的全局设置兜底：文件名字面没学科时，用老师选的学科补上。"""

    def test_01_the_subject_falls_back_to_the_global_setting(self) -> None:
        from app.core.pending.meta import autofill_globals, workspace_globals

        result = service.create_batch(
            source_name="哈三中2022-2023学年高一下学期期中考试.pdf")
        batch_id = result["batch_id"]
        self.assertNotIn("subject_id", self._meta(batch_id), "学科不属于批次公共元数据")
        report = autofill_globals.apply_global_defaults(
            batch_id, {"stage": "高中", "subject_id": 2, "version_id": 3})
        self.assertTrue(report["applied"])
        self.assertEqual(report.get("scope"), "workspace")
        meta = self._meta(batch_id)
        self.assertNotIn("subject_id", meta, "全局学科不再写回批次公共元数据")
        self.assertNotIn("subject", meta.get("autofill", {}).get("globals", {}),
                         "全局设置只记工作区镜像")
        self.assertEqual(workspace_globals.load()["subject_id"], 2,
                         "题目/试卷/批次统一继承工作区全局 subject_id")
        # 幂等：同样的全局设置再记一次不再改动。
        again = autofill_globals.apply_global_defaults(batch_id, {"subject_id": 2})
        self.assertFalse(again["applied"])

    def test_02_a_file_name_subject_beats_the_global_setting(self) -> None:
        from app.core.pending.meta import autofill_globals, workspace_globals

        result = service.create_batch(source_name="高二数学期末试卷.pdf")
        batch_id = result["batch_id"]
        report = autofill_globals.apply_global_defaults(batch_id, {"subject_id": 1})
        self.assertTrue(report["applied"])
        self.assertEqual(report.get("scope"), "workspace", "全局设置只影响工作区镜像，不写批次")
        self.assertEqual(workspace_globals.load()["subject_id"], 1)
        meta = self._meta(batch_id)
        self.assertNotIn("subject_id", meta, "文件名与全局学科都不再写入批次公共元数据")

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

class SchoolWinsLevelTest(_AutofillCase):
    """2026-12-05 定稿：文件名字面出现校名 → 学校统考，不看类型，也不让层级关键词抢先。

    旧口径要求「认出学校 **且** 类型 ∈ 月考/期中/期末/开学考/周测」才判学校统考，
    于是「大庆实验中学…阶段考试」（类型判成模拟考）层级空着，老师还得手选。
    新口径的判据只有一条：文件名字面有没有一所学校的全称或简称。
    """

    def test_01_a_school_name_alone_is_enough_for_school_level(self) -> None:
        """验收第 1 例：大庆实验中学…阶段考试（类型 = 模拟考）→ 层级学校统考 7 号。"""
        name = "大庆实验中学2022-2023学年高一下学期阶段考试.pdf"
        result = service.create_batch(source_name=name)
        meta = self._meta(result["batch_id"])
        self.assertEqual(meta["exam_level_id"], 7, "见校名即学校统考（dict_exam_levels 7 号）")
        self.assertEqual(meta["exam_type_id"], 6,
                         "学校统考 + 没写期中期末 → 月考（dict_exam_types 6 号）")
        self.assertEqual(meta["autofill"]["fields"]["exam_type"]["source"], "filename")
        self.assertEqual(meta["school_ids"], ["sch_a9098c8a17e"], "学校照旧带出来")
        self.assertEqual(meta["region_id"], 71, "地区照旧按学校所在地（大庆 71 号）")
        trace = meta["autofill"]["fields"]["exam_level"]
        self.assertEqual(trace["source"], "filename")
        self.assertEqual(trace["id"], 7)
        self.assertEqual(trace["id_source"], "dictionary")
        self.assertIn("exam_level", meta["autofill"]["applied"])
        self.assertNotIn("exam_level", meta, "名称不进库，只存主键")

    def test_02_the_school_name_beats_a_city_level_keyword(self) -> None:
        """验收第 5 例：校名 + 「市级统考」同时出现 → 仍判学校统考（校名优先）。"""
        name = "大庆实验中学2024年大庆市市级统考高二数学.pdf"
        result = service.create_batch(source_name=name)
        meta = self._meta(result["batch_id"])
        self.assertEqual(meta["exam_level_id"], 7,
                         "校名压过文件名字面的「市级统考」（那个是 5 号）")
        self.assertNotEqual(meta["exam_level_id"], 5)
        self.assertIn("市级统考", name, "这一卷的字面里确实写着别的层级，才证得清优先级")

    def test_03_without_a_school_the_keywords_still_decide(self) -> None:
        """验收第 3、4 例：没有校名就回原关键词口径（省内统考 3 / 市级统考 5）。"""
        cases = [
            ("2024年黑龙江省高考数学真题.pdf", 3, "省高考 → 省内统考"),
            ("XX市2024届高三第一次模拟考试.pdf", 5, "XX市 + 2024届 → 市级统考"),
        ]
        for name, expected, why in cases:
            result = service.create_batch(source_name=name)
            meta = self._meta(result["batch_id"])
            self.assertEqual(meta["exam_level_id"], expected, name + "：" + why)
            self.assertEqual(meta.get("school_ids") or [], [], name + "：没有学校线索")

    def test_04_a_dictionary_only_school_name_overrides_the_keyword_level(self) -> None:
        """校名只有字典认得（写法里不带「中 / 学校」）时，层级关键词也要让位。

        解析侧正则认不出「大庆油田实验」这样的写法，但字典一命中，层级就从
        「市级统考」改判「学校统考」——优先级在校名，不在关键词。
        """
        fields = {"exam_level": {"value": "市级统考", "source": "filename", "id": 5,
                                 "id_source": "dictionary"}}
        dicts = {
            "exam_levels": [{"id": 7, "name": "学校统考", "code": "school"}],
            "schools": [{"id": 901, "name": "大庆油田实验", "short_name": "大庆油田实验",
                         "code": "sch_test0001", "region_id": None}],
        }
        autofill.resolve_ids(fields, dicts,
                             flat="大庆油田实验2024年大庆市市级统考高二数学")
        record = fields["exam_level"]
        self.assertEqual(record["value"], "学校统考", "字典命中校名 → 学校统考")
        self.assertEqual(record["id"], 7)
        self.assertEqual(record["id_source"], "dictionary")
        self.assertIn("优先于层级关键词", record["note"], "留痕要写明压掉的是哪个关键词")
        self.assertIn("市级统考", record["note"])

    def test_05_a_teacher_edited_level_is_never_overwritten(self) -> None:
        """手改过的层级（source=manual）不被自动值覆盖：旧保护对新规则同样生效。"""
        from app.core.pending.meta import autofill_store

        fields = {"exam_level": {"value": "学校统考", "source": "filename", "id": 7,
                                 "id_source": "dictionary"}}
        previous = {"exam_level_id": 5,
                    "autofill": {"source_name": "x",
                                 "fields": {"exam_level": {"source": "manual", "id": 5}}}}
        merged = autofill_store.merge_into_meta(previous, fields, source_name="x")
        self.assertEqual(merged["exam_level_id"], 5, "老师手动选的层级一个字都不许改")
        self.assertIn("exam_level", merged["autofill"]["kept"])


class UploadFileTimeTest(_AutofillCase):
    """上传带来的源文件时间（file_mtime，毫秒）：只在文件名没写月份时兜底填月份。"""

    def test_01_the_month_falls_back_to_the_file_time(self) -> None:
        stamp = int(datetime(2024, 3, 15, 10, 0).timestamp() * 1000)
        result = service.create_batch(source_name="高二数学阶段考试.pdf", file_time=stamp)
        meta = self._meta(result["batch_id"])
        self.assertEqual(meta["month"], 3, "文件名没写月份 → 用文件时间的月份")
        trace = meta["autofill"]["fields"]["month"]
        self.assertEqual(trace["source"], "file-time", "兜底值与字面认出的要分得开")
        self.assertIn("month", meta["autofill"]["applied"])

    def test_02_the_filename_month_wins_over_the_file_time(self) -> None:
        stamp = int(datetime(2024, 3, 15, 10, 0).timestamp() * 1000)
        result = service.create_batch(
            source_name="2022-2023学年高一上学期12月月考数学.pdf", file_time=stamp)
        meta = self._meta(result["batch_id"])
        self.assertEqual(meta["month"], 12, "字面写了月份就不许被文件时间改掉")
        self.assertEqual(meta["autofill"]["fields"]["month"]["source"], "filename")

    def test_03_no_month_and_no_file_time_stays_empty(self) -> None:
        result = service.create_batch(source_name="高二数学阶段考试.pdf")
        meta = self._meta(result["batch_id"])
        self.assertNotIn("month", meta, "拿不到文件时间就留空，绝不用当前时间瞎填")

    def test_04_the_upload_channel_passes_the_mtime_through(self) -> None:
        """上传通道：payload 里的 file_mtime（毫秒）→ 批次月份，立批这一步就走同一条口径。"""
        from app.core.ingest import service as ingest

        stamp = int(datetime(2024, 3, 15, 10, 0).timestamp() * 1000)
        self.assertEqual(ingest._file_time_of({"file_mtime": stamp}), float(stamp))
        self.assertIsNone(ingest._file_time_of({}), "没带就回 None")
        self.assertIsNone(ingest._file_time_of({"file_mtime": 0}), "0 当没带")
        self.assertIsNone(ingest._file_time_of({"file_mtime": "2024-03"}), "字符串不认")
        staged = ingest._stage_one_batch(
            "高二数学阶段考试.md", b"1. 1+1=2", None,
            ingest._file_time_of({"file_mtime": stamp}))
        meta = self._meta(staged["batch_id"])
        self.assertEqual(meta["month"], 3, "上传通道的 file_mtime 要一路落到批次月份")
        self.assertEqual(meta["autofill"]["fields"]["month"]["source"], "file-time")

    def test_05_plugin_and_host_relay_forward_the_mtime(self) -> None:
        """插件收集筐取 File.lastModified 并随 ingest.files 发出；宿主中继不得丢字段。"""
        from app.core.config import plugin_source_root

        plugin_src = plugin_source_root() or (ROOT.parent / "jiuzhang-plugins" / "src")
        intake_js = (plugin_src / "org.jiuzhang.editor" / "dist" / "ui_intake.js").read_text(
            encoding="utf-8")
        self.assertIn("file.lastModified", intake_js)
        self.assertIn("file_mtime: fileTime", intake_js)
        relay = (ROOT / "static" / "js" / "stage_relay_bank.js").read_text(encoding="utf-8")
        self.assertIn("file_mtime: fileMtime", relay)
        self.assertIn("entry.file_mtime", relay)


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
