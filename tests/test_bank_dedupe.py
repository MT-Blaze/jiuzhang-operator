"""查重引擎契约（原 core-bank 查重测试的 v15 等价改写）。

查重判据落在 SDK 单源（``jzo_plugin_sdk.dedupe``），扫描/合并由插件
``compat_dedupe`` 实现；本文件守住原来的五组底线：

1. **归一只到排版级**：定界符、全半角、全角句读、多余空格归一；ASCII 的
   ``!`` / ``:`` / ``()`` 一个都不许吞；
2. **选项顺序与配图进指纹**：选项正文排序后入摘要，配图 URI 不同即两道题；
   答案/解析/难度/备注不进指纹；
3. **扫描零副作用**：扫完全库一字不动；
4. **合并先核对后提交**：搬运分类/来源/扩展 + 追加解法 + 删副本同在一个事务，
   写失败或核对不过整事务回滚；
5. **保留项是事实来源**：题干/答案/难度/题型原样不动；同名扩展键保留项赢，
   只报冲突；副本独有键与配图必须搬走。

原用例 → 新用例映射见各测试 docstring。运行：
``.venv/Scripts/python.exe -m unittest tests.test_bank_dedupe``
"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import wire  # noqa: E402
from app.core.config import plugin_source_root, settings  # noqa: E402
from jzo_plugin_sdk import dedupe as sdk_dedupe  # noqa: E402
from jzo_plugin_sdk.errors import BankNotFound  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"

KX_A = "tp_kx00000001"
KX_B = "tp_kx00000002"
KX_C = "tp_kx00000003"

STEM_KEEP = "若 $a>b>0$，则下列不等式成立的是（　　）"
STEM_TYPED = "若 \\(a>b>0\\)，则下列不等式成立的是（　　）"
STEM_PLAIN = "若$a > b > 0$ ， 则下列不等式成立的是(  )"

OPTIONS = [
    {"key": "A", "content": "$2a>2b$"},
    {"key": "B", "content": "$\\ln a>\\ln b$"},
    {"key": "C", "content": "$a^{2}>b^{2}$"},
    {"key": "D", "content": "$\\dfrac{1}{a}<\\dfrac{1}{b}$"},
]
SOLUTION_KEEP = "因为 $a>b>0$，两边同乘 2 得 $2a>2b$，故选 A。"
SOLUTION_OTHER = "**解析**：由 $a>b>0$ 取对数单调性知 $\\ln a>\\ln b$，故选 B。"
SOLUTION_PAIR = "求导得 $f'(x)=3x^{2}-1$，代 $x=1$ 得 $2$。"
SOLUTION_PAIR_LOOSE = "求导得 $f' ( x )=3 x^{2}-1$ ，  代 $x=1$ 得 $2$ 。"

# intake_document 的记号标准化（> → \gt、< → \lt、纯数字去数学壳）后的落库形态。
STEM_KEEP_STORED = "若 $a\\gt b\\gt0$，则下列不等式成立的是（　　）"
SOLUTION_KEEP_STORED = "因为 $a\\gt b\\gt0$，两边同乘 2 得 $2a\\gt2b$，故选 A。"
SOLUTION_OTHER_STORED = "**解析**：由 $a\\gt b\\gt0$ 取对数单调性知 $\\ln a\\gt\\ln b$，故选 B。"


def _doc(question_id: str, *, stem: str, qtype: str = "single_choice",
         options: list[dict] | None = None, answer: dict | None = None,
         solution: str | None = None, difficulty: str = "L2",
         grade: str = "高一", taxonomy: list[str] | None = None,
         extensions: dict | None = None, images: list[dict] | None = None) -> dict:
    merged = {
        "org.jiuzhang.core-bank.grade": {"grade": grade},
        **(extensions or {}),
    }
    document = {
        "schema_version": "1.0",
        "id": question_id,
        # 契约 3.0 两层模型：根上必须给 stem_key/prompt；这里按题号派生稳定键，
        # 让查重用例各自是独立题干（同正文的重复由查重引擎按正文判，不靠题干键）。
        "stem_key": "s_" + question_id[2:],
        "prompt": "",
        "type": qtype,
        "stem": stem,
        "answer": answer or {"kind": "choice", "choice_keys": ["A"], "final": "A"},
        "difficulty": difficulty,
        "extensions": merged,
        "meta": {"status": "published"},
    }
    if options is None:
        document["options"] = [dict(item) for item in OPTIONS]
    elif options:
        document["options"] = options
    if solution is not None:
        document["solution"] = solution
    if taxonomy:
        document["taxonomy"] = {"knowledge_point_ids": taxonomy}
    if images:
        document["images"] = images
    return document


def _shuffled_options() -> list[dict]:
    return [{"key": item["key"], "content": other["content"]}
            for item, other in zip(OPTIONS, reversed(OPTIONS))]


QUESTION_DOCS = [
    _doc("q_dup00001", stem=STEM_KEEP, answer={"kind": "choice", "choice_keys": ["A"], "final": "A"},
         solution=SOLUTION_KEEP, taxonomy=[KX_A],
         extensions={"org.jiuzhang.editor": {"note": "保留项备注"}}),
    _doc("q_dup00002", stem=STEM_KEEP, options=_shuffled_options(),
         answer={"kind": "choice", "choice_keys": ["B"], "final": "B"},
         difficulty="L3", solution=SOLUTION_OTHER, taxonomy=[KX_B]),
    _doc("q_dup00003", stem=STEM_PLAIN, grade="高二", solution=SOLUTION_OTHER,
         taxonomy=[KX_A, KX_C],
         extensions={"org.jiuzhang.core-bank.migration": {"flags": ["answer_absent"]}}),
    _doc("q_pair0001", stem="已知 $f(x)=x^{3}-x$，则 $f'(1)=$ ____。", qtype="fill_blank",
         options=[], answer={"kind": "text", "content": "2", "final": "2"},
         solution=SOLUTION_PAIR, taxonomy=[KX_C]),
    _doc("q_pair0002", stem="已知 $f(x)=x^{3}-x$，则 $f'(1)=$ ____。", qtype="fill_blank",
         options=[], answer={"kind": "text", "content": "2", "final": "2"},
         solution=SOLUTION_PAIR_LOOSE, taxonomy=[KX_C]),
    _doc("q_solo0001", stem="计算 $5!$ 与 $3:2$ 的商是（　　）",
         options=[{"key": "A", "content": "$60$"}, {"key": "B", "content": "$1.5$"}],
         taxonomy=[KX_A]),
]

SOURCE_A = {"paper_title": "2026 级高一期中", "question_no": "1", "year": 2026, "exam_type": "期中"}
SOURCE_B = {"paper_title": "2025 级高一期末", "question_no": "7", "year": 2025, "exam_type": "期末"}
SOURCE_PAIR = {"paper_title": "2026 级高一期中", "question_no": "12", "year": 2026, "exam_type": "期中"}
QUESTION_SOURCES = [
    [SOURCE_A], [SOURCE_B], [SOURCE_A], [SOURCE_PAIR], [SOURCE_PAIR], [SOURCE_B],
]


class DedupeCase(unittest.TestCase):
    """公共夹具：一座隔离临时库，每个用例重建，互不留状态。"""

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
        self.addCleanup(self._restore_env)
        self.addCleanup(bank_v2_support.uninstall)
        self.service = bank_v2_support.init_bank()
        package = self.service.__class__.__module__
        self.dedupe = sys.modules[package + ".bank_engine.compat_dedupe"]
        self.db_path = Path(self.tmp.name) / "banks" / f"{PLUGIN_ID}.v2.db"
        self._seed_topics()
        self.ids: dict[str, str] = {}
        for document, sources in zip(QUESTION_DOCS, QUESTION_SOURCES):
            created = bank_v2_support.create_question(
                PLUGIN_ID, document, sources=sources)
            self.ids[str(document["id"])] = str(created["id"])

    def q(self, supplied_id: str) -> str:
        """录题按契约重发 ID：测试里用原编号取实际 ID。"""
        return self.ids[supplied_id]

    def _seed_topics(self) -> None:
        con = sqlite3.connect(self.db_path)
        try:
            subject = int(con.execute(
                "SELECT id FROM dict_subjects ORDER BY id LIMIT 1").fetchone()[0])
            con.executemany(
                "INSERT INTO dim_knowledge_points"
                " (id, name, code, sort_order, subject_id, parent_id)"
                " VALUES (?, ?, ?, ?, ?, NULL)",
                [(9001, "不等式性质", KX_A, 0, subject),
                 (9002, "对数比较", KX_B, 1, subject),
                 (9003, "平方比较", KX_C, 2, subject)],
            )
            con.commit()
        finally:
            con.close()

    def _restore_env(self) -> None:
        for key, value in zip(("JZO_DATA_DIR", "JZO_PLUGINS_DIR"), self._saved[:2]):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        settings.workspace_id = self._saved[2]

    def _sql(self, statement: str, params: tuple = ()) -> list[sqlite3.Row]:
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        try:
            rows = list(con.execute(statement, params))
            con.commit()
            return rows
        finally:
            con.close()

    def _live_questions(self) -> int:
        return int(self._sql(
            "SELECT COUNT(*) AS n FROM questions WHERE deleted_at IS NULL")[0]["n"])

    def _row(self, question_id: str) -> dict:
        return self.bank.get_question(PLUGIN_ID, question_id)

    def _scan(self) -> dict:
        return self.bank.duplicate_groups(PLUGIN_ID)

    def _merge(self, primary: str, copies: list[str]) -> dict:
        return self.bank.merge_questions(PLUGIN_ID, primary, copies)


class FingerprintTest(DedupeCase):
    """指纹口径：排版差异要撞在一起，语义差异必须分开。"""

    def _mark(self, *, qtype: str = "single_choice", stem: str = STEM_KEEP,
              options: list | None = None, extensions: dict | None = None) -> str:
        return sdk_dedupe.fingerprint(
            qtype, stem,
            OPTIONS if options is None else options,
            extensions or {})

    def test_01_typography_differences_share_one_fingerprint(self) -> None:
        """原 #01。"""
        self.assertEqual(sdk_dedupe.normalize_text(STEM_TYPED),
                         sdk_dedupe.normalize_text(STEM_PLAIN),
                         "反斜杠定界符、全半角括号、全角句读与多余空格必须归一到同一个串")
        self.assertEqual(self._mark(), self._mark(stem=STEM_PLAIN))
        self.assertEqual(self._mark(), self._mark(stem=STEM_TYPED))

    def test_02_dfrac_and_frac_are_the_same_math(self) -> None:
        """原 #02。"""
        plain = [{**item, "content": item["content"].replace("\\dfrac", "\\frac")}
                 for item in OPTIONS]
        self.assertEqual(self._mark(), self._mark(options=plain))

    def test_03_option_order_is_normalised_but_content_is_not(self) -> None:
        """原 #03。"""
        self.assertEqual(self._mark(), self._mark(options=_shuffled_options()),
                         "A/B 顺序打乱的同款题算重复")
        changed = [{"key": "A", "content": "$2a<2b$"}, *OPTIONS[1:]]
        self.assertNotEqual(self._mark(), self._mark(options=changed),
                            "选项正文改一个符号就是另一道题")

    def test_04_images_take_part_in_the_fingerprint(self) -> None:
        """原 #04。"""
        first = {"org.jiuzhang.core-bank.images": {
            "images": [{"id": "img_1", "role": "stem", "uri": "/static/uploads/a.png"}]}}
        second = {"org.jiuzhang.core-bank.images": {
            "images": [{"id": "img_2", "role": "stem", "uri": "/static/uploads/b.png"}]}}
        self.assertNotEqual(self._mark(), self._mark(extensions=first),
                            "带图与不带图不算同一道")
        self.assertNotEqual(self._mark(extensions=first), self._mark(extensions=second))

    def test_05_content_outside_the_stem_does_not_split_a_group(self) -> None:
        """原 #05：答案/解析/难度/备注不进指纹。"""
        self.assertEqual(self._mark(), self._mark(
            extensions={"org.jiuzhang.editor": {"note": "教师备注"}}))
        self.assertEqual(self._mark(), self._mark(
            extensions={"org.jiuzhang.core-bank.grade": {"grade": "高二"}}))

    def test_06_ascii_punctuation_survives_normalisation(self) -> None:
        """原 #06：``!`` 阶乘、``:`` 比、``()`` 分组都不许被吞。"""
        self.assertNotEqual(self._mark(stem="计算 $5!$"), self._mark(stem="计算 $5$"))
        self.assertNotEqual(self._mark(stem="比 $3:2$"), self._mark(stem="比 $32$"))
        self.assertNotEqual(self._mark(stem="$f(g(x))$"), self._mark(stem="$fg(x)$"))

    def test_07_question_type_is_part_of_the_fingerprint(self) -> None:
        """原 #07。"""
        self.assertNotEqual(self._mark(), self._mark(qtype="multiple_choice"))


class ScanTest(DedupeCase):
    """只读扫描：分组、全量出参与零副作用。"""

    def test_08_groups_and_counters(self) -> None:
        """原 #08。"""
        report = self._scan()
        self.assertEqual(report["scanned"], 6)
        self.assertEqual(report["group_count"], 2)
        self.assertEqual(report["redundant"], 3, "(3-1)+(2-1)")
        self.assertEqual(report["truncated"], 0)
        self.assertEqual(sorted(group["count"] for group in report["groups"]), [2, 3])
        big = report["groups"][0]
        self.assertEqual(big["count"], 3, "大组排前面")
        self.assertEqual(len(big["documents"]), 3, "每组必须带全量结构")

    def test_09_documents_use_the_read_path_contract(self) -> None:
        """原 #09：出参走题库读路径装配（契约文档形状）。"""
        big = next(group for group in self._scan()["groups"] if group["count"] == 3)
        first = next(document for document in big["documents"]
                     if document["id"] == self.q("q_dup00001"))
        self.assertEqual(first["id"], self.q("q_dup00001"))
        self.assertEqual(first["schema_version"], "3.2")
        self.assertEqual(len(first["options"]), 4)
        self.assertEqual(first["answer"]["choice_keys"], ["A"])
        self.assertEqual(first["difficulty"], "L2")
        self.assertEqual(first["source"]["paper_title"], "2026 级高一期中")
        self.assertEqual(first["taxonomy"]["knowledge_point_ids"], [KX_A])
        self.assertIn("org.jiuzhang.editor", first["extensions"])

    def test_10_differing_fields_lights_up_every_real_difference(self) -> None:
        """原 #10。"""
        report = self._scan()
        big = next(group for group in report["groups"] if group["count"] == 3)
        self.assertEqual(big["differing_fields"],
                         ["answer", "difficulty", "extensions", "grade", "solution",
                          "sources", "topics"])
        pair = next(group for group in report["groups"] if group["count"] == 2)
        self.assertEqual(pair["differing_fields"], [],
                         "两份解析只差空格与全角句读，归一后同一句话，不该点亮任何字段")

    def test_11_scan_leaves_the_library_untouched(self) -> None:
        """原 #11。"""
        before = (self._live_questions(), int(self._sql(
            "SELECT COUNT(*) AS n FROM question_knowledge_map")[0]["n"]))
        digest = self._digest()
        self._scan()
        self.assertEqual(before, (self._live_questions(), int(self._sql(
            "SELECT COUNT(*) AS n FROM question_knowledge_map")[0]["n"])))
        self.assertEqual(digest, self._digest(), "扫描一个字都不许改")

    def test_12_truncation_is_reported_not_hidden(self) -> None:
        """原 #12。"""
        module = self.dedupe
        original = module.MAX_GROUPS
        try:
            module.MAX_GROUPS = 1
            report = self._scan()
        finally:
            module.MAX_GROUPS = original
        self.assertEqual(report["group_count"], 2, "总组数仍按全库报")
        self.assertEqual(report["truncated"], 1, "被截掉的组数要如实报出来")
        self.assertEqual(len(report["groups"]), 1)

    def _digest(self) -> str:
        # v18 两层模型：题干正文/题型格式在 stems，问法级属性在 questions。
        rows = self._sql(
            "SELECT q.id, s.stem, s.format_id, q.difficulty_id, q.status, q.revision"
            " FROM questions q JOIN stems s ON s.id = q.stem_id ORDER BY q.id")
        return wire.dumps([tuple(row) for row in rows], ensure_ascii=False)


class MergeTest(DedupeCase):
    """收敛合并：搬运、追加解法、删副本与核对回滚。"""

    def test_13_links_sources_and_copies_converge(self) -> None:
        """原 #13。"""
        report = self._merge(self.q("q_dup00001"), [self.q("q_dup00002"), self.q("q_dup00003")])
        self.assertTrue(report["same_fingerprint"])
        self.assertEqual(report["fingerprint_mismatch"], [])
        self.assertEqual((report["questions_before"], report["questions_after"]), (6, 4))
        self.assertEqual(self._live_questions(), 4)
        for copy_id in (self.q("q_dup00002"), self.q("q_dup00003")):
            with self.assertRaises(BankNotFound):
                self._row(copy_id)
        kept = self._row(self.q("q_dup00001"))
        self.assertEqual(kept["taxonomy"]["knowledge_point_ids"], [KX_A, KX_B, KX_C],
                         "副本独有的知识点要搬到保留项上，且排在原挂载之后")
        sources = self.bank.question_sources(PLUGIN_ID, self.q("q_dup00001"))["items"]
        self.assertEqual({(item["paper_title"], item["question_no"]) for item in sources},
                         {("2026 级高一期中", "1"), ("2025 级高一期末", "7")},
                         "副本独有的来源要搬过来")
        self.assertIn("org.jiuzhang.core-bank.migration", kept["extensions"],
                      "副本独有的单题备注要搬过来")
        self.assertIn("org.jiuzhang.editor", kept["extensions"],
                      "保留项自己的备注不许被动")
        self.assertEqual(report["moved"]["topics"], sorted([KX_B, KX_C]))
        self.assertEqual(report["moved"]["sources"], ["2025 级高一期末#7"])
        self.assertEqual(report["moved"]["extensions"],
                         ["org.jiuzhang.core-bank.migration"])
        self.assertEqual((kept["stem"], kept["answer"]["choice_keys"],
                          kept["difficulty"], kept["type"]),
                         (STEM_KEEP_STORED, ["A"], "L2", "single_choice"),
                         "题干/答案/难度/题型一律原样保留")

    def test_14_solutions_are_appended_once_per_distinct_method(self) -> None:
        """原 #14。"""
        report = self._merge(self.q("q_dup00001"), [self.q("q_dup00002"), self.q("q_dup00003")])
        solution = self._row(self.q("q_dup00001"))["solution"]
        self.assertEqual(report["solution_appended_from"], [self.q("q_dup00002")],
                         "q_dup00003 与 q_dup00002 解法相同，不该再堆一段")
        self.assertIn("**解法二**", solution)
        self.assertNotIn("**解法三**", solution)
        self.assertTrue(solution.startswith(SOLUTION_KEEP_STORED), "保留项原解析必须打头")
        self.assertIn(SOLUTION_OTHER_STORED, solution)

    def test_15_primary_without_solution_adopts_the_copy_plainly(self) -> None:
        """原 #15。"""
        self._sql("DELETE FROM question_solutions WHERE question_id = ?",
                  (self.q("q_pair0001"),))
        self.bank.update_question(PLUGIN_ID, self.q("q_pair0002"),
                                  {"solution": SOLUTION_OTHER})
        report = self._merge(self.q("q_pair0001"), [self.q("q_pair0002")])
        solution = self._row(self.q("q_pair0001"))["solution"]
        self.assertEqual(solution, SOLUTION_OTHER_STORED,
                         "保留项本就没有解析时，副本那段是解法一，不许顶着「解法二」")
        self.assertNotIn("解法", solution)
        self.assertEqual(report["solution_appended_from"], [self.q("q_pair0002")])

    def test_16_extension_conflicts_are_reported_not_merged(self) -> None:
        """原 #16：同名键保留项赢，只报冲突。"""
        self._sql(
            "INSERT OR REPLACE INTO question_extensions"
            " (question_id, namespace, ext_key, ext_type, ext_value)"
            " VALUES (?, 'org.jiuzhang.editor', 'note', 'str', '副本备注')",
            (self.q("q_dup00002"),))
        report = self._merge(self.q("q_dup00001"), [self.q("q_dup00002")])
        kept = self._row(self.q("q_dup00001"))
        self.assertEqual(kept["extensions"]["org.jiuzhang.editor"], {"note": "保留项备注"},
                         "同名键保留项赢：底座不合成插件私有数据（AGENTS §3）")
        self.assertEqual(report["moved"]["conflict_extensions"], ["org.jiuzhang.editor"])
        self.assertEqual(report["moved"]["extensions"], [])

    def test_17_images_of_the_copy_survive_a_forced_merge(self) -> None:
        """原 #17。"""
        self.bank.update_question(PLUGIN_ID, self.q("q_dup00002"), {"images": [
            {"id": "img_9", "role": "stem", "uri": "/static/uploads/copy.png"}]})
        report = self._merge(self.q("q_dup00001"), [self.q("q_dup00002")])
        self.assertFalse(report["same_fingerprint"],
                         "带图与不带图本不是同一指纹，这是老师强制合并的")
        self.assertEqual(report["fingerprint_mismatch"], [self.q("q_dup00002")])
        kept = self._row(self.q("q_dup00001"))
        self.assertEqual(kept["images"][0]["uri"], "/static/uploads/copy.png",
                         "老师的配图不许随副本一起消失")
        self.assertEqual(report["moved"]["extensions"],
                         ["org.jiuzhang.core-bank.images"])

    def test_18_write_failure_rolls_the_whole_merge_back(self) -> None:
        """原 #18：真写失败时整事务回滚。"""
        self._sql(
            "CREATE TRIGGER boom BEFORE INSERT ON question_answers"
            f" WHEN NEW.question_id = '{self.q('q_dup00001')}'"
            " BEGIN SELECT RAISE(ABORT, '模拟中断'); END")
        with self.assertRaises(self.dedupe.MergeRejected) as ctx:
            self._merge(self.q("q_dup00001"), [self.q("q_dup00002"), self.q("q_dup00003")])
        self.assertIn("回滚", str(ctx.exception))
        self.assertEqual(self._live_questions(), 6, "回滚不彻底：副本被删掉了")
        kept = self._row(self.q("q_dup00001"))
        self.assertEqual(kept["solution"], SOLUTION_KEEP_STORED)
        self.assertNotIn("org.jiuzhang.core-bank.migration", kept["extensions"])
        self._sql("DROP TRIGGER boom")
        report = self._merge(self.q("q_dup00001"), [self.q("q_dup00002"), self.q("q_dup00003")])
        self.assertEqual(report["questions_after"], 4, "回滚后库仍然干净，可以直接重跑")

    def test_19_failed_reconciliation_blocks_the_commit(self) -> None:
        """原 #19：核对不过就不许提交（副本没删净 → 整事务回滚）。"""
        with mock.patch.object(self.dedupe, "_delete_in", return_value=None):
            with self.assertRaises(self.dedupe.MergeRejected) as ctx:
                self._merge(self.q("q_dup00001"), [self.q("q_dup00002")])
        self.assertIn("核对", str(ctx.exception))
        self.assertEqual(self._live_questions(), 6)
        self.assertEqual(self._row(self.q("q_dup00001"))["solution"], SOLUTION_KEEP_STORED)

    def test_20_search_keeps_no_ghost_of_the_copy(self) -> None:
        """原 #20 的 v15 口径：删掉的副本不许再被搜到。"""
        self._merge(self.q("q_dup00001"), [self.q("q_dup00002")])
        items, _total = self.bank.list_questions(
            PLUGIN_ID, search=self.q("q_dup00002"))
        self.assertEqual(items, [], "搜索里留着已删副本，点进去就是 404")
        items, _total = self.bank.list_questions(
            PLUGIN_ID, search=self.q("q_dup00001"))
        self.assertEqual([item["id"] for item in items], [self.q("q_dup00001")])

    def test_21_rejected_inputs_leave_the_library_alone(self) -> None:
        """原 #21。"""
        cases = [
            ((self.q("q_dup00001"), []), self.dedupe.MergeRejected, "副本列表为空"),
            ((self.q("q_dup00001"), [self.q("q_dup00001")]), self.dedupe.MergeRejected,
             "不能同时出现在副本列表里"),
            ((self.q("q_dup00001"), [self.q("q_dup00002"), self.q("q_dup00002")]),
             self.dedupe.MergeRejected, "重复出现"),
            ((self.q("q_dup00001"), ["1"]), self.dedupe.MergeRejected, "不是合法题目 ID"),
            ((self.q("q_dup00001"), self.q("q_dup00002")), self.dedupe.MergeRejected,
             "副本列表必须是"),
            ((self.q("q_dup00001"), [f"q_copy{i:05d}" for i in range(21)]),
             self.dedupe.MergeRejected, "一次最多合并"),
            (("q_ghost0001", [self.q("q_dup00002")]), BankNotFound, "题库中没有题目"),
        ]
        for args, expected, needle in cases:
            with self.subTest(args=args[1] if isinstance(args[1], list) else "str"):
                with self.assertRaises(expected) as ctx:
                    self._merge(*args)
                self.assertIn(needle, str(ctx.exception))
        self.assertEqual(self._live_questions(), 6, "被拒的合并一条都不许动库")
        self.assertEqual(self._row(self.q("q_dup00001"))["solution"], SOLUTION_KEEP_STORED)


if __name__ == "__main__":
    unittest.main()
