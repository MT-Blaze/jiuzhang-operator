# -*- coding: utf-8 -*-
"""试卷命名规则的下线契约（2026-12-05 主公拍板）。

卷名不再自动拼装：正式名就是老师改过的 ``display_name``（默认原文件名）。
本模块只钉两件事：

1. 结构化字段仍要用的「类型 × 字段矩阵」原样保留——学期是否适用、模考轮次怎么认；
2. 旧的拼装函数 ``compose_exam_name`` 与前端 ``standardNameOf`` 一个字都不许回来。

运行：``.venv/Scripts/python.exe -m unittest tests.test_naming``
"""

from __future__ import annotations

import sys as _sys
import unittest
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

from jzo_plugin_sdk import naming  # noqa: E402
from jzo_plugin_sdk.naming import (  # noqa: E402
    NO_SEMESTER_TYPES,
    parse_mock_round,
    semester_applies,
)

ROOT = _path(__file__).resolve().parents[1]


class SemesterMatrixTest(unittest.TestCase):
    """学期矩阵：竞赛 / 自招 / 强基 / 模拟考 / 高考没有学期，其余都有。"""

    def test_01_the_matrix_matches_the_six_types(self) -> None:
        self.assertEqual(
            NO_SEMESTER_TYPES,
            frozenset({"竞赛", "自主招生", "强基计划", "模拟考", "模考", "高考"}))
        for exam_type in ("竞赛", "自主招生", "强基计划", "模拟考", "模考", "高考",
                          "一模", "二模", "2模"):
            self.assertFalse(semester_applies(exam_type), exam_type)
        for exam_type in ("月考", "期中", "期末", "开学考", "周测", "学业水平", "联考", ""):
            self.assertTrue(semester_applies(exam_type), exam_type)

    def test_02_blank_type_keeps_the_semester(self) -> None:
        self.assertTrue(semester_applies(None))
        self.assertTrue(semester_applies("  "))


class MockRoundTest(unittest.TestCase):
    """轮次解析仍给题库侧用：一模 / 2模 / 十模 要认得出，越界不认。"""

    def test_01_arabic_and_chinese_digits(self) -> None:
        for text, expected in (("一模", 1), ("二模", 2), ("2模", 2),
                               ("十模", 10), ("十二模", 12)):
            got = parse_mock_round(text)
            self.assertEqual(got, expected if expected <= 10 else None, text)

    def test_02_non_mock_text_returns_none(self) -> None:
        for text in ("月考", "期中", "", None, "一模考试" * 0):
            self.assertIsNone(parse_mock_round(text), text)

    def test_03_regex_is_exported(self) -> None:
        self.assertIsNotNone(naming.MOCK_ROUND_RE.search("2模"))


class RetiredCompositionTest(unittest.TestCase):
    """自动拼装必须整块下线：后端函数、前端镜像都不许回来。"""

    def test_01_the_backend_helper_is_gone(self) -> None:
        self.assertFalse(hasattr(naming, "compose_exam_name"),
                         "compose_exam_name 已经下线，不许回潮")
        source = (ROOT / "jzo_plugin_sdk" / "naming.py").read_text(encoding="utf-8")
        self.assertNotIn("def compose_exam_name", source)

    def test_02_the_frontend_mirror_is_gone(self) -> None:
        try:
            from app.core.config import plugin_source_root
        except Exception as exc:  # pragma: no cover - 环境缺依赖时给出可读原因
            self.skipTest(f"读不到底座配置：{exc}")
        source = plugin_source_root() or (ROOT / "plugins")
        dist = source / "org.jiuzhang.editor" / "dist"
        if not dist.is_dir():
            self.skipTest(f"插件仓库不在本机：{dist}")
        js = (dist / "ui_meta_hist.js").read_text(encoding="utf-8")
        self.assertNotIn("function standardNameOf", js, "前端拼装函数必须整块删除")
        self.assertNotIn('parts.push("月考")', js, "按元数据拼名字的代码不许回来")
        # 结构化字段仍要用的规则必须还在。
        self.assertIn("function semesterApplies", js)
        self.assertIn("function monthApplies", js)
        self.assertIn("month === 1 || month >= 9", js)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
