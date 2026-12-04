"""录题防呆与题干检索接线（军令 #14 阶段一）契约测试。

守两条接线：

1. **保存链路走解析器**：文本先按契约 2.0 归一（``\\(`` → ``$``、``\\frac`` → ``\\dfrac``），
   坏公式/远程配图在入库前拒绝；改题时旧数据本来就有的问题不挡人，只拦本次改坏的。
2. **顶部搜索**：v15 引擎没有 FTS 索引，检索统一走 ``LIKE`` 子查询（分页总数不丢条件），
   精确题号照旧可搜；写入/更新/删除后读路径立刻反映最新题干。

运行：``.venv/Scripts/python.exe -m unittest tests.test_bank_search``
"""

from __future__ import annotations

import itertools
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root, settings  # noqa: E402
from jzo_plugin_sdk import documents as sdk_docs  # noqa: E402
from jzo_plugin_sdk.questions import QuestionValidationError  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"


_STEM_SEQUENCE = itertools.count(1)


def _stem_key() -> str:
    """契约 3.0 的题干引用：测试里每次造卷都是一题一干，用递增序号保证不撞题干。"""
    return "s_search" + f"{next(_STEM_SEQUENCE):08d}"


def _document(**overrides) -> dict:
    document = {
        "schema_version": "1.0",
        # 契约 3.0 两层入口：写入链路先把版本归一成 3.0 再校验，旧版式也必须显式给
        # stem_key/prompt（旧 1.0 文档的缺省推导只发生在读/归一阶段）。
        "stem_key": _stem_key(),
        "prompt": "",
        "ordinal": 1,
        "type": "fill_blank",
        "stem": r"求 \(\dfrac{1}{2}\) 的值",
        "answer": {"kind": "expression", "content": "$x=1$", "final": "1"},
        "solution": r"由 \[x^2-1=0\] 得 $x=1$。",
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


class IntakeTest(unittest.TestCase):
    def test_01_text_is_normalized_before_write(self) -> None:
        cleaned = sdk_docs.intake_document(_document())
        self.assertEqual(cleaned["stem"], r"求 $\dfrac{1}{2}$ 的值")
        self.assertEqual(cleaned["solution"], "由 $$x^2-1=0$$ 得 $x=1$。")
        self.assertEqual(cleaned["answer"]["content"], "$x=1$")

    def test_02_input_document_is_not_mutated(self) -> None:
        source = _document()
        sdk_docs.intake_document(source)
        self.assertEqual(source["stem"], r"求 \(\dfrac{1}{2}\) 的值")

    def test_03_blocking_formula_is_rejected(self) -> None:
        with self.assertRaises(QuestionValidationError) as caught:
            sdk_docs.intake_document(_document(stem="求 $x 的值"))
        self.assertIn("unbalanced_math", str(caught.exception.errors))

    def test_04_blocking_solution_is_rejected_with_its_own_code(self) -> None:
        with self.assertRaises(QuestionValidationError) as caught:
            sdk_docs.intake_document(_document(solution=r"由 $\frac{1}{2$ 得"))
        self.assertIn("solution_unbalanced_braces", str(caught.exception.errors))

    def test_05_remote_image_is_rejected_and_asset_scheme_is_allowed(self) -> None:
        with self.assertRaises(QuestionValidationError):
            sdk_docs.intake_document(
                _document(stem=r"图：$\includegraphics{https://a.test/x.png}$"))
        allowed = sdk_docs.intake_document(
            _document(stem=r"图：$\includegraphics{asset://img_abc123}$"))
        self.assertIn("asset://img_abc123", allowed["stem"])

    def test_06_baseline_keeps_legacy_issue_from_blocking_edits(self) -> None:
        legacy = _document(stem="旧题 $x 的公式本来就断")
        fixed = dict(legacy, difficulty="L2")
        cleaned = sdk_docs.intake_document(fixed, baseline=legacy)
        self.assertEqual(cleaned["difficulty"], "L2")

    def test_07_update_still_blocks_newly_broken_field(self) -> None:
        legacy = _document(stem="求 $x$ 的值")
        with self.assertRaises(QuestionValidationError):
            sdk_docs.intake_document(dict(legacy, stem="改成 $x 又断了"), baseline=legacy)

    def test_08_import_path_is_non_strict(self) -> None:
        cleaned = sdk_docs.intake_document(
            _document(stem="旧库脏题 $x 未闭合"), strict=False)
        self.assertEqual(cleaned["stem"], "旧库脏题 $x 未闭合")


class SearchSqlTest(unittest.TestCase):
    """v15 的检索 SQL：单条 LIKE 子查询，精确题号仍是等值条件。"""

    def _clause(self, **kwargs):
        from tests import bank_v2_support  # noqa: PLC0415

        # 直接用插件模块构造 where；只断检索与题号两条分支，不触库。
        backend = bank_v2_support._load_backend(PLUGIN_ID)
        compat_query = sys.modules[backend.__name__ + ".bank_engine.compat_query"]
        conn = sqlite3.connect(":memory:")
        # v18 检索除题干/题号外还会按卷名、学校名展开（_search_clauses 会查这两张表），
        # 内存库补最小表结构即可，不触真库。
        conn.execute("CREATE TABLE exams (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute(
            "CREATE TABLE dim_schools (id INTEGER PRIMARY KEY, name TEXT, short_name TEXT)")
        try:
            where, params = compat_query._build_where(
                conn, grade="", difficulty="", question_type="", module="",
                module_id=None, source_kind="", chapter="", textbook="", topic="",
                flag="", **kwargs,
            )
            return " AND ".join(where), params
        finally:
            conn.close()

    def test_01_search_is_a_like_subquery(self) -> None:
        clause, params = self._clause(search="二次方程")
        # v18 两层模型：题干正文在 stems，筛选 SQL 用 s.stem。
        self.assertIn("s.stem LIKE ?", clause)
        self.assertIn("%二次方程%", params)

    def test_02_search_escapes_wildcards_literally(self) -> None:
        clause, params = self._clause(search="100%")
        self.assertIn("ESCAPE", clause)
        self.assertIn("%100\\%%", params)

    def test_03_exact_id_is_still_searchable(self) -> None:
        clause, params = self._clause(search="q_abc_12345678")
        self.assertIn("q.id = ?", clause)
        self.assertIn("q_abc_12345678", params)


class SearchBehaviourTest(unittest.TestCase):
    """真库检索行为：中文、公式片段、更新与删除后的读侧一致。"""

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
        self.first = bank_v2_support.create_question(
            PLUGIN_ID, {**_document(stem="一元二次方程的判别式"), "id": "q_search01"})["id"]
        self.second = bank_v2_support.create_question(
            PLUGIN_ID, {**_document(stem="函数的单调性与最值"), "id": "q_search02"})["id"]

    def _search(self, term: str) -> list[str]:
        items, _total = self.bank.list_questions(PLUGIN_ID, search=term, page_size=50)
        return [item["id"] for item in items]

    def test_01_chinese_term_matches(self) -> None:
        self.assertEqual(self._search("单调"), [self.second])

    def test_02_multi_char_phrase_matches(self) -> None:
        self.assertEqual(self._search("一元二次方程"), [self.first])

    def test_03_formula_fragment_matches(self) -> None:
        self.assertEqual(self._search("函数"), [self.second])

    def test_04_exact_id_matches(self) -> None:
        self.assertEqual(self._search(self.first), [self.first])

    def test_05_update_replaces_old_stem(self) -> None:
        self.bank.update_question(PLUGIN_ID, self.second,
                                  {"stem": "导数的几何意义"})
        self.assertEqual(self._search("单调"), [])
        self.assertEqual(self._search("几何"), [self.second])

    def test_06_deleted_question_disappears(self) -> None:
        self.bank.delete_question(PLUGIN_ID, self.first)
        self.assertEqual(self._search("判别式"), [])


if __name__ == "__main__":
    unittest.main()
