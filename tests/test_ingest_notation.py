# -*- coding: utf-8 -*-
"""回填链接入记号标准（只读）：三条入口生效、幂等、兜底不断档、不写字典库。

回填链原来只跑 ``normalize_latex``（冻结静态表）＋``clean_recognized_text``，
记号标准库里的 ``emptyset→varnothing`` 这类别名整卷回填从没走到。本测试钉住四件事：

1. 三条入口（``intake.text._document``、``recognize.whole_anchor.document_of``、
   ``recognize.shared.document_from_ai``）出的题，题干/选项/答案/解析都按记号标准洗过；
2. 只洗一遍且幂等：同一文本洗两遍逐字相同；
3. ``clean`` 走``只读``实现，绝不 ``record_unknown`` 往字典库里灌候选；
4. 库没初始化（``rewrite_aliases()`` 回 None）时回落到静态表，新装不断档。

运行：``.venv/Scripts/python.exe -m unittest tests.test_ingest_notation``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path  # noqa: E401
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import unittest
from unittest import mock

from app.core.content import latex_norm, latex_style_dict
from app.core.ingest.intake import notation
from app.core.ingest.intake.text import _document
from app.core.ingest.recognize import shared as recognize_shared
from app.core.ingest.recognize import whole_anchor

_RAW_STEM = r"已知集合 $A=\emptyset$，$B=\{1,2\}$，求 $A\cap B$。"
_WASHED_STEM = r"已知集合 $A=\varnothing$，$B=\{1,2\}$，求 $A\cap B$。"
_EMPTY_CACHE = {"generation": None, "aliases": {}}


class EntryPointTest(unittest.TestCase):
    """三条回填入口都得洗到，且只洗一遍。"""

    def test_01_document_stem_emptyset_becomes_varnothing(self) -> None:
        document = _document(_RAW_STEM, [], "", 1)
        self.assertEqual(document["stem"], _WASHED_STEM)
        self.assertEqual(document["type"], "fill_blank")

    def test_02_document_washes_options_and_solution(self) -> None:
        document = _document(
            r"设 $A=\emptyset$，则下列正确的是（　）",
            [{"key": "A", "content": r"$A\cap A=\emptyset$"},
             {"key": "B", "content": r"$A=\varnothing$"}],
            "A", 0,
            r"因为 $A=\emptyset$，所以 $A\cap A=\emptyset$。")
        self.assertIn(r"\varnothing", document["stem"])
        for option in document["options"]:
            self.assertIn(r"\varnothing", option["content"])
            self.assertNotIn(r"\emptyset", option["content"])
        self.assertIn(r"\varnothing", document["solution"])
        self.assertNotIn(r"\emptyset", document["solution"])

    def test_03_document_washes_text_answer(self) -> None:
        document = _document(r"求 $A\cap\emptyset$ 的值。", [],
                             r"$A\cap\emptyset=\emptyset$", 0)
        self.assertEqual(document["type"], "solution")
        self.assertEqual(document["answer"]["kind"], "text")
        self.assertEqual(document["answer"]["content"],
                         r"$A\cap\varnothing=\varnothing$")
        self.assertEqual(document["answer"]["final"],
                         document["answer"]["content"])

    def test_04_whole_anchor_document_of_goes_through_the_same_wash(self) -> None:
        document = whole_anchor.document_of(
            r"7. 已知集合 $A=\emptyset$，求 $A\cup B$ 的元素个数。", 7)
        self.assertIn(r"\varnothing", document["stem"])
        self.assertNotIn(r"\emptyset", document["stem"])
        self.assertEqual(document["source"]["question_no"], "7")

    def test_05_shared_document_from_ai_goes_through_the_same_wash(self) -> None:
        document = recognize_shared.document_from_ai({
            "type": "solution",
            "stem": r"已知 $A=\emptyset$，求 $A\cap B$。",
            "answer": r"$A\cap B=\emptyset$",
            "options": [],
            "solution": r"由 $A=\emptyset$ 得 $A\cap B=\emptyset$。",
        }, {})
        self.assertIn(r"\varnothing", document["stem"])
        self.assertNotIn(r"\emptyset", document["stem"])
        self.assertNotIn(r"\emptyset", document["answer"]["content"])
        self.assertNotIn(r"\emptyset", document["solution"])

    def test_06_wash_is_idempotent(self) -> None:
        once = notation.clean(_RAW_STEM)
        self.assertEqual(once, _WASHED_STEM)
        self.assertEqual(notation.clean(once), once)
        first = _document(_RAW_STEM, [], "", 1)
        again = _document(first["stem"], [], "", 1)
        self.assertEqual(again["stem"], first["stem"])


class ReadOnlyTest(unittest.TestCase):
    """回填不许把整卷变成字典库的写来源。"""

    def test_01_never_records_unknown(self) -> None:
        with mock.patch.object(latex_norm, "record_unknown",
                               side_effect=AssertionError("回填链不许写字典库")) as spy:
            document = _document(r"设 $\zqunknownop{x}=1$，求 $x$。", [], "", 1)
        self.assertEqual(spy.call_count, 0)
        # 不认得的命令原样保留（三硬规矩：不认识就不动）。
        self.assertIn(r"\zqunknownop", document["stem"])

    def test_02_merged_alias_closure_converges_in_one_pass(self) -> None:
        with mock.patch.object(latex_norm, "rewrite_aliases",
                               return_value={"le": "leqslant"}), \
                mock.patch.object(latex_norm, "confirmed_corrections",
                                  return_value={"zqfoo": "le"}), \
                mock.patch.object(notation, "_CACHE", dict(_EMPTY_CACHE)):
            self.assertEqual(notation.clean(r"$\zqfoo x$"), r"$\leqslant x$")


class StaticFallbackTest(unittest.TestCase):
    r"""库没初始化也不断档：静态表自己就得把 \emptyset 收成 \varnothing。"""

    def test_01_static_table_has_emptyset_alias(self) -> None:
        self.assertEqual(latex_style_dict.SYMBOL_ALIASES.get("emptyset"), "varnothing")
        self.assertEqual(latex_style_dict.clean_for_write(r"$A=\emptyset$")["text"],
                         r"$A=\varnothing$")

    def test_02_clean_falls_back_when_registry_is_empty(self) -> None:
        with mock.patch.object(latex_norm, "rewrite_aliases", return_value=None), \
                mock.patch.object(notation, "_CACHE", dict(_EMPTY_CACHE)):
            self.assertEqual(notation.clean(r"$A=\emptyset$"), r"$A=\varnothing$")

    def test_03_registry_failure_falls_back_to_static_table(self) -> None:
        with mock.patch.object(latex_norm, "rewrite_aliases",
                               side_effect=latex_norm.NormError("库坏了")), \
                mock.patch.object(notation, "_CACHE", dict(_EMPTY_CACHE)):
            self.assertEqual(notation.clean(r"$A=\emptyset$"), r"$A=\varnothing$")


if __name__ == "__main__":
    unittest.main()
