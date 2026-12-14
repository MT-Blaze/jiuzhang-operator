# -*- coding: utf-8 -*-
"""作答位落库收口：四条入口写进池子的 doc_json 都只剩一个作答位（2026-12-08 回归）。

病根有两层，本模块两层都钉住：

1. **渲染层**（dist/core_exam_source.js）：旧口径只把「真正空的括号」当作答位，
   手绘空括号 (\\quad) 不算，于是末尾又追一个 \\paren，渲染成「( ) ( )」。
   这里在 Node 里加载**真实的**插件 JS，断言建出来的 exam-zh 源码不再重复。
2. **落库层**：整卷回填 / 单题 AI 识别 / 重切 / 手工保存最后都汇合到
   pending.service._prepare_document，那里对每条文档调 answer_extract.apply；
   收口挂在那一次调用上。四类入口各造一例，回读池子里的 doc_json 断言不重复。

运行：.venv/Scripts/python.exe -m unittest tests.test_answer_slot_finalize
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402
from app.core.content import question_text  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"
EDITOR_DIST = PLUGIN_SOURCE_DIR / "org.jiuzhang.editor" / "dist"

# 末尾手绘空括号后面又跟了一个 \\paren：本回归的病象。允许中缝的句读与公式定界符。
DOUBLED = re.compile(
    r"(?:[（(]\s*[）)]|\\left\s*\(\s*\\right\s*\)"
    r"|\(\s*(?:\\q?quad(?![A-Za-z])|\\hspace\*?\s*\{[^{}]*\}|\\phantom\s*\{[^{}]*\}"
    r"|~|\\[,;:! ]|\s)+\s*\))"
    r"[$ \t\u3000\xa0。．.；;：:！!？?…，,、]*\\paren")

# 真实病题（B-002 第 3 题，2026-12-08 21:49 落库那份）的题干收尾。
BROKEN_STEM = ("若函数 $f(x) = \\begin{cases} x^{2}, & x \\leqslant 0 \\\\ "
               "x + \\dfrac{2}{x} - 5, & x > 0 \\end{cases}$ ，则 $f[f(-1)] = (\\quad)$")


def _options(count: int = 4) -> list[dict]:
    return [{"key": chr(65 + index), "content": "$%d$" % index} for index in range(count)]


def _broken(stem: str = BROKEN_STEM) -> dict:
    """一道结构完整的选择题，题干末尾是「手绘空括号 + \\paren」的重复形态。"""
    return {
        "type": "single_choice",
        "stem_key": "s_" + uuid.uuid4().hex,
        "prompt": "",
        "stem": stem + "\\paren",
        "difficulty": "L2",
        "options": _options(),
        "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
        "solution": "代入得 $f(-1) = 1$，故 $f[f(-1)] = f(1) = -2$，故选：A。",
    }


class FinalizeUnitTest(unittest.TestCase):
    """收口函数本身：只收敛末尾重复作答位，幂等，内容括号不误判。"""

    def test_01_collapses_the_reported_shape(self) -> None:
        document = _broken()
        self.assertIs(question_text.finalize_answer_slots(document), document)
        self.assertEqual(document["stem"], BROKEN_STEM)
        self.assertNotIn("\\paren", document["stem"])
        self.assertIsNone(DOUBLED.search(document["stem"]))

    def test_02_already_clean_document_is_byte_identical(self) -> None:
        for stem in (BROKEN_STEM, "已知 $x^2=1$，则 $x = \\paren$",
                     "则 $m = (1,2)$", "方程的解是 \\fillin"):
            with self.subTest(stem=stem):
                document = {"stem": stem, "type": "single_choice"}
                question_text.finalize_answer_slots(document)
                self.assertEqual(document["stem"], stem, "已收敛的串再跑一次必须不变")
                question_text.finalize_answer_slots(document)
                self.assertEqual(document["stem"], stem)

    def test_03_content_paren_and_non_dict_are_left_alone(self) -> None:
        for stem in ("则 $m = (1,2)$\\paren", "则 $m = (a+b)$", "则 $\\{x\\mid x>0\\}$\\paren"):
            with self.subTest(stem=stem):
                document = {"stem": stem}
                question_text.finalize_answer_slots(document)
                self.assertEqual(document["stem"], stem)
        self.assertEqual(question_text.finalize_answer_slots("不是文档"), {})


class FourEntrancesTest(unittest.TestCase):
    """四条入口各走一遍真写库，回读池子里的 doc_json 断言不重复。"""

    def setUp(self) -> None:
        from app.core.config import settings
        from app.core.pending import service
        from app.core.pending.dedupe import engine as dedupe
        from tests import bank_v2_support as bank

        self.settings = settings
        self.service = service
        self.bank = bank
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"),
                       os.environ.get("JZO_PLUGINS_DIR"), settings.workspace_id)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        os.environ["JZO_PLUGINS_DIR"] = str(PLUGIN_SOURCE_DIR)
        settings.workspace_id = None
        self.addCleanup(self._restore_env)
        self.addCleanup(self._settle_dedupe_threads)
        self.bank.init_bank(PLUGIN_ID, db_path=Path(self.tmp.name) / "banks"
                            / (PLUGIN_ID + ".v2.db"))
        dedupe._scan_cache.clear()
        self.addCleanup(dedupe._scan_cache.clear)

    def _restore_env(self) -> None:
        for key, value in zip(("JZO_DATA_DIR", "JZO_PLUGINS_DIR"), self._saved[:2]):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.settings.workspace_id = self._saved[2]

    def _settle_dedupe_threads(self, timeout: float = 20.0) -> None:
        stragglers = [thread for thread in threading.enumerate()
                      if getattr(thread, "name", "") == "jzo-dedupe-warm"]
        deadline = time.monotonic() + timeout
        for thread in stragglers:
            thread.join(max(0.1, deadline - time.monotonic()))
        alive = [thread.name for thread in stragglers if thread.is_alive()]
        self.assertFalse(alive, "后台初查线程没收口：" + str(alive))

    def _batch(self) -> str:
        return self.service.create_batch(source_name="作答位收口回归.docx")["batch_id"]

    def _stored(self, pending_id: str) -> dict:
        con = sqlite3.connect(str(Path(self.tmp.name) / "pending.db"))
        con.row_factory = sqlite3.Row
        try:
            row = con.execute("SELECT doc_json FROM pending_questions WHERE id = ?",
                              (pending_id,)).fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, "池子里没有这条：" + pending_id)
        return json.loads(row["doc_json"])

    def _place_broken_row(self, batch_id: str, *, answer: bool = True) -> dict:
        """先正常落一条干净题，再把 doc_json 改回「重复作答位」——复刻线上坏数据。

        answer=False 时留空答案、解析里也抽不出答案：整卷回填那条路只有在真的补上
        东西时才会回写，不这样造例就根本走不到写库那一步。
        """
        document = {"type": "single_choice", "stem": BROKEN_STEM,
                    "stem_key": "s_" + uuid.uuid4().hex, "prompt": "",
                    "difficulty": "L2", "options": _options(),
                    "source": {"question_no": "3"},
                    "solution": "故选：A。" if answer else "略。"}
        if answer:
            document["answer"] = {"kind": "choice", "choice_keys": ["A"],
                                  "final": "A"}
        saved = self.service.save_draft(
            [{"question": document, "page_no": 1}], batch_id=batch_id)
        pending_id = saved["saved_ids"][0]
        con = sqlite3.connect(str(Path(self.tmp.name) / "pending.db"))
        try:
            row = con.execute("SELECT doc_json FROM pending_questions WHERE id = ?",
                              (pending_id,)).fetchone()
            document = json.loads(row[0])
            document["stem"] = BROKEN_STEM + "\\paren"
            con.execute("UPDATE pending_questions SET doc_json = ? WHERE id = ?",
                        (json.dumps(document, ensure_ascii=False), pending_id))
            con.commit()
        finally:
            con.close()
        self.assertIsNotNone(DOUBLED.search(self._stored(pending_id)["stem"]),
                             "坏数据没造出来，用例无效")
        return self.service.list_batch_questions(batch_id)["items"][0]

    def _assert_collapsed(self, pending_id: str, label: str) -> str:
        stem = self._stored(pending_id)["stem"]
        self.assertIsNone(DOUBLED.search(stem), "%s 落库后仍重复：%s" % (label, stem[-40:]))
        self.assertEqual(stem, BROKEN_STEM, "%s 落库后应只剩手绘空括号" % label)
        return stem

    def test_01_manual_save_collapses_before_write(self) -> None:
        """手工保存：前端把源码里带 \\paren 的题干直接 save_draft 进来。"""
        batch_id = self._batch()
        saved = self.service.save_draft([{"question": _broken(), "page_no": 1}],
                                        batch_id=batch_id)
        self._settle_dedupe_threads()
        self._assert_collapsed(saved["saved_ids"][0], "手工保存")

    def test_02_single_ai_recognize_back_collapses(self) -> None:
        """单题 AI 识别：recognize.shared.save_back 这条真回填路。"""
        from app.core.ingest.recognize import shared

        batch_id = self._batch()
        item = self._place_broken_row(batch_id)
        document = shared.document_from_ai(
            {"type": "single_choice", "stem": BROKEN_STEM + "\\paren",
             "options": [{"key": option["key"], "content": option["content"]}
                         for option in _options()],
             "answer": {"choice_keys": ["A"], "final": "A"},
             "solution": "故选：A。"},
            item.get("question") or {}, task="ocr")
        self.assertTrue(shared.save_back(item, document, batch_id, "recognize.ai"))
        self._settle_dedupe_threads()
        self._assert_collapsed(item["id"], "单题 AI 识别")

    def test_04_answer_and_solution_math_are_wrapped_before_write(self) -> None:
        """答案/解析里的裸 LaTeX 命令在落库前补定界符（2026-12-14 B-004）。"""
        batch_id = self._batch()
        document = {
            "type": "fill_blank",
            "stem": "已知 $x$ 满足方程，则 $x = \\fillin$",
            "difficulty": "L2",
            "prompt": "",
            "source": {"question_no": "13"},
            "answer": {"kind": "expression", "content": "\\frac{1}{2}",
                       "final": "\\frac{1}{2}"},
            "solution": "(1) m=\\frac{4}{5},\\tan\\alpha=\\frac{3}{4} "
                        "(2) \\sin2\\alpha=\\frac{24}{25}",
        }
        saved = self.service.save_draft([{"question": document, "page_no": 1}],
                                        batch_id=batch_id)
        self._settle_dedupe_threads()
        stored = self._stored(saved["saved_ids"][0])
        self.assertEqual(stored["answer"]["content"], "$\\frac{1}{2}$")
        self.assertEqual(stored["answer"]["final"], "$\\frac{1}{2}$")
        self.assertEqual(
            stored["solution"],
            "(1) $m=\\frac{4}{5},\\tan\\alpha=\\frac{3}{4}$ "
            "(2) $\\sin2\\alpha=\\frac{24}{25}$")
        # 同一道题原样再存一次，公式段不许再包一层。
        self.service.save_draft([{"question": stored, "page_no": 1,
                                  "pending_id": saved["saved_ids"][0]}],
                                batch_id=batch_id)
        self._settle_dedupe_threads()
        again = self._stored(saved["saved_ids"][0])
        self.assertEqual(again["answer"], stored["answer"])
        self.assertEqual(again["solution"], stored["solution"])

    def test_05_legacy_rows_are_wrapped_on_read_without_rewrite(self) -> None:
        """旧批次没写库也要能正确显示：读出来补定界符，库里的原文不动。"""
        batch_id = self._batch()
        document = {
            "type": "fill_blank", "stem": "已知 $x$，则 $x = \\fillin$",
            "difficulty": "L2", "prompt": "", "source": {"question_no": "13"},
            "answer": {"kind": "text", "content": "\\frac{1}{2}",
                       "final": "\\frac{1}{2}"},
            "solution": "(1) m=\\frac{4}{5},\\tan\\alpha=\\frac{3}{4}",
        }
        saved = self.service.save_draft([{"question": document, "page_no": 1}],
                                        batch_id=batch_id)
        pending_id = saved["saved_ids"][0]
        # 复刻旧数据：绕开收口，直接把裸 LaTeX 写回库。
        con = sqlite3.connect(str(Path(self.tmp.name) / "pending.db"))
        try:
            row = con.execute("SELECT doc_json FROM pending_questions WHERE id = ?",
                              (pending_id,)).fetchone()
            legacy = json.loads(row[0])
            legacy["answer"] = {"kind": "text", "content": "\\frac{1}{2}",
                                "final": "\\frac{1}{2}"}
            legacy["solution"] = "(1) m=\\frac{4}{5},\\tan\\alpha=\\frac{3}{4}"
            con.execute("UPDATE pending_questions SET doc_json = ? WHERE id = ?",
                        (json.dumps(legacy, ensure_ascii=False), pending_id))
            con.commit()
        finally:
            con.close()
        item = next(one for one in self.service.list_batch_questions(batch_id)["items"]
                    if one["id"] == pending_id)
        question = item["question"]
        self.assertEqual(question["answer"]["content"], "$\\frac{1}{2}$")
        self.assertEqual(question["solution"],
                         "(1) $m=\\frac{4}{5},\\tan\\alpha=\\frac{3}{4}$")
        # 读出来归一不等于写库：原始行仍旧是裸 LaTeX。
        self.assertEqual(self._stored(pending_id)["answer"]["content"],
                         "\\frac{1}{2}")

    def test_03_resplit_reidentify_back_collapses(self) -> None:
        """重切（重认）：recognize/reidentify.py 写回用的同一个 save_back。"""
        from app.core.ingest.recognize import shared, reidentify

        source = Path(reidentify.__file__).read_text(encoding="utf-8")
        self.assertIn('recognize_shared.save_back(item, document, batch_id, '
                      '"review.reidentify")', source,
                      "重切入口必须走同一个回填收口，不许另起一条写库路")
        batch_id = self._batch()
        item = self._place_broken_row(batch_id)
        document = dict(item.get("question") or {})
        document["stem"] = BROKEN_STEM + "\\paren"
        self.assertTrue(shared.save_back(item, document, batch_id, "review.reidentify"))
        self._settle_dedupe_threads()
        self._assert_collapsed(item["id"], "重切")


_EXAM_SOURCE_DRIVER = r"""
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const DIST = process.argv[2];
global.window = {};
vm.runInThisContext(fs.readFileSync(path.join(DIST, "core_exam_source.js"), "utf8"),
                    { filename: "core_exam_source.js" });
const src = window.JzoEditorExamSource.create({});
const stem = "若函数 $f(x) = x$ ，则 $f[f(-1)] = (\\quad)$";
const doc = { type: "single_choice", stem: stem,
  options: [{ key: "A", content: "1" }, { key: "B", content: "2" }],
  answer: { kind: "choice", choice_keys: ["A"], final: "A" },
  solution: "(1) m=\\frac{4}{5}" };
const parsed = src.parseExamSource(src.buildExamSource(doc));
const once = src.ensureChoiceBracket(stem, false);
const imgStem = "则 $m = (\\quad)$\n\n$![](/static/pending/a.jpg)$\\paren";
const imgOnce = src.ensureChoiceBracket(imgStem, false);
process.stdout.write("RESULT:" + JSON.stringify({
  hand: once,
  handIdem: src.ensureChoiceBracket(once, false) === once,
  doubled: src.ensureChoiceBracket(stem + "\\paren", false),
  qquad: src.ensureChoiceBracket("则 $m = (\\qquad)$", false),
  leftright: src.ensureChoiceBracket("则 $m = \\left(\\quad\\right)$", false),
  empty: src.ensureChoiceBracket("则 $m = ( )", false),
  img: imgOnce,
  imgIdem: src.ensureChoiceBracket(imgOnce, false) === imgOnce,
  display: src.displayStem(imgStem, "single_choice"),
  displayIdem: src.displayStem(imgOnce, "single_choice") === imgOnce,
  displayNonChoice: src.displayStem(imgStem, "solution"),
  source: src.buildExamSource(doc).split("\n").filter(function (line) {
    return line.indexOf("f[f(-1)]") >= 0;
  })[0] || "",
  analysis: parsed.analysis,
  analysisHasStem: parsed.analysis.indexOf("若函数") >= 0,
}));
"""


class ExamSourceNodeTest(unittest.TestCase):
    """真行为：Node 加载**真实**插件 JS，看 exam-zh 源码还补不补第二个作答位。"""

    def test_frontend_does_not_append_paren_after_hand_slot(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("没有 Node，跑不了真行为验证（绝不假绿）")
        with tempfile.TemporaryDirectory() as tmp:
            driver = Path(tmp) / "exam_source_driver.js"
            driver.write_text(_EXAM_SOURCE_DRIVER, encoding="utf-8")
            completed = subprocess.run([node, str(driver), str(EDITOR_DIST)],
                                       capture_output=True, text=True, timeout=120,
                                       encoding="utf-8", errors="replace")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        marker = completed.stdout.index("RESULT:")
        result = json.loads(completed.stdout[marker + len("RESULT:"):])
        self.assertEqual(result["hand"], "若函数 $f(x) = x$ ，则 $f[f(-1)] = (\\quad)$",
                         "末尾手绘空括号就是作答位，不许再补 \\paren")
        self.assertTrue(result["handIdem"], "同一个题干连跑两次必须不变")
        self.assertEqual(result["doubled"], "若函数 $f(x) = x$ ，则 $f[f(-1)] = (\\quad)$",
                         "手绘空括号 + \\paren 是同一个作答位，留手绘那个")
        self.assertEqual(result["qquad"], "则 $m = (\\qquad)$")
        self.assertEqual(result["leftright"], "则 $m = \\left(\\quad\\right)$")
        self.assertEqual(result["empty"], "则 $m = \\paren", "真正空的括号仍走老口径")
        self.assertEqual(result["img"], "则 $m = $\\paren\n\n![](/static/pending/a.jpg)",
                         "末尾图块：手绘空括号让位，只留一个 \\paren，图块独占一行")
        self.assertTrue(result["imgIdem"], "带图题干连跑两次必须不变")
        self.assertEqual(result["display"], result["img"],
                         "渲染栏显示口径必须与落库口径一致")
        self.assertTrue(result["displayIdem"], "渲染栏显示口径必须幂等")
        self.assertIn("(\\quad)", result["displayNonChoice"],
                      "非选择题显示时不许把作答位改掉")
        self.assertEqual(result["analysis"], "(1) m=\\frac{4}{5}",
                         "解析只装 solution，不许把题干再拼进来")
        self.assertFalse(result["analysisHasStem"],
                         "解析开头重复出现题干：" + result["analysis"][:60])
        self.assertIsNone(DOUBLED.search(result["source"]),
                          "建出的 exam-zh 源码里还留着重复作答位：" + result["source"][-40:])


if __name__ == "__main__":
    unittest.main()
