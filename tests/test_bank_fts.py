"""v15 题干检索守卫（原 FTS5 预研契约的等价改写）。

v15 引擎不再建 FTS5 虚拟表，检索统一走 ``stem LIKE ? ESCAPE '\\'``。
本文件保留原 ``tests.test_bank_fts`` 的覆盖意图，逐条映射到 LIKE 口径：

- 单字/多字中文短语按子串命中，顺序有意义（``数函`` 不命中 ``函数``）；
- 拉丁与公式片段原样参与匹配；通配符不生效、按字面量查；
- 更新题干后旧词失效、删除后彻底不可见；
- 结果条数受分页上限约束；空白查询视为不设过滤。

原用例 → 新用例映射见各测试 docstring。运行：
``.venv/Scripts/python.exe -m unittest tests.test_bank_fts``
"""

from __future__ import annotations

import itertools
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root, settings  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"


_STEM_SEQUENCE = itertools.count(1)


def _stem_key() -> str:
    """契约 3.0 的题干引用：测试里每次造卷都是一题一干，用递增序号保证不撞题干。"""
    return "s_fts" + f"{next(_STEM_SEQUENCE):08d}"


def _document(**overrides) -> dict:
    document = {
        "schema_version": "1.0",
        # 契约 3.0 两层入口：写入链路先把版本归一成 3.0 再校验，旧版式也必须显式给
        # stem_key/prompt（旧 1.0 文档的缺省推导只发生在读/归一阶段）。
        "stem_key": _stem_key(),
        "prompt": "",
        "ordinal": 1,
        "type": "fill_blank",
        "stem": "占位题干",
        "answer": {"kind": "expression", "content": "$x=1$", "final": "1"},
        "difficulty": "basic",
        "extensions": {"org.jiuzhang.editor": {"grade": "高一"}},
        "meta": {
            "created_at": "2026-10-22T20:00:00+08:00",
            "updated_at": "2026-10-22T20:00:00+08:00",
            "revision": 1,
            "status": "published",
            "author": "测试",
        },
    }
    document.update(overrides)
    return document


def _compat_modules():
    from tests import bank_v2_support  # noqa: PLC0415

    backend = bank_v2_support._load_backend(PLUGIN_ID)
    return (
        sys.modules[backend.__name__ + ".bank_engine.compat_query"],
        sys.modules[backend.__name__ + ".bank_engine.compat_store"],
    )


class LikePrimitiveTest(unittest.TestCase):
    """SQL 层原语：``_like`` 包裹、转义与 ``_clean`` 的裁剪。"""

    def setUp(self) -> None:
        self.compat_query, self.compat_store = _compat_modules()

    def test_01_cjk_phrase_is_wrapped_as_substring(self) -> None:
        """原 SegmentTest#01：中文按整串做子串匹配。"""
        self.assertEqual(self.compat_query._like("一元二次方程"), "%一元二次方程%")

    def test_02_latin_and_formulas_stay_whole(self) -> None:
        """原 SegmentTest#02：拉丁与公式片段原样进入模式。"""
        self.assertEqual(self.compat_query._like("f(x)=x^2"), "%f(x)=x^2%")

    def test_03_whitespace_is_trimmed(self) -> None:
        """原 SegmentTest#03：两端空白被裁掉，中间空白保留。"""
        self.assertEqual(
            self.compat_store._clean("  函数\n\t与导数  ", 100), "函数\n\t与导数")

    def test_04_non_string_is_empty(self) -> None:
        """原 SegmentTest#04：None 归一为空串。"""
        self.assertEqual(self.compat_store._clean(None, 100), "")

    def test_05_wildcards_are_escaped_literally(self) -> None:
        """原 FtsTableTest#09 的等价物：查询里的 %/_ 不当通配符。"""
        self.assertEqual(self.compat_query._like("100%"), "%100\\%%")
        self.assertEqual(self.compat_query._like("a_b"), "%a\\_b%")


class SearchBehaviourTest(unittest.TestCase):
    """真库检索：命中、顺序、公式、通配、更新与删除。"""

    def setUp(self) -> None:
        from tests import bank_v2_support  # noqa: PLC0415

        self.bank = bank_v2_support
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"), os.environ.get("JZO_PLUGINS_DIR"),
                       settings.workspace_id)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        settings.workspace_id = None

        def restore() -> None:
            for key, value in zip(("JZO_DATA_DIR", "JZO_PLUGINS_DIR"), self._saved[:2]):
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            settings.workspace_id = self._saved[2]

        self.addCleanup(restore)
        self.addCleanup(bank_v2_support.uninstall)
        bank_v2_support.init_bank()
        self.q1 = bank_v2_support.create_question(
            PLUGIN_ID, {**_document(stem="一元二次方程的解法"), "id": "q_fts00001"})["id"]
        self.q2 = bank_v2_support.create_question(
            PLUGIN_ID, {**_document(stem="已知函数 f(x)=x^2，求导数值"), "id": "q_fts00002"})["id"]
        self.q3 = bank_v2_support.create_question(
            PLUGIN_ID, {**_document(stem="导数的几何意义"), "id": "q_fts00003"})["id"]
        self.q4 = bank_v2_support.create_question(
            PLUGIN_ID, {**_document(stem="正确率 100% 的题"), "id": "q_fts00004"})["id"]

    def _search(self, term: str, page_size: int = 50) -> list[str]:
        items, _total = self.bank.list_questions(PLUGIN_ID, search=term, page_size=page_size)
        return [item["id"] for item in items]

    def test_01_two_char_query_matches(self) -> None:
        """原 FtsTableTest#01。"""
        self.assertEqual(self._search("函数"), [self.q2])

    def test_02_multi_char_phrase_matches(self) -> None:
        """原 FtsTableTest#02。"""
        self.assertEqual(self._search("二次方程"), [self.q1])

    def test_03_phrase_order_matters(self) -> None:
        """原 FtsTableTest#03：倒序不构成子串。"""
        self.assertEqual(self._search("数函"), [])

    def test_04_formula_fragment_matches(self) -> None:
        """原 FtsTableTest#04。"""
        self.assertEqual(self._search("x^2"), [self.q2])

    def test_05_upsert_replaces_old_stem(self) -> None:
        """原 FtsTableTest#05：改题干后旧词失效、新词可查。"""
        self.bank.update_question(PLUGIN_ID, self.q3, {"stem": "导数的物理意义"})
        self.assertEqual(self._search("物理"), [self.q3])
        self.assertEqual(self._search("几何"), [])

    def test_06_remove_disappears(self) -> None:
        """原 FtsTableTest#06：删除后不可见，题数同步减少。"""
        self.bank.delete_question(PLUGIN_ID, self.q1)
        self.assertEqual(self._search("方程"), [])
        _items, total = self.bank.list_questions(PLUGIN_ID, page_size=1)
        self.assertEqual(total, 3)

    def test_07_page_size_is_capped_and_respected(self) -> None:
        """原 FtsTableTest#07：条数上限约束在分页层。"""
        for index in range(30):
            self.bank.create_question(
                PLUGIN_ID, {**_document(stem="求函数的解析式"), "id": f"q_lim{index:05d}"})
        self.assertEqual(len(self._search("函数", page_size=5)), 5)
        self.assertEqual(len(self._search("函数", page_size=999)), 31)

    def test_08_blank_query_is_no_filter(self) -> None:
        """原 FtsTableTest#08 的 v15 口径：空白查询等于不过滤（而非空结果）。"""
        _items, total = self.bank.list_questions(PLUGIN_ID, search="   ", page_size=1)
        self.assertEqual(total, 4)

    def test_09_percent_is_a_literal(self) -> None:
        """原 FtsTableTest#09：特殊字符被中和，不改变匹配范围。"""
        self.assertEqual(self._search("100%"), [self.q4])
        self.assertEqual(self._search("100_"), [])

    def test_10_update_keeps_other_questions_searchable(self) -> None:
        """原 FtsTableTest#10：局部更新不破坏其余索引（读侧即时一致）。"""
        self.bank.update_question(PLUGIN_ID, self.q2, {"stem": "集合的交集"})
        self.assertEqual(self._search("单调"), [])
        self.assertEqual(self._search("交集"), [self.q2])
        self.assertEqual(self._search("几何"), [self.q3])

    def test_11_index_is_not_a_separate_table(self) -> None:
        """原 FtsTableTest#11 的反向守卫：v15 不建 ``question_fts`` 虚拟表。"""
        import sqlite3  # noqa: PLC0415

        conn = sqlite3.connect(str(Path(self.tmp.name) / "banks"
                                   / f"{PLUGIN_ID}.v2.db"))
        try:
            names = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        finally:
            conn.close()
        self.assertNotIn("question_fts", names)


if __name__ == "__main__":
    unittest.main()
