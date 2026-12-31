"""主保存链必须「以现有文档为底合并」，不许用元数据白名单重建（Bug 1 续）。

根因：``core_save.saveItem`` 与 ``ui_approve`` 的入库路径把 ``questionFromParsed()``
的返回值当整份文档。那个函数只写它认识的字段（题型/题干/选项/答案/解析/难度/
年级/taxonomy/source/images/extensions），``tags``、``meta.author``、``level``、
``custom_flag`` 以及 ``taxonomy.knowledge_names``、``source.school_id`` 等非受管
字段一律静默消失。

修复口径：三条保存路（主保存 / 单题入库 / 自动暂存）共用 ``core_doc_merge.js``
的 ``mergeDoc``：以旧文档为底，只覆盖受管字段；``taxonomy`` / ``source`` 做子键级
覆盖。新建题目（没有底）行为不变。

本模块用**真实插件 JS** 在 Node 里跑 ``saveItem`` 与 ``ui_approve.onApprove``，
断言发给宿主的载荷逐字保留这些字段；不是只读源码字符串。没有 Node 时跳过并
显式说明，绝不假绿。

运行：``.venv/Scripts/python.exe -m unittest tests.test_editor_save_merge``
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.core.config import plugin_source_root  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR = (plugin_source_root() or (ROOT / "plugins")) / "org.jiuzhang.editor"
DIST = PLUGIN_DIR / "dist"
NODE = shutil.which("node")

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

function load(name) {
  vm.runInThisContext(fs.readFileSync(path.join(DIST, name), "utf8"), { filename: name });
}

load("core_doc_merge.js");
load("core_save.js");
load("ui_approve.js");

const TYPE_VALUES = ["single_choice", "multiple_choice", "fill_blank", "solution", "proof"];
const coreState = {
  COMMAND_QUESTION_ID_RE: /^q_[A-Za-z0-9_-]{8,64}$/,
  PLUGIN_ID: "org.jiuzhang.editor",
  DIFFICULTY_VALUES: ["L1", "L2", "L3", "L4", "L5"],
  DRAFT_META_KEY: "editor:v2:meta",
  OPTION_KEYS: ["A", "B", "C", "D"],
  STEM_MAX: 50000,
  POINT_LIMIT: 20,
  TYPE_VALUES: TYPE_VALUES,
  panel: { meta: {}, batchMeta: {}, currentEntry: {}, saving: false, selection: null },
  pending: {},
  state: { items: [], active: 0, dirty: false, batchId: "", mode: "review", slot: "stage.center" },
  IDLE_MS: 180000,
  IDLE_TICK_MS: 5000,
};

function node() {
  return {
    value: "", textContent: "", hidden: false, title: "", disabled: false,
    setAttribute: function () {}, removeAttribute: function () {},
    addEventListener: function () {}, getAttribute: function () { return ""; },
    classList: { add: function () {}, remove: function () {}, toggle: function () {} },
    style: {},
  };
}
const dom = {};
[
  "batchNoteEl", "delModalEl", "dupBoxEl", "dupWarnEl", "panelApproveEl", "poolEl",
  "dupOverwriteEl", "dupMergeEl", "dupAbandonEl", "savedEl", "metricsEl",
  "panelMetricsEl", "panelStatusEl", "panelMetaGradeEl", "panelMetaSubjectEl",
  "panelMetaExamTypeEl", "panelMetaExamLevelEl", "panelMetaMonthEl",
  "panelMetaMockRoundEl", "panelMetaSemesterEl",
].forEach(function (key) { dom[key] = node(); });

const parsed = {
  type: "single_choice",
  stem: "已知一次函数 y=2x+1，求 x=1 时的函数值。",
  choices: ["3", "2"],
  answer: "A",
  analysis: "代入得 y=3。",
  errors: [],
};

const baseDoc = {
  schema_version: "3.0",
  id: "q_base0001",
  type: "single_choice",
  stem: "旧题干",
  stem_key: "s_qbase0001",
  prompt: "",
  ordinal: 1,
  options: [{ key: "A", content: "3" }, { key: "B", content: "2" }],
  answer: { kind: "choice", choice_keys: ["A"], final: "A" },
  difficulty: "L2",
  level: "L2",
  grade: "高二",
  tags: ["一次函数"],
  status: "published",
  revision: 7,
  author: "teacher",
  custom_flag: "keep-me",
  meta: {
    created_at: "2026-01-01T00:00:00+08:00",
    updated_at: "2026-02-01T00:00:00+08:00",
    revision: 7,
    status: "published",
    author: "teacher",
  },
  taxonomy: {
    textbook: "旧教材",
    chapter: "旧章",
    knowledge_point_ids: ["kp_1"],
    knowledge_names: { kp_1: "一次函数" },
    exam_point_ids: ["ep_1"],
  },
  source: {
    paper_title: "旧卷名",
    question_no: "3",
    school_id: "sch_001",
    school_ids: ["sch_001"],
    exam_level: "校级联考",
    month: 11,
  },
  extensions: {
    "org.example.handwriting": { strokes: 3 },
    "org.jiuzhang.editor": { grade: "高二" },
  },
};

const saveMeta = {
  type: "single_choice",
  difficulty: "L2",
  grade: "高二",
  prompt: "",
  ordinal: 1,
  stem_key: "s_qbase0001",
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

const calls = [];
function hostCall(method, payload) {
  calls.push({ method: method, payload: payload });
  if (method === "pending.duplicate") {
    return Promise.resolve({
      hit: false, level: "none", answer: { same: null },
      incoming: JSON.parse(JSON.stringify(poolDoc)),
    });
  }
  if (method === "pending.approve") {
    return Promise.resolve({ question_id: "q_merged0001" });
  }
  return Promise.resolve({ id: "q_saved0001" });
}

const coreSave = window.JzoEditorSave.create({
  coreState: coreState,
  defaultEntry: function () { return { difficulty: "L1", type: "single_choice" }; },
  defaultsOf: function () { return {}; },
  dock: function () {},
  hostCall: hostCall,
  keepExtensions: function (raw) { return Object.assign({}, raw || {}); },
  markDirty: function () {},
  panelSay: function () {},
  parseExamSource: function () { return parsed; },
  pushReceipt: function () {},
  queueWorklistSave: function () {},
  dom: dom,
});

function storedItem(document) {
  return {
    key: "q_base0001",
    savedId: "q_base0001",
    pendingId: "",
    batchId: "",
    source: "source-text",
    question: document,
    status: "stored",
    dirty: true,
    dev: {},
    assets: [],
  };
}

const poolDoc = {
  schema_version: "2.0",
  id: "p_merge01",
  type: "single_choice",
  stem: "池子里的旧题干",
  stem_key: "s_pmerge01",
  prompt: "",
  ordinal: 1,
  options: [{ key: "A", content: "3" }, { key: "B", content: "2" }],
  answer: { kind: "choice", choice_keys: ["A"], final: "A" },
  difficulty: "L2",
  level: "L2",
  grade: "高二",
  tags: ["一次函数"],
  meta: {
    created_at: "2026-01-01T00:00:00+08:00",
    updated_at: "2026-01-02T00:00:00+08:00",
    revision: 1,
    status: "draft",
    author: "teacher",
  },
  taxonomy: {
    textbook: "旧教材",
    chapter: "旧章",
    knowledge_point_ids: ["kp_1"],
    knowledge_names: { kp_1: "一次函数" },
  },
  source: { paper_title: "旧卷名", question_no: "3", school_id: "sch_001" },
  extensions: { "org.example.handwriting": { strokes: 3 } },
};

const approveItem = {
  key: "p_merge01",
  savedId: "",
  pendingId: "p_merge01",
  batchId: "B-001",
  status: "pending",
  source: "source-text",
  // 池内底档（后端 approve_engine 对稀疏选区也会以池内文档兜底合并）；
  // 这里给全底验证前端 mergeDoc 不覆盖非受管字段。
  question: JSON.parse(JSON.stringify(poolDoc)),
};

const approveMeta = Object.assign({}, saveMeta, { module_code: "M01", stem_key: "s_pmerge01" });

coreState.panel.selection = {
  index: 0, key: "p_merge01", pending_id: "p_merge01", saved_id: "",
  batch_id: "B-001", status: "pending", dirty: true,
  question_id: "", source: "source-text", images: [], extensions: {}, origin: null,
};

const uiApprove = window.JzoEditorApprove.create({
  coreState: coreState,
  closeModal: function () {},
  dock: function () {},
  dockWarn: function () {},
  errorDetail: function () { return ""; },
  explainHostError: function (error) { return String((error && error.message) || ""); },
  hostCall: hostCall,
  openModal: function () {},
  panel: coreState.panel,
  panelItem: function () { return approveItem; },
  panelSay: function () {},
  parseExamSource: function () { return parsed; },
  publish: function () {},
  questionFromParsed: coreSave.questionFromParsed,
  readForm: function () { return Object.assign({}, approveMeta); },
  saveItem: coreSave.saveItem,
  state: coreState.state,
  syncSchoolLock: function () {},
  validateForSave: coreSave.validateForSave,
  dom: dom,
});

function lastCall(method) {
  for (let index = calls.length - 1; index >= 0; index -= 1) {
    if (calls[index].method === method) return calls[index];
  }
  return null;
}

const result = { save: null, saveAlias: null, fresh: null, approve: null };

const saveItem = storedItem(JSON.parse(JSON.stringify(baseDoc)));
coreSave.saveItem(saveItem, JSON.parse(JSON.stringify(saveMeta)), "save").then(function () {
  const call = lastCall("bank.update");
  result.save = {
    method: call && call.method,
    payload: call && call.payload,
    before: baseDoc,
  };
  // 改了难度再存一次：旧 level 与 difficulty 必须对齐（契约硬边界），不是丢掉 level。
  const aliasMeta = Object.assign(JSON.parse(JSON.stringify(saveMeta)), { difficulty: "L3" });
  const aliasItem = storedItem(JSON.parse(JSON.stringify(baseDoc)));
  return coreSave.saveItem(aliasItem, aliasMeta, "save").then(function () {
    const aliasCall = lastCall("bank.update");
    result.saveAlias = { doc: aliasCall && aliasCall.payload && aliasCall.payload.question };
    // 新建题目：item.question 是空对象（没有底），走引擎创建，行为与纯重建一致。
    const freshItem = {
      key: "idx:0", savedId: "", pendingId: "", batchId: "",
      source: "source-text", question: {}, status: "pending", dirty: false,
      dev: {}, assets: [],
    };
    const freshMeta = JSON.parse(JSON.stringify(saveMeta));
    freshMeta.module_code = "M01";
    freshMeta.difficulty = "L2";
    return coreSave.saveItem(freshItem, freshMeta, "save").then(function (outcome) {
      const freshCall = lastCall("bank.engine_create");
      result.fresh = {
        method: freshCall && freshCall.method,
        payload: freshCall && freshCall.payload,
        outcome: outcome,
      };
      uiApprove.onApprove(JSON.parse(JSON.stringify(approveMeta)));
      return new Promise(function (resolve) { setTimeout(resolve, 60); });
    });
  });
}).then(function () {
  const call = lastCall("pending.approve");
  result.approve = { method: call && call.method, payload: call && call.payload, pool: poolDoc };
  process.stdout.write("RESULT:" + JSON.stringify(result));
}).catch(function (error) {
  process.stderr.write("DRIVER_ERROR:" + String((error && error.stack) || error));
  process.exitCode = 1;
});
"""


class SaveMergeTest(unittest.TestCase):
    """用真实插件 JS 跑主保存链与单题入库，断言非受管字段逐字保留。"""

    @classmethod
    def setUpClass(cls) -> None:
        if not NODE:
            raise unittest.SkipTest("未找到 node，无法执行插件 JS；本模块跳过而不是假绿")
        for name in ("core_doc_merge.js", "core_save.js", "ui_approve.js"):
            if not (DIST / name).is_file():
                raise unittest.SkipTest("找不到插件 dist/" + name)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        driver = Path(cls.tmp.name) / "save_merge_driver.js"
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
        if json.dumps(left, ensure_ascii=False, sort_keys=True) != json.dumps(
                right, ensure_ascii=False, sort_keys=True):
            raise AssertionError("字段被改动：%r != %r" % (left, right))

    def test_01_save_item_keeps_every_non_managed_field(self) -> None:
        """bank.update 载荷：tags / meta / 自定义字段 / 子键级 taxonomy·source 逐字保留。"""
        captured = self.result["save"]
        self.assertEqual(captured["method"], "bank.update")
        before = captured["before"]
        payload = captured["payload"]
        self.assertEqual(payload["id"], "q_base0001", "更新必须带题号")
        doc = payload["question"]

        self._same(doc.get("tags"), before["tags"])
        for key in ("status", "revision", "author", "custom_flag", "level"):
            self._same(doc.get(key), before[key])
        self._same(doc.get("meta"), before["meta"])
        self._same((doc.get("taxonomy") or {}).get("knowledge_names"),
                   before["taxonomy"]["knowledge_names"])
        self._same((doc.get("taxonomy") or {}).get("exam_point_ids"),
                   before["taxonomy"]["exam_point_ids"])
        for key in ("school_id", "school_ids", "exam_level", "month"):
            self._same((doc.get("source") or {}).get(key), before["source"][key])
        self._same((doc.get("extensions") or {}).get("org.example.handwriting"),
                   before["extensions"]["org.example.handwriting"])

        # 受管字段仍按本次输入覆盖，不能被「保留旧文档」挡住。
        self.assertEqual(doc["stem"], "已知一次函数 y=2x+1，求 x=1 时的函数值。")
        self.assertEqual(doc["difficulty"], "L2")
        self.assertEqual(doc["source"]["paper_title"], "新卷名")
        self.assertEqual(doc["source"]["question_no"], "9")
        self.assertEqual(doc["source"]["exam_type"], "月考")
        self.assertEqual(doc["source"]["year"], 2026)
        self.assertEqual(doc["taxonomy"]["textbook"], "人教A版")
        self.assertEqual(doc["taxonomy"]["chapter"], "第三章")

    def test_02_changed_difficulty_keeps_level_consistent(self) -> None:
        """难度改了：level 不丢，但必须对齐 difficulty（契约判「与 difficulty 不一致」）。"""
        doc = self.result["saveAlias"]["doc"]
        self.assertEqual(doc["difficulty"], "L3")
        self.assertEqual(doc.get("level"), "L3")

    def test_03_new_question_without_base_still_works(self) -> None:
        """新建题目（没有底）走引擎创建，行为不变，不因合并逻辑报错。"""
        fresh = self.result["fresh"]
        self.assertEqual(fresh["method"], "bank.engine_create")
        engine = fresh["payload"]["question"]
        self.assertEqual(engine["type"], "single_choice")
        self.assertEqual(engine["stem"], "已知一次函数 y=2x+1，求 x=1 时的函数值。")
        self.assertNotIn("id", fresh["payload"], "新建题号由底座签发，插件不许带")
        self.assertEqual(fresh["outcome"]["created"], True)
        self.assertEqual(fresh["outcome"]["question_id"], "q_saved0001")

    def test_04_approve_keeps_every_non_managed_field(self) -> None:
        """单题入库（pending.approve）：底是池内文档，tags / meta / 子键原样带过去。"""
        captured = self.result["approve"]
        self.assertEqual(captured["method"], "pending.approve")
        payload = captured["payload"]
        self.assertEqual(payload["pending_id"], "p_merge01")
        self.assertTrue(payload["engine"])
        doc = payload["question"]
        pool = captured["pool"]

        self._same(doc.get("tags"), pool["tags"])
        self._same(doc.get("meta"), pool["meta"])
        self._same(doc.get("level"), pool["level"])
        self._same((doc.get("taxonomy") or {}).get("knowledge_names"),
                   pool["taxonomy"]["knowledge_names"])
        self._same((doc.get("source") or {}).get("school_id"), pool["source"]["school_id"])
        self._same((doc.get("extensions") or {}).get("org.example.handwriting"),
                   pool["extensions"]["org.example.handwriting"])

        self.assertEqual(doc["stem"], "已知一次函数 y=2x+1，求 x=1 时的函数值。")
        self.assertEqual(doc["source"]["paper_title"], "新卷名")
        self.assertEqual(doc["taxonomy"]["textbook"], "人教A版")
        self.assertEqual(doc["difficulty"], "L2")


if __name__ == "__main__":
    unittest.main()
