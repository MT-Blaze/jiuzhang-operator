# -*- coding: utf-8 -*-
"""方案 B 回归：批次列表态辅助栏「批次公共元数据」所有字段为空。

2026-12-29 用户拍板方案 B：没进审核台（mode === "list"）时，辅助栏不认领任何批次——
所有字段显示为空、批次号不显示，也不发 pending.set_meta；进入审核台后行为照旧。

本模块用**真实插件 JS** 在 Node 里跑两条运行时路径：
1. ``ui_panel.applySelection({mode:"list"})``：残留的旧批次卡片 / meta / 学校名单 /
   批号全部归零，且走 ``resetBatchMeta``（不认领批次、不调 syncBatchContext）；
2. ``core_selection.listPayload`` 不携带 meta / 残留批号；列表态 ``saveWorklist`` 写
   一份 ``mode:"list"`` 的空清单覆盖旧草稿，review 态照旧写 items；
外加对 ui_std_name / ui_batches / ui_panel_glue 接线点的静态断言。

运行：``.venv/Scripts/python.exe -m unittest tests.test_meta_list_empty``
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
sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402

try:  # 证据行要能直接贴进回传单，不受 Windows 控制台默认 GBK 影响
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, OSError):
    pass

PLUGIN_DIR = (plugin_source_root() or (ROOT / "plugins")) / "org.jiuzhang.editor"
DIST = PLUGIN_DIR / "dist"
NODE = shutil.which("node")

_DRIVER = r"""
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const DIST = process.argv[2];
const SCENARIO = process.argv[3];

function must(ok, message) {
  if (!ok) throw new Error(message);
}

function makeEl(id) {
  const el = {
    id: id || "", textContent: "", value: "", hidden: false, disabled: false,
    selectedIndex: -1, style: {}, attrs: {}, _classes: {},
    setAttribute: function (name, value) { el.attrs[name] = String(value); },
    getAttribute: function (name) {
      return Object.prototype.hasOwnProperty.call(el.attrs, name) ? el.attrs[name] : "";
    },
    removeAttribute: function (name) { delete el.attrs[name]; },
    addEventListener: function () {},
    classList: {
      add: function (name) { el._classes[name] = true; },
      remove: function (name) { delete el._classes[name]; },
      toggle: function (name, on) {
        if (on === undefined ? !el._classes[name] : on) el._classes[name] = true;
        else delete el._classes[name];
      },
    },
  };
  return el;
}

function bootPanel() {
  global.window = { setTimeout: setTimeout, clearTimeout: clearTimeout };
  global.document = { activeElement: null, createElement: function () { return makeEl("div"); }, getElementById: function () { return null; } };
  vm.runInThisContext(
    fs.readFileSync(path.join(DIST, "ui_panel.js"), "utf8"),
    { filename: "ui_panel.js" });
  const nodes = {};
  function node(key) {
    if (!nodes[key]) nodes[key] = makeEl(key);
    return nodes[key];
  }
  const dom = new Proxy({}, {
    get: function (target, key) {
      if (!(key in target)) target[key] = node(String(key));
      return target[key];
    },
  });
  const panel = {
    view: "", selection: null, currentEntry: null, metaConfirmed: false,
    meta: {}, schools: [], batchId: "", batchCard: null, batchMeta: {},
    source: "", swap: false, originOpen: false, ai: { state: "idle", key: "" },
    saving: false, metaSyncing: false,
  };
  const calls = { reset: 0, render: 0, sync: 0, aiClear: 0, clearDup: 0, say: [] };
  const api = global.window.JzoEditorPanel.create({
    coreState: { DIFFICULTY_VALUES: [], TYPE_LABELS: {}, panel: panel },
    dom: dom,
    aiClear: function () { calls.aiClear += 1; },
    collapseMetaSection: function () {},
    presetDifficulty: function () { return ""; },
    panelSay: function (msg, tone, kind) { calls.say.push({ msg: msg, tone: tone, kind: kind }); },
    queueMetaSave: function () {},
    renderAi: function () {},
    renderBatchMeta: function () { calls.render += 1; },
    renderMounted: function () {},
    renderPool: function () {},
    repaintPanel: function () {},
    setOriginButton: function () {},
    setSwapButton: function () {},
    syncBatchContext: function () { calls.sync += 1; },
    resetBatchMeta: function () { calls.reset += 1; },
    clearDup: function () { calls.clearDup += 1; },
  });
  return { api: api, panel: panel, dom: dom, calls: calls };
}

function panelList() {
  const ctx = bootPanel();
  // 模拟从审核台残留下来的旧批状态（旧代码会把它摆进列表态并认领）。
  ctx.panel.view = "review";
  ctx.panel.selection = { key: "old", batch_id: "B-OLD" };
  ctx.panel.batchId = "B-OLD";
  ctx.panel.batchCard = { batch_id: "B-OLD", meta: { year: 2024, display_name: "旧卷" } };
  ctx.panel.batchMeta = { year: 2024, display_name: "旧卷" };
  ctx.panel.schools = [{ id: "sch_1", short_name: "旧学校" }];
  ctx.dom.panelBatchIdEl.textContent = "B-OLD";
  ctx.dom.panelBatchIdEl.hidden = false;

  ctx.api.applySelection({
    mode: "list",
    batch_id: "B-OLD",
    batches: [{ batch_id: "B-OLD", meta: { year: 2024, display_name: "旧卷" } }],
  });

  return {
    view: ctx.panel.view,
    selection: ctx.panel.selection,
    currentEntry: ctx.panel.currentEntry,
    batchId: ctx.panel.batchId,
    batchCard: ctx.panel.batchCard,
    batchMeta: ctx.panel.batchMeta,
    schools: ctx.panel.schools.length,
    resetCalls: ctx.calls.reset,
    renderCalls: ctx.calls.render,
    syncCalls: ctx.calls.sync,
    batchIdText: ctx.dom.panelBatchIdEl.textContent,
    batchIdHidden: ctx.dom.panelBatchIdEl.hidden,
    progressTotal: ctx.dom.panelProgressEl.getAttribute("data-total"),
    progressActive: ctx.dom.panelProgressEl.getAttribute("data-active"),
    statusText: ctx.dom.panelStatusEl.textContent,
    statusKind: ctx.dom.panelStatusEl.getAttribute("data-status"),
  };
}

function selectionList() {
  global.window = { setTimeout: setTimeout, clearTimeout: clearTimeout };
  global.document = { createElement: function () { return makeEl("div"); }, getElementById: function () { return null; } };
  vm.runInThisContext(
    fs.readFileSync(path.join(DIST, "core_selection.js"), "utf8"),
    { filename: "core_selection.js" });

  const state = {
    mode: "list", batchId: "B-OLD", items: [{ key: "k1", source: "题干", active: true }],
    active: 0, batches: [{ batch_id: "B-1", source_name: "卷1", meta: { year: 2024, display_name: "卷1" } }],
    swap: false, originOpen: false,
  };
  const calls = [];
  const api = global.window.JzoEditorSelection.create({
    coreState: {
      DEV_NS: "org.jiuzhang.editor.dev", DIFFICULTY_VALUES: [], DRAFT_WORKLIST_KEY: "editor:v2:worklist",
      SELECTION_MS: 160, SOURCE_MAX: 600000, TYPE_VALUES: [], WORKLIST_DRAFT_MS: 600,
      state: state, panel: {},
    },
    fieldAtOffset: function () { return ""; },
    hostCall: function (method, payload) {
      calls.push({ method: method, payload: payload });
      return Promise.resolve({});
    },
    parsedOf: function () { return { errors: [], type: "" }; },
    poolCounts: function () { return { fresh: 0, stored: 0, dirty: 0, errored: 0 }; },
    publish: function () {},
    scheduleRender: function () {},
    trunc: function (value) { return String(value == null ? "" : value); },
    rememberBatchPosition: function () { calls.push({ method: "rememberBatchPosition" }); },
  });

  const listPayload = api.listPayload();
  state.items = [];
  api.saveWorklist();
  const listDraft = calls.find(function (item) { return item.method === "draft.save"; });
  const remembersAfterList = calls.filter(function (item) { return item.method === "rememberBatchPosition"; }).length;

  state.mode = "review";
  state.batchId = "B-1";
  state.items = [{ key: "k1", source: "题干", active: true, question: {}, status: "pending", dev: { confidence: 0.9 }, pendingId: "p1", batchId: "B-1" }];
  const reviewPayload = api.worklistValue();
  const beforeReview = calls.length;
  api.saveWorklist();
  const reviewCalls = calls.slice(beforeReview);

  return {
    listBatchId: listPayload.batch_id,
    listTotal: listPayload.total,
    listBatchKeys: Object.keys(listPayload.batches[0] || {}),
    listDraft: listDraft ? listDraft.payload.value : null,
    remembersAfterList: remembersAfterList,
    reviewMode: reviewPayload.mode,
    reviewItems: reviewPayload.items.length,
    reviewMethods: reviewCalls.map(function (item) { return item.method; }),
    reviewDraft: (reviewCalls.find(function (item) { return item.method === "draft.save"; }) || {}).payload,
  };
}

const scenarios = { panelList: panelList, selectionList: selectionList };
const run = scenarios[SCENARIO];
if (!run) {
  process.stderr.write("DRIVER_ERROR:未知场景 " + SCENARIO + "\n");
  process.exitCode = 1;
} else {
  try {
    process.stdout.write("RESULT:" + JSON.stringify(run()));
  } catch (error) {
    process.stderr.write("DRIVER_ERROR:" + String((error && error.stack) || error) + "\n");
    process.exitCode = 1;
  }
}
"""


class MetaListEmptyTest(unittest.TestCase):
    """方案 B：列表态不认领任何批次、公共元数据全空。"""

    def test_static_wiring(self) -> None:
        panel = (DIST / "ui_panel.js").read_text(encoding="utf-8")
        list_fn = panel[panel.index("function applyListSelection(sel)"):panel.index("function applySelection(sel)")]
        for snippet in (
            'panel.batchCard = null; panel.batchMeta = {}; panel.batchId = ""; panel.schools = [];',
            'renderBatchId("");',
            "resetBatchMeta()",
        ):
            self.assertIn(snippet, list_fn, f"applyListSelection 缺少方案 B 归零：{snippet}")
        self.assertNotIn("claimBatchMeta", list_fn, "列表态不许再认领任何批次")
        self.assertNotIn("cards[0]", list_fn, "列表态不许拿第一张卡兜底")
        self.assertNotIn("syncBatchContext", list_fn)

        std = (DIST / "ui_std_name.js").read_text(encoding="utf-8")
        reset = std[std.index("function resetBatchMeta()"):std.index("function claimBatchMeta(")]
        for snippet in (
            "metaSyncTimer = 0; metaBatchId = \"\";",
            "if (typeof fields.resetSentRegion === \"function\") fields.resetSentRegion();",
            "stopMetaSyncPoll(); clearMetaLoading(); stopFillPoll();",
            "panel.batchCard = null; panel.batchMeta = {}; panel.batchId = \"\"; panel.schools = [];",
            "renderBatchMeta();",
        ):
            self.assertIn(snippet, reset, f"resetBatchMeta 缺少归零动作：{snippet}")
        fields_js = (DIST / "ui_meta_fields.js").read_text(encoding="utf-8")
        self.assertIn("resetSentRegion: function () { sentRegion = { batch: \"\", id: null }; }", fields_js,
                      "列表归零后要清掉地区回执去重记忆，否则重进同一批不再回填地区")
        self.assertIn("if (!text(panel.batchId)) return Promise.resolve(null);", std,
                      "applyMetaSync 在列表空态下不许发同步")
        self.assertIn("function queueMetaSync() { if (renderingMeta) return; if (!text(panel.batchId)) return;", std,
                      "queueMetaSync 在列表空态下不许排队")

        batches = (DIST / "ui_batches.js").read_text(encoding="utf-8")
        back = batches[batches.index("function backToList("):batches.index("function mergeStashDoc(")]
        self.assertIn('state.batchId = ""; state.items = []; state.active = 0;', back,
                      "回列表必须清掉残留批号与题列")
        self.assertIn("state.pageImages = []; state.scanBatch = false; state.route = {}; state.dirty = false;", back)

        selection = (DIST / "core_selection.js").read_text(encoding="utf-8")
        payload = selection[selection.index("function listPayload()"):selection.index("function keepExtensions(")]
        self.assertIn('batch_id: ""', payload, "列表选区不许携带残留批号")
        self.assertNotIn("meta:", payload, "列表选区不再携带整份批次 meta")
        self.assertIn('mode: state.mode === "list" ? "list" : "review"', selection,
                      "工作清单草稿要标明当前视图")
        self.assertIn('if (!state.items.length && !listMode) return;', selection,
                      "列表态写空草稿覆盖旧批，review 态无题仍不写")

        glue = (DIST / "ui_panel_glue.js").read_text(encoding="utf-8")
        draft = glue[glue.index("function applyDraftSelection(value)"):glue.index("function onPanelPendingUpdated(")]
        self.assertIn('if (panel.selection || panel.view === "list") return;', draft)
        self.assertIn("if (!value || value.mode !== \"review\") return;", draft,
                      "旧草稿 / 列表草稿不许把上一批 meta 回灌回来")
        self.assertIn("if (!panel.batchId || panel.metaSyncing) return; loadBatchMeta(panel.batchId);", glue,
                      "列表态 / 自己同步在飞时不许用旧缓存卡片重读 meta")

        protocol = (DIST / "core_protocol.js").read_text(encoding="utf-8")
        activate = protocol[protocol.index('if (message.method === "plugin.activate")'):
                            protocol.index('if (message.method === "plugin.deactivate")')]
        self.assertIn('setMode("list");\n      // 首屏就是列表：立刻把列表态空工作清单落下', activate,
                      "画布激活落在列表态时要立刻写空工作草稿")

    @unittest.skipUnless(NODE, "本机没有 node：跑不了真实插件 JS")
    def test_apply_list_selection_empties_the_panel(self) -> None:
        result = self._run("panelList")
        self.assertEqual(result["view"], "list")
        self.assertIsNone(result["selection"])
        self.assertIsNone(result["currentEntry"])
        self.assertEqual(result["batchId"], "", "列表态不许保留残留批号")
        self.assertIsNone(result["batchCard"], "列表态不许保留旧批次卡片")
        self.assertEqual(result["batchMeta"], {}, "列表态 meta 必须为空")
        self.assertEqual(result["schools"], 0, "列表态学校名单必须清空")
        self.assertEqual(result["resetCalls"], 1, "列表态必须走 resetBatchMeta 归零")
        self.assertEqual(result["renderCalls"], 0, "有 resetBatchMeta 时不要重复 renderBatchMeta")
        self.assertEqual(result["syncCalls"], 0, "列表态不许认领批次 / 加载旧批 meta")
        self.assertEqual(result["batchIdText"], "", "批次号文本不显示")
        self.assertTrue(result["batchIdHidden"], "批次号节点隐藏")
        self.assertEqual(result["progressTotal"], "1")
        self.assertEqual(result["progressActive"], "0")
        self.assertEqual(result["statusKind"], "list")

    @unittest.skipUnless(NODE, "本机没有 node：跑不了真实插件 JS")
    def test_list_payload_and_worklist_drop_stale_batch(self) -> None:
        result = self._run("selectionList")
        self.assertEqual(result["listBatchId"], "", "列表选区不许带残留批号")
        self.assertEqual(result["listTotal"], 0, "列表选区不许把旧题列数量传给辅助栏")
        self.assertNotIn("meta", result["listBatchKeys"], "列表选区不再携带整份批次 meta")
        self.assertEqual(result["listDraft"]["mode"], "list")
        self.assertEqual(result["listDraft"]["items"], [], "列表态草稿写成空清单覆盖旧批")
        self.assertEqual(result["remembersAfterList"], 0, "列表态不记上一批审到第几题")
        self.assertEqual(result["reviewMode"], "review")
        self.assertEqual(result["reviewItems"], 1)
        self.assertEqual(result["reviewMethods"], ["draft.save", "rememberBatchPosition"],
                         "review 态保存工作清单与位置记忆照旧")

    def _run(self, scenario: str) -> dict:
        if not DIST.is_dir():
            self.fail("找不到插件 dist 目录：" + str(DIST))
        with tempfile.TemporaryDirectory() as work:
            driver = Path(work) / "meta_list_empty_driver.js"
            driver.write_text(_DRIVER, encoding="utf-8")
            completed = subprocess.run(
                [NODE, str(driver), str(DIST), scenario],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=120,
            )
        if completed.returncode != 0:
            self.fail("node 驱动失败（rc=%s）：\n%s\n%s"
                      % (completed.returncode, completed.stdout[-3000:], completed.stderr[-3000:]))
        marker = "RESULT:"
        index = completed.stdout.rfind(marker)
        if index < 0:
            self.fail("驱动没有输出 RESULT：\n" + completed.stdout[-3000:])
        return json.loads(completed.stdout[index + len(marker):])


if __name__ == "__main__":
    unittest.main()
