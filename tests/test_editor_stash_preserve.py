"""自动暂存必须保留既有文档的字段，不许用元数据白名单重建（Bug 1 回归）。

根因：``stashOne`` 原先把 ``questionFromParsed()`` 的返回值直接当整份文档发给
``pending.save_draft``；那个函数只写它认识的字段（题型/题干/选项/答案/解析/
难度/年级/taxonomy/source/images/extensions），``tags``、``quality``、``level``、
``status``、``revision``、``author`` 以及 ``taxonomy.knowledge_names``、
``source.school_id`` 等都被静默抹掉。

修复口径：先以池子里的旧文档为底，再让元数据/题面覆盖；不归元数据管的字段逐字保留。
本模块用真实插件 JS（Node 里跑 ui_batches.js 的 stashOne / stashOnUnload）断言这一条，
不是只读源码字符串。没有 Node 时跳过并显式说明，绝不假绿。

运行：``.venv/Scripts/python.exe -m unittest tests.test_editor_stash_preserve``
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_DIR = (plugin_source_root() or (ROOT / "plugins")) / "org.jiuzhang.editor"
DIST = PLUGIN_DIR / "dist"
NODE = shutil.which("node")

# 真实插件 JS 的驱动器：注入最小依赖，跑 stashOne / stashOnUnload，把发出去的
# save_draft 载荷原样打回 Python 断言。
_DRIVER = r"""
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
// 视图里的内联 SVG 图标走 document.createElementNS，批次列表也认 document：
// 真页面上有 document，这里给最小替身，让「加载即执行」的那几行照原样走。
global.document = {
  getElementById: function () { return null; },
  createElementNS: function () {
    return { setAttribute: function () {}, appendChild: function () {} };
  },
};

function load(name) {
  vm.runInThisContext(
    fs.readFileSync(path.join(DIST, name), "utf8"), { filename: name });
}

load("core_doc_merge.js");
load("core_save.js");
// 首屏批次列表的画是兄弟模块，ui_batches.js 加载时就要取它（先定义后使用）。
load("ui_batch_view.js");
load("ui_batches.js");

const parsed = {
  type: "single_choice",
  stem: "已知一次函数 $y=2x+1$，求 $x=1$ 时的函数值。",
  choices: ["3", "2", "1", "0"],
  answer: "A",
  analysis: "代入得 $y=3$。",
};
const before = {
  id: "p_tag_probe",
  schema_version: "2.1",
  type: "single_choice",
  stem: "旧题干",
  tags: ["一次函数"],
  quality: "NORMAL",
  level: "L2",
  status: "draft",
  revision: 7,
  author: "teacher",
  custom_flag: "keep-me",
  taxonomy: {
    knowledge_point_ids: ["kp_1"],
    knowledge_names: { kp_1: "一次函数" },
    textbook: "人教A版",
    chapter: "第三章",
  },
  source: {
    paper_title: "旧卷名",
    question_no: "3",
    school_id: "sch_001",
    school_ids: ["sch_001"],
    exam_level: "校级联考",
    month: 11,
  },
  images: [],
  extensions: { "org.example.handwriting": { strokes: 3 } },
};
const meta = {
  type: "single_choice",
  difficulty: "L3",
  grade: "高二",
  prompt: "",
  ordinal: 1,
  stem_key: "s_tagprobe0001",
  paper_title: "新卷名",
  question_no: "9",
  exam_type: "月考",
  year: 2026,
  knowledge_point_ids: ["kp_1"],
  knowledge_names: { kp_1: "一次函数" },
  textbook: "人教A版",
  chapter: "第三章",
  module_code: "",
};
const clearMeta = {
  type: "single_choice",
  difficulty: "L2",
  grade: "高二",
  prompt: "",
  ordinal: 1,
  stem_key: "s_tagprobe0001",
  knowledge_point_ids: ["kp_1"],
  knowledge_names: { kp_1: "一次函数" },
  textbook: "人教A版",
  chapter: "第三章",
};

const coreState = {
  COMMAND_QUESTION_ID_RE: /^q_[A-Za-z0-9_-]{8,64}$/,
  PLUGIN_ID: "org.jiuzhang.editor",
  DIFFICULTY_VALUES: ["L1", "L2", "L3", "L4", "L5"],
  DRAFT_META_KEY: "editor:v2:meta",
  OPTION_KEYS: ["A", "B", "C", "D"],
  STEM_MAX: 50000,
  POINT_LIMIT: 20,
  TYPE_VALUES: ["single_choice", "multiple_choice", "fill_blank", "solution", "proof"],
  panel: { meta: {}, batchMeta: {} },
  pending: {},
  state: { items: [], active: 0, dirty: false, batchId: "", mode: "review", slot: "stage.center" },
  IDLE_MS: 180000,
  IDLE_TICK_MS: 5000,
};
const dom = {};
[
  "batchListEl", "batchNoEl", "batchPurgeCancelEl", "batchPurgeEmptyEl",
  "batchPurgeGroupsEl", "batchPurgeModalEl", "batchPurgeOkEl", "batchPurgeSummaryEl",
  "batchStatEl", "batchesEl", "batchesEmptyEl", "poolCanvasEl", "colsEl", "root",
  "metricsEl", "panelMetricsEl", "panelStatusEl", "panelMetaGradeEl",
  "panelMetaSubjectEl", "panelMetaExamTypeEl", "panelMetaExamLevelEl",
  "panelMetaMonthEl", "panelMetaMockRoundEl", "panelMetaSemesterEl", "savedEl",
].forEach(function (key) {
  dom[key] = {
    value: "", textContent: "",
    setAttribute: function () {}, addEventListener: function () {},
    querySelector: function () { return null; },
    classList: { add: function () {}, remove: function () {}, toggle: function () {} },
    style: {},
  };
});

const coreSave = window.JzoEditorSave.create({
  coreState: coreState,
  defaultEntry: function () { return { difficulty: "L1", type: "single_choice" }; },
  defaultsOf: function () { return {}; },
  dock: function () {},
  hostCall: function () { return Promise.resolve({}); },
  keepExtensions: function (raw) { return Object.assign({}, raw || {}); },
  markDirty: function () {},
  panelSay: function () {},
  parseExamSource: function () { return {}; },
  pushReceipt: function () {},
  queueWorklistSave: function () {},
  dom: dom,
});

function itemOf(document) {
  return {
    key: "p_tag_probe",
    pendingId: "p_tag_probe",
    batchId: "B-001",
    savedId: "",
    source: "\\begin{question}...",
    cropAsset: null,
    dirty: true,
    question: document,
  };
}
const item = itemOf(JSON.parse(JSON.stringify(before)));
coreState.state.items = [item];
coreState.state.active = 0;

let captured = null;
const batches = window.JzoEditorBatches.create({
  coreState: coreState,
  dom: dom,
  buildExamSource: function () { return ""; },
  closeModal: function () {},
  dock: function () {},
  dockWarn: function () {},
  el: function () {
    return {
      appendChild: function () {}, addEventListener: function () {},
      classList: { add: function () {}, remove: function () {} },
      setAttribute: function () {}, style: {},
    };
  },
  errorDetail: function () { return ""; },
  hostCall: function (method, payload) {
    captured = { method: method, payload: payload };
    return Promise.resolve({ saved_ids: ["p_tag_probe"], batch_id: "B-001" });
  },
  loadMetaDraft: function () { return Promise.resolve({}); },
  makeItem: function (question) { return { question: question }; },
  metaFor: function () { return JSON.parse(JSON.stringify(meta)); },
  openModal: function () {},
  panelSay: function () {},
  parseExamSource: function () { return parsed; },
  parsedOf: function () { return parsed; },
  publishSelection: function () {},
  publishSelectionSoon: function () {},
  questionFromParsed: coreSave.questionFromParsed,
  renderAll: function () {},
  settings: { autosaveOn: function () { return true; } },
  toast: function () {},
  validateForSave: function () { return []; },
});

function docOfCapture() {
  return captured && captured.payload && captured.payload.questions[0].question;
}

const rebuilt = coreSave.questionFromParsed(item, parsed, meta);
const result = { before: before, rebuilt: rebuilt, stash: null, unload: null, clear: null };

batches.stashOne(item, meta, true).then(function () {
  result.stash = { method: captured.method, doc: docOfCapture() };
  // 关闭/刷新页面的兜底通道走的是另一处 questionFromParsed 调用点，也要验。
  batches.stashOnUnload();
  result.unload = { method: captured.method, doc: docOfCapture() };
  // 元数据主动清空：受管的 source 键必须真被删掉，非受管键（school_id 等）仍留着。
  item.key = "p_tag_probe_clear";
  batches.stashOne(item, clearMeta, true).then(function () {
    result.clear = { method: captured.method, doc: docOfCapture() };
    process.stdout.write("RESULT:" + JSON.stringify(result));
  });
});
"""

class StashMergeContractTest(unittest.TestCase):
    """不依赖 Node 的源码口径：两处自动暂存都必须走 mergeStashDoc，而不是裸重建。"""

    def test_01_both_stash_paths_merge_over_the_existing_document(self) -> None:
        js = (DIST / "ui_batches.js").read_text(encoding="utf-8")
        self.assertEqual(
            js.count("mergeStashDoc(item.question, questionFromParsed("), 2,
            "stashOne 与 stashOnUnload 两处都必须并入旧文档")
        start = js.index("function mergeStashDoc(")
        end = js.index("function stashOne(", start)
        body = js[start:end]
        # 2026-12-06：合并口径抽进 core_doc_merge.js 供三条保存路共用，
        # 本文件只留一层转交，绝不许再写第二份实现。
        self.assertIn("JzoEditorDocMerge.mergeDoc(base, rebuilt)", body,
                      "合并必须交给共用模块，不许在本文件里再写一份")
        self.assertNotIn("cloneDoc(base)", body, "本文件不许再持有合并实现")
        shared = (DIST / "core_doc_merge.js").read_text(encoding="utf-8")
        merge = shared[shared.index("function mergeDoc("):shared.index("function alignLevelAlias(")]
        self.assertIn("cloneDoc(base)", merge, "必须以旧文档为底，不是从空对象开始")
        self.assertIn("OWNED_KEYS.forEach", merge)
        self.assertIn("Object.keys(rebuilt).forEach", merge,
                      "重建函数将来多出的顶层键也要覆盖，不能因白名单没列而丢")
        self.assertIn("overlayDocPart(base && base.taxonomy", merge,
                      "taxonomy 只覆盖受管子键")
        self.assertIn("overlayDocPart(base && base.source", merge,
                      "source 只覆盖受管子键")
        html = (DIST / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script src="core_doc_merge.js"></script>', html,
                      "共用合并模块必须真的被页面加载")
        self.assertLess(html.index("core_doc_merge.js"), html.index("ui_batches.js"),
                        "先定义后使用：合并模块要排在使用它的脚本之前")


class StashPreserveTest(unittest.TestCase):
    """用真实插件 JS 跑自动暂存，断言非元数据字段逐字保留。"""

    @classmethod
    def setUpClass(cls) -> None:
        if not NODE:
            raise unittest.SkipTest("未找到 node，无法执行插件 JS；本模块跳过而不是假绿")
        if not (DIST / "ui_batches.js").is_file():
            raise unittest.SkipTest("找不到插件 dist/ui_batches.js")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        driver = Path(cls.tmp.name) / "stash_driver.js"
        driver.write_text(_DRIVER, encoding="utf-8")
        completed = subprocess.run(
            [NODE, str(driver), str(DIST)],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        if completed.returncode != 0:
            raise AssertionError(
                "插件 JS 执行失败：\n" + (completed.stderr or completed.stdout)[:4000])
        marker = completed.stdout.find("RESULT:")
        if marker < 0:
            raise AssertionError("驱动器没有回 RESULT：" + completed.stdout[:2000])
        cls.result = json.loads(completed.stdout[marker + len("RESULT:"):])

    @staticmethod
    def _same(left, right) -> None:
        """按 JSON 逐字比较：键序不参与，值与嵌套结构必须完全一致。"""
        if json.dumps(left, ensure_ascii=False, sort_keys=True) != json.dumps(
                right, ensure_ascii=False, sort_keys=True):
            raise AssertionError("字段被改动：%r != %r" % (left, right))

    def test_01_the_old_rebuild_alone_drops_unknown_fields(self) -> None:
        """复现根因：questionFromParsed 是白名单重建，tags 等字段本来就不在里面。"""
        rebuilt = self.result["rebuilt"]
        for lost in ("tags", "quality", "level", "status", "revision", "author",
                     "custom_flag"):
            self.assertNotIn(lost, rebuilt, "白名单重建不该认识 " + lost)
        self.assertNotIn("knowledge_names", rebuilt.get("taxonomy") or {})
        self.assertNotIn("school_id", rebuilt.get("source") or {})

    def test_02_auto_stash_keeps_every_non_metadata_field(self) -> None:
        """自动暂存（stashOne）前后，非元数据字段逐字不变，元数据按新值覆盖。"""
        before = self.result["before"]
        captured = self.result["stash"]
        self.assertEqual(captured["method"], "pending.save_draft")
        doc = captured["doc"]

        # 非元数据字段：原样保留（含 tags 与别的顶层 / 嵌套字段）。
        self._same(doc.get("tags"), before["tags"])
        for key in ("quality", "level", "status", "revision", "author", "custom_flag"):
            self._same(doc.get(key), before[key])
        self._same((doc.get("taxonomy") or {}).get("knowledge_names"),
                   before["taxonomy"]["knowledge_names"])
        for key in ("school_id", "school_ids", "exam_level", "month"):
            self._same((doc.get("source") or {}).get(key), before["source"][key])
        self._same((doc.get("extensions") or {}).get("org.example.handwriting"),
                   before["extensions"]["org.example.handwriting"])
        self._same(doc.get("id"), before["id"],)

        # 元数据 / 题面仍按本次输入覆盖，不能被「保留旧文档」挡住。
        self.assertEqual(doc["difficulty"], "L3")
        self.assertEqual(doc["grade"], "高二")
        self.assertEqual(doc["stem"], "已知一次函数 $y=2x+1$，求 $x=1$ 时的函数值。")
        self._same(doc["options"], [
            {"key": "A", "content": "3"}, {"key": "B", "content": "2"},
            {"key": "C", "content": "1"}, {"key": "D", "content": "0"},
        ])
        self._same(doc["answer"], {"kind": "choice", "choice_keys": ["A"], "final": "A"})
        self.assertEqual(doc["source"]["paper_title"], "新卷名")
        self.assertEqual(doc["source"]["question_no"], "9")
        self.assertEqual(doc["source"]["exam_type"], "月考")
        self.assertEqual(doc["source"]["year"], 2026)
        self.assertEqual(doc["taxonomy"]["textbook"], "人教A版")
        self.assertEqual(doc["taxonomy"]["chapter"], "第三章")
        self._same(doc["taxonomy"]["knowledge_point_ids"], ["kp_1"])

    def test_03_unload_stash_keeps_tags_too(self) -> None:
        """关闭 / 刷新页面的另一处 questionFromParsed 调用点同样不许丢字段。"""
        captured = self.result["unload"]
        self.assertEqual(captured["method"], "pending.save_draft")
        self._same(captured["doc"].get("tags"), ["一次函数"])
        self.assertEqual(captured["doc"].get("quality"), "NORMAL")

    def test_04_cleared_metadata_is_removed_but_unmanaged_keys_survive(self) -> None:
        """元数据主动清空时，受管键要真删；school_id 这种非受管键仍逐字保留。"""
        doc = self.result["clear"]["doc"]
        source = doc.get("source") or {}
        for cleared in ("paper_title", "question_no", "exam_type", "year"):
            self.assertNotIn(cleared, source, cleared + " 已清空，不许留旧值")
        self.assertEqual(source.get("school_id"), "sch_001")
        self._same(source.get("school_ids"), ["sch_001"])
        self.assertEqual(source.get("exam_level"), "校级联考")
        self.assertEqual(source.get("month"), 11)
        self._same(doc.get("tags"), ["一次函数"])
        self.assertEqual(doc["difficulty"], "L2")


if __name__ == "__main__":
    unittest.main()
