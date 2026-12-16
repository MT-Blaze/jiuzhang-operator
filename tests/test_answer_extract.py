# -*- coding: utf-8 -*-
"""解析里抽答案 + 保存闸门放开（2026-12-08 主公裁）。

三条口径按序生效，本模块逐条钉死：

1. **原文本有答案** —— 直接用，抽取一个字都不碰；
2. **只有解析** —— 选择题认「故选 / 应选 / 答案为」后面的字母、填空题认「故填 /
   答案为 / 所求为」后面的内容，抽出来的必须过校验，并挂
   `extensions["org.jiuzhang.editor"].answer_from = "solution"` 的来源标记；
3. **抽不出来 / 解答证明题** —— 答案留空。解析首行不是答案，长短不是判据。

外加保存闸门：答案与解析都允许为空（2026-12-16 起保存入库不再拦空答案），
只校验已填答案字母与选项一致；以及存量 `answer` 里 `【解析】` 类标记整体搬进
`solution` 开头（不丢字、标记前为空则清空答案）。

运行：`.venv/Scripts/python.exe -m unittest tests.test_answer_extract`
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import base64
import json
import os
import sqlite3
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
from app.core.ingest import answer_extract  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"
DIST = PLUGIN_SOURCE_DIR / "org.jiuzhang.editor" / "dist"


def _options(count: int = 4) -> list[dict]:
    return [{"key": chr(65 + index), "content": "$%d$" % index} for index in range(count)]


def _choice(solution: str, *, answer: dict | None = None,
            kind: str = "single_choice") -> dict:
    document = {
        "type": kind,
        "stem_key": "s_" + uuid.uuid4().hex,
        "prompt": "",
        "stem": "已知 $x^2-5x+6=0$，则 $x$ 的值是（　　）。",
        "difficulty": "L2",
        "options": _options(),
        "solution": solution,
    }
    if answer is not None:
        document["answer"] = answer
    return document


def _fill(solution: str, *, answer: dict | None = None) -> dict:
    document = {
        "type": "fill_blank",
        "stem_key": "s_" + uuid.uuid4().hex,
        "prompt": "",
        "stem": "已知直角三角形的两条直角边都是 $1$，则斜边长为 ______。",
        "difficulty": "L2",
        "solution": solution,
    }
    if answer is not None:
        document["answer"] = answer
    return document


def _proof(solution: str = "证明：由已知可得 $a^2+b^2=c^2$，故结论成立。") -> dict:
    return {
        "type": "proof",
        "stem_key": "s_" + uuid.uuid4().hex,
        "prompt": "",
        "stem": "证明：直角三角形的两条直角边的平方和等于斜边的平方。",
        "difficulty": "L3",
        "solution": solution,
    }


class ExtractFromSolutionTest(unittest.TestCase):
    """任务 B：只在 answer 空、solution 非空时抽，抽不出就空着。"""

    def test_01_choice_letters_after_selected(self) -> None:
        """选择题：解析写「故选 B」→ 抽出 B。"""
        document = _choice("由求根公式得 $x_1=2, x_2=3$，故选：B。")
        self.assertEqual(answer_extract.extract(document),
                         {"kind": "choice", "choice_keys": ["B"], "final": "B"})

    def test_02_fill_blank_formula_after_filled(self) -> None:
        """填空题：解析写「故填 $\\sqrt{2}$」→ 抽出公式本身。"""
        document = _fill("由勾股定理得 $c=\\sqrt{1^2+1^2}$，故填 $\\sqrt{2}$。")
        self.assertEqual(answer_extract.extract(document),
                         {"kind": "expression", "content": "$\\sqrt{2}$",
                          "final": "$\\sqrt{2}$"})

    def test_03_proof_is_never_extracted(self) -> None:
        """证明 / 解答题：答案就是解析本身，一条都不抽（解析里写满「故选」「故填」也不抽）。"""
        for qtype, document in (("proof", _proof()),
                                ("solution", dict(_proof(), type="solution"))):
            self.assertIsNone(answer_extract.extract(document), qtype + " 不许抽答案")
            self.assertIsNone(answer_extract.apply(document), qtype + " 不许改文档")
            self.assertNotIn("answer", document)

    def test_04_existing_answer_is_never_touched(self) -> None:
        """原文本有答案：解析里写什么都动不了它。"""
        document = _choice("解析里写「故选：D」也不作数。",
                           answer={"kind": "choice", "choice_keys": ["A"], "final": "A"})
        self.assertIsNone(answer_extract.apply(document))
        self.assertEqual(document["answer"]["choice_keys"], ["A"])
        self.assertNotIn("extensions", document)

    def test_04b_suspicious_solution_never_yields_an_answer(self) -> None:
        """解析本身有分数残片时，「故选：B」也不抽——解析不可信，抽出的答案同样不可信。"""
        document = _choice("由题设得 x =\n2\n1\n故选：B。")
        self.assertIsNone(answer_extract.apply(document))
        self.assertNotIn("answer", document)

    def test_05_letter_absent_from_options_is_rejected(self) -> None:
        """抽到的字母必须在选项里：只有 A/B 两个选项时「故选 D」不认。"""
        document = _choice("故选：D。")
        document["options"] = _options(2)
        self.assertIsNone(answer_extract.extract(document))

    def test_06_conflicting_letters_stay_empty(self) -> None:
        """同一份解析里冒出两套标号 → 抽谁都是猜，留空。"""
        document = _choice("第一问故选 A；第二问故选 D。")
        self.assertIsNone(answer_extract.extract(document))

    def test_07_no_marker_means_empty(self) -> None:
        """抽不出就留空：绝不拿解析首行凑答案。"""
        for document in (_fill("先算一下，$1+1=2$，然后代进去。"),
                         _choice("这根与那根相等，所以两个根一样。"),
                         _fill("答案是显然的。")):
            self.assertIsNone(answer_extract.extract(document), document["solution"])

    def test_08_marker_is_visible_and_answer_text_stays_clean(self) -> None:
        """抽出来要能看出是抽的：来源标记落 extensions，答案正文不掺标记文字。"""
        document = _choice("由题意得 $x=2$，故选：B。")
        note = answer_extract.apply(document)
        self.assertEqual(note["answer_from"], "solution")
        self.assertEqual(document["extensions"]["org.jiuzhang.editor"]["answer_from"],
                         "solution")
        self.assertEqual(document["answer"]["final"], "B")
        self.assertNotIn("solution", json.dumps(document["answer"], ensure_ascii=False))

    def test_09_overlong_fill_candidate_is_rejected(self) -> None:
        """填空题候选值超长（整段解析）一律不认，不当答案。"""
        long_text = "故填 " + "$x$" * 150
        self.assertIsNone(answer_extract.extract(_fill(long_text)))

    def test_10_multiple_choice_needs_two_letters(self) -> None:
        """多选题只认 2–8 个字母；单选多字母同样不认。"""
        both = _choice("故选：BD。", kind="multiple_choice")
        self.assertEqual(answer_extract.extract(both)["choice_keys"], ["B", "D"])
        single = _choice("故选：BD。", kind="single_choice")
        self.assertIsNone(answer_extract.extract(single))

    def test_11_dollar_wrapped_answer_is_extracted(self) -> None:
        """math_wrap 把「故选：B」包成「故选：$B$」，匹配前只对副本去 $。"""
        single = _choice("所以目标式最小值为 $\\dfrac{1}{4}$。故选：$B$")
        self.assertEqual(answer_extract.extract(single)["choice_keys"], ["B"])
        multi = _choice("综上，故选：$BC$。", kind="multiple_choice")
        self.assertEqual(answer_extract.extract(multi)["choice_keys"], ["B", "C"])

    def test_12_mathrm_and_text_wrapped_answer_is_extracted(self) -> None:
        for solution in ("故选：$\\mathrm{B}$。", "故选：$\\text{BC}$。"):
            with self.subTest(solution=solution):
                kind = "multiple_choice" if "BC" in solution else "single_choice"
                document = _choice(solution, kind=kind)
                self.assertTrue(answer_extract.extract(document))


class ChoiceAnswerGuardTest(unittest.TestCase):
    """落库前硬校验：单选 1 个、多选 2–8 个、字母必须在选项里。"""

    def _document(self, kind: str, keys: list[str]) -> dict:
        return {"type": kind, "options": _options(),
                "answer": {"kind": "choice", "choice_keys": keys,
                           "final": "".join(keys)}}

    def test_single_with_two_letters_is_rejected_with_warning(self) -> None:
        document = self._document("single_choice", ["A", "B"])
        problems = answer_extract.enforce_choice_answer(document)
        self.assertNotIn("answer", document)
        self.assertTrue(any("单选题答案必须恰好 1 个" in item for item in problems))
        self.assertEqual(document["extensions"]["org.jiuzhang.editor"]["answer_guard"],
                         problems)

    def test_multiple_with_one_letter_is_rejected_with_warning(self) -> None:
        document = self._document("multiple_choice", ["B"])
        problems = answer_extract.enforce_choice_answer(document)
        self.assertNotIn("answer", document)
        self.assertTrue(any("2–8 个" in item for item in problems))

    def test_multiple_with_two_to_eight_letters_passes(self) -> None:
        for keys in (["B", "C"], ["A", "B", "C", "D"]):
            with self.subTest(keys=keys):
                document = self._document("multiple_choice", keys)
                self.assertEqual(answer_extract.enforce_choice_answer(document), [])
                self.assertEqual(document["answer"]["choice_keys"], keys)

    def test_single_with_one_letter_passes(self) -> None:
        document = self._document("single_choice", ["C"])
        self.assertEqual(answer_extract.enforce_choice_answer(document), [])
        self.assertEqual(document["answer"]["final"], "C")

    def test_letter_outside_options_is_rejected(self) -> None:
        document = self._document("multiple_choice", ["B", "C"])
        document["options"] = _options(2)
        problems = answer_extract.enforce_choice_answer(document)
        self.assertNotIn("answer", document)
        self.assertTrue(any("C 不在选项里" in item for item in problems))

    def test_solution_candidate_with_invalid_count_warns_instead_of_silence(self) -> None:
        """故选兜底：解析写着 BD 但题型是单选 → 不写答案，挂 warning 留待审。"""
        document = _choice("综上，故选：BD。", kind="single_choice")
        self.assertIsNone(answer_extract.apply(document))
        self.assertNotIn("answer", document)
        guard = document["extensions"]["org.jiuzhang.editor"]["answer_guard"]
        self.assertTrue(any("单选题答案必须恰好 1 个" in item for item in guard), guard)

    def test_solution_candidate_with_missing_option_still_warns(self) -> None:
        """第 11 题场景：选项只拆出 A/B，解析答案 BC → 拒绝写入并留 warning。"""
        document = _choice("综上，故选：BC。", kind="multiple_choice")
        document["options"] = document["options"][:2]
        self.assertIsNone(answer_extract.apply(document))
        self.assertNotIn("answer", document)
        guard = document["extensions"]["org.jiuzhang.editor"]["answer_guard"]
        self.assertTrue(any("C 不在选项里" in item for item in guard), guard)


class SaveGateTest(unittest.TestCase):
    """2026-12-16 口径：答案与解析都允许为空，保存入库不拦；只校验已填答案字母与选项一致。"""

    def test_01_answer_only_passes(self) -> None:
        self.assertEqual(answer_extract.save_gate_problems(
            _fill("", answer={"kind": "text", "content": "2", "final": "2"})), [])

    def test_02_solution_only_passes(self) -> None:
        self.assertEqual(answer_extract.save_gate_problems(_proof()), [])
        self.assertEqual(answer_extract.save_gate_problems(_fill("故填 $2$。")), [])

    def test_03_both_empty_is_allowed(self) -> None:
        self.assertEqual(answer_extract.save_gate_problems(_fill("")), [])
        self.assertEqual(answer_extract.save_gate_problems(_choice("")), [])

    def test_04_choice_letters_must_match_options(self) -> None:
        document = _choice("", answer={"kind": "choice", "choice_keys": ["E"], "final": "E"})
        self.assertIn("答案 E 没有对应选项", answer_extract.save_gate_problems(document))


class AnswerMarkerSplitTest(unittest.TestCase):
    """任务 C：answer 里的分节标记整体搬进 solution 开头，不丢字。"""

    def test_01_marker_moves_to_solution_head(self) -> None:
        document = _fill("", answer={"kind": "text", "content": "7 【解析】",
                                     "final": "7 【解析】"})
        document["solution"] = "因为 $A$ 有 3 个元素，非空子集有 $2^3-1=7$ 个。"
        moved = answer_extract.split_answer_markers(document)
        self.assertEqual(document["answer"]["content"], "7")
        self.assertTrue(document["solution"].startswith("【解析】"))
        self.assertTrue(document["solution"].endswith("7$ 个。"))
        self.assertEqual(moved["moved_chars"], len("【解析】"))

    def test_02_empty_head_drops_the_answer(self) -> None:
        document = _fill("", answer={"kind": "text", "content": "【解析】全靠解析"})
        answer_extract.split_answer_markers(document)
        self.assertNotIn("answer", document)
        self.assertEqual(document["solution"], "【解析】全靠解析")

    def test_03_no_duplicate_when_solution_already_has_it(self) -> None:
        document = _fill("", answer={"kind": "text", "content": "3 【解析】"})
        document["solution"] = "前面的话。【解析】"
        answer_extract.split_answer_markers(document)
        self.assertEqual(document["solution"], "前面的话。【解析】")

    def test_04_clean_answer_is_left_alone(self) -> None:
        document = _fill("", answer={"kind": "text", "content": "3"})
        self.assertIsNone(answer_extract.split_answer_markers(document))
        self.assertEqual(document["answer"]["content"], "3")

    def test_05_every_marker_kind_is_cut(self) -> None:
        for marker in answer_extract.ANSWER_MARKERS:
            document = _fill("", answer={"kind": "text", "content": "9 " + marker + "正文"})
            self.assertIsNotNone(answer_extract.split_answer_markers(document), marker)
            self.assertEqual(document["answer"]["content"], "9", marker)


class SaveGateFrontendTest(unittest.TestCase):
    """前端那道闸门（core_save.js）必须与 Python 侧同一口径。"""

    def _js(self) -> str:
        return (DIST / "core_save.js").read_text(encoding="utf-8")

    def test_01_gate_allows_empty_answer_and_solution(self) -> None:
        js = self._js()
        check = js[js.index("function validateForSave("):js.index("function saveItem(")]
        self.assertNotIn("请填写答案", check, "答案与解析允许为空，保存入库不再拦")
        self.assertIn('答案 " + letter + " 没有对应选项', check)
        self.assertIn("单选题答案只能有一个字母", check)
        self.assertIn("多选题答案至少两个字母", check)
        self.assertIn("return problems", check)

    def test_02_note_wording_is_the_agreed_one(self) -> None:
        js = self._js()
        self.assertIn('var ANSWER_FROM_SOLUTION_NOTE = "答案为空，已用解析替代";', js)
        self.assertIn("function saveNotes(doc)", js)
        self.assertIn("saveNotes: saveNotes,", js, "注释面要导出，探针才发现得了")

_GATE_DRIVER = r"""
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const DIST = process.argv[2];
global.window = {
  setTimeout: function () { return 0; },
  clearTimeout: function () {},
  setInterval: function () { return 0; },
  clearInterval: function () {},
};
function load(name) {
  vm.runInThisContext(fs.readFileSync(path.join(DIST, name), "utf8"), { filename: name });
}
load("core_save.js");

const coreState = {
  DIFFICULTY_VALUES: ["L1", "L2", "L3", "L4", "L5"],
  DRAFT_META_KEY: "editor:v2:meta",
  OPTION_KEYS: ["A", "B", "C", "D"],
  STEM_MAX: 50000,
  POINT_LIMIT: 20,
  TYPE_VALUES: ["single_choice", "multiple_choice", "fill_blank", "solution", "proof"],
  panel: { meta: {}, batchMeta: {} },
  state: { items: [], active: 0, slot: "stage.center", dirty: false },
};

const coreSave = window.JzoEditorSave.create({
  coreState: coreState,
  defaultEntry: function () { return {}; },
  defaultsOf: function () { return {}; },
  dock: function () {},
  hostCall: function () { return Promise.resolve({}); },
  keepExtensions: function (raw) { return Object.assign({}, raw || {}); },
  markDirty: function () {},
  panelSay: function () {},
  parseExamSource: function () { return { errors: [] }; },
  pushReceipt: function () {},
  queueWorklistSave: function () {},
  dom: {},
});

const parsed = { errors: [] };

function gate(doc) {
  return coreSave.validateForSave(doc, parsed, {}, { creating: false });
}

function options() {
  return [
    { key: "A", content: "1" }, { key: "B", content: "2" },
    { key: "C", content: "3" }, { key: "D", content: "4" },
  ];
}

const choiceOnly = {
  type: "single_choice", stem: "已知 $x^2-5x+6=0$，则 $x$ 的值是（　　）。",
  options: options(), solution: "两根为 2 与 3，故选：B。",
};
const fillOnly = {
  type: "fill_blank", stem: "斜边长 ______。",
  solution: "由勾股定理得 $c=\\sqrt{2}$，故填 $\\sqrt{2}$。",
};
const proofOnly = {
  type: "proof", stem: "证明勾股定理。",
  solution: "设两直角边为 $a,b$，斜边为 $c$，由面积法可得 $a^2+b^2=c^2$。",
};
const bothEmpty = {
  type: "fill_blank", stem: "斜边长 ______。", solution: "",
};
const withAnswer = {
  type: "single_choice", stem: "题干", options: options(),
  answer: { kind: "choice", choice_keys: ["A"], final: "A" }, solution: "",
};

process.stdout.write("RESULT:" + JSON.stringify({
  choiceOnly: gate(choiceOnly),
  fillOnly: gate(fillOnly),
  proofOnly: gate(proofOnly),
  bothEmpty: gate(bothEmpty),
  withAnswer: gate(withAnswer),
  notesChoiceOnly: coreSave.saveNotes(choiceOnly),
  notesWithAnswer: coreSave.saveNotes(withAnswer),
}));
"""


class SaveGateNodeTest(unittest.TestCase):
    """真行为：在 Node 里加载**真实的** core_save.js，跑三道题过闸门。"""

    def test_gate_and_notes_on_real_plugin_js(self) -> None:
        import shutil
        import subprocess

        node = shutil.which("node")
        if not node:
            self.skipTest("没有 Node，跑不了真行为验证（绝不假绿）")
        with tempfile.TemporaryDirectory() as tmp:
            driver = Path(tmp) / "gate_driver.js"
            driver.write_text(_GATE_DRIVER, encoding="utf-8")
            completed = subprocess.run([node, str(driver), str(DIST)],
                                       capture_output=True, text=True, timeout=120,
                                       encoding="utf-8", errors="replace")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        marker = completed.stdout.index("RESULT:")
        result = json.loads(completed.stdout[marker + len("RESULT:"):])
        self.assertEqual(result["choiceOnly"], [], "只有解析的选择题要能存")
        self.assertEqual(result["fillOnly"], [], "只有解析的填空题要能存")
        self.assertEqual(result["proofOnly"], [], "证明题只要解析就能存")
        self.assertEqual(result["withAnswer"], [], "有答案本来就该过")
        self.assertEqual(result["bothEmpty"], [], "答案与解析都空也允许保存入库")
        self.assertEqual(result["notesChoiceOnly"], ["答案为空，已用解析替代"])
        self.assertEqual(result["notesWithAnswer"], [])


class PendingSaveIntegrationTest(unittest.TestCase):
    """真保存：`pending.save_draft` 落池子，回读 doc_json 看落库结果。"""

    def setUp(self) -> None:
        from app.core.config import settings
        from app.core.pending import service
        from app.core.pending import db
        from app.core.pending.dedupe import engine as dedupe
        from tests import bank_v2_support as bank

        self.settings = settings
        self.service = service
        self.db = db
        self.bank = bank
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._saved = (os.environ.get("JZO_DATA_DIR"), os.environ.get("JZO_PLUGINS_DIR"),
                       settings.workspace_id)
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

    def _save(self, *documents: dict) -> dict:
        payload = [{"question": document, "assets": []} for document in documents]
        saved = self.service.save_draft(payload, source_name="解析抽答案用例.docx")
        self._settle_dedupe_threads()
        return saved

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

    def test_01_solution_only_choice_gets_its_answer_back(self) -> None:
        document = _choice("由 $x^2-5x+6=0$ 得 $x=2$ 或 $x=3$，故选：B。")
        saved = self._save(document)
        stored = self._stored(saved["saved_ids"][0])
        self.assertEqual(stored["answer"]["choice_keys"], ["B"])
        self.assertEqual(stored["answer"]["final"], "B")
        self.assertEqual(stored["extensions"]["org.jiuzhang.editor"]["answer_from"],
                         "solution")

    def test_02_solution_only_fill_blank_gets_its_answer_back(self) -> None:
        document = _fill("由勾股定理得 $c=\\sqrt{2}$，故填 $\\sqrt{2}$。")
        saved = self._save(document)
        stored = self._stored(saved["saved_ids"][0])
        self.assertEqual(stored["answer"]["content"], "$\\sqrt{2}$")
        self.assertEqual(stored["extensions"]["org.jiuzhang.editor"]["answer_from"],
                         "solution")

    def test_03_proof_is_saved_without_an_answer(self) -> None:
        saved = self._save(_proof())
        stored = self._stored(saved["saved_ids"][0])
        self.assertNotIn("answer", stored, "证明题不许被抽出答案")
        self.assertTrue(stored["solution"])

    def test_04_solution_asset_placeholder_gets_a_real_uri(self) -> None:
        """解析里的 ``asset://<id>`` 落盘后必须换成 /static/pending/，且文件真在。"""
        raw = b"\x89PNG\r\n\x1a\n" + b"solution-image"
        document = _proof("![](asset://img_sol_4_0)由已知可得。")
        document["images"] = [{"id": "img_sol_4_0", "role": "solution", "uri": ""}]
        payload = [{
            "question": document,
            "assets": [{"id": "img_sol_4_0",
                        "data_url": "data:image/png;base64,"
                                    + base64.b64encode(raw).decode("ascii")}],
        }]
        saved = self.service.save_draft(payload, source_name="解析配图用例.docx")
        self._settle_dedupe_threads()
        stored = self._stored(saved["saved_ids"][0])
        uri = stored["images"][0]["uri"]
        self.assertTrue(uri.startswith("/static/pending/pimg_"), uri)
        self.assertEqual(stored["solution"], "![](%s)由已知可得。" % uri)
        name = uri[len("/static/pending/"):]
        path = Path(self.tmp.name) / "pending_assets" / name
        self.assertTrue(path.is_file(), "配图没有真正落盘：" + str(path))
        self.assertEqual(path.read_bytes(), raw)

    def test_05_invalid_choice_answer_is_removed_before_pooling(self) -> None:
        """落库前收口：单选带两个字母的答案不写池子，只留 answer_guard 警告。"""
        document = _choice("解析略。", answer={
            "kind": "choice", "choice_keys": ["A", "B"], "final": "AB"})
        saved = self._save(document)
        stored = self._stored(saved["saved_ids"][0])
        self.assertNotIn("answer", stored)
        guard = stored["extensions"]["org.jiuzhang.editor"]["answer_guard"]
        self.assertTrue(any("单选题答案必须恰好 1 个" in item for item in guard), guard)


if __name__ == "__main__":
    unittest.main()
