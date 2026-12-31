# -*- coding: utf-8 -*-
"""前端「老师手动明确清空」回归：真实插件 JS 在 Node 里跑。

钉住 2026-12-27 拍板口径：
1. 老师删光学校简称并点【确定】→ ``pending.set_meta`` 载荷带 ``cleared_fields: ["body"]``，
   并把 school_id / school_ids 一并送空；普通空值（没点确定、没显式清空）不带标记；
2. 还没点【确定】时的自动同步 / 晚到回执把旧 body 带回来时，界面仍保持已清空；
3. 点【确定】保存成功后清空标记消费掉，再点一次不会重复发送。

运行：``.venv/Scripts/python.exe -m unittest tests.test_meta_explicit_clear_frontend``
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

PLUGIN_DIR = (plugin_source_root() or (ROOT / "plugins")) / "org.jiuzhang.editor"
DIST = PLUGIN_DIR / "dist"
NODE = shutil.which("node")

_DRIVER = r"""
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const DIST = process.argv[2];

function must(ok, message) { if (!ok) throw new Error(message); }

function makeEl(id) {
  const el = {
    id: id || "", value: "", hidden: false, textContent: "", style: {},
    attrs: {}, listeners: {},
    setAttribute: function (n, v) { el.attrs[n] = String(v); },
    getAttribute: function (n) { return el.attrs[n] == null ? "" : el.attrs[n]; },
    removeAttribute: function (n) { delete el.attrs[n]; },
    addEventListener: function (type, fn) {
      if (!el.listeners[type]) el.listeners[type] = [];
      el.listeners[type].push(fn);
    },
    contains: function () { return false; },
    getClientRects: function () { return []; },
  };
  el.classList = { add: function () {}, remove: function () {}, contains: function () { return false; } };
  return el;
}

const nodes = {
  epMetaSec: makeEl("epMetaSec"),
  epMetaBody: makeEl("epMetaBody"),
  epMetaBodyFull: makeEl("epMetaBodyFull"),
  epMetaExamLevel: makeEl("epMetaExamLevel"),
  epMetaExamType: makeEl("epMetaExamType"),
  epSrcName: makeEl("epSrcName"),
  epMetaConfirmNote: makeEl("epMetaConfirmNote"),
  epMetaFillNote: makeEl("epMetaFillNote"),
};
const doc = {
  activeElement: null,
  body: makeEl("body"),
  getElementById: function (id) { return nodes[id] || null; },
  createElement: function () { return makeEl(""); },
};
global.document = doc;

const values = { body: "", exam_level: "高考", exam_type: "模拟考", region: "", grade: "" };
const calls = [];
const hostCall = function (method, payload) {
  calls.push({ method: method, payload: JSON.parse(JSON.stringify(payload || {})) });
  if (method === "pending.batch_list") {
    return Promise.resolve({ batches: [{
      batch_id: "B-216",
      source_name: "2024齐齐哈尔三模数学试题.pdf",
      meta: {
        source_name: "2024齐齐哈尔三模数学试题.pdf",
        display_name: "2024齐齐哈尔三模数学试题",
        body: "东北育才", school_id: "", school_ids: [], region: "齐齐哈尔",
        region_id: 67, exam_level: "高考", exam_type: "模拟考", year: 2024,
        school_details: [],
      },
    }] });
  }
  if (method === "pending.set_meta") {
    const clears = Array.isArray(payload.cleared_fields) ? payload.cleared_fields : [];
    const meta = {
      source_name: "2024齐齐哈尔三模数学试题.pdf",
      display_name: "2024齐齐哈尔三模数学试题",
      body: clears.indexOf("body") >= 0 ? "" : "东北育才",
      school_id: "", school_ids: [], region: "齐齐哈尔", region_id: 67,
      exam_level: "高考", exam_type: "模拟考", year: 2024, school_details: [],
    };
    return Promise.resolve({ meta: meta, batch: { batch_id: "B-216", meta: meta }, sync: { state: "done", synced: 1 } });
  }
  return Promise.resolve({});
};

const fields = {
  getValue: function (name) { return values[name] == null ? "" : values[name]; },
  setValue: function (name, value) { values[name] = value == null ? "" : String(value); },
  clearField: function (name) {
    const key = name === "school" || name === "school_ids" || name === "school_id" ? "body" : name;
    values[key] = "";
  },
  showError: function () {}, clearError: function () {}, refresh: function () {},
  syncFromMeta: function (meta) {
    if (!meta) return;
    ["body", "region", "grade", "exam_level", "exam_type", "semester"].forEach(function (key) {
      if (Object.prototype.hasOwnProperty.call(meta, key)) values[key] = meta[key] == null ? "" : String(meta[key]);
    });
    ["year", "month", "mock_round"].forEach(function (key) {
      if (Object.prototype.hasOwnProperty.call(meta, key)) values[key] = meta[key] == null ? "" : String(meta[key]);
    });
  },
  applyExamLevelCascade: function () {}, applyGlobalsFallback: function () {},
  renderBodyRegion: function () {}, syncAcademicYear: function () {},
  levelNames: function () { return ["高考", "模拟考"]; },
  normalizeExamType: function (value) { return value || ""; },
  getIds: function () {
    return { region_id: "67", exam_level_id: "1", exam_type_id: "3", grade_id: "", school_id: "sch_fa94ffb398d" };
  },
  bindFields: function () {},
};
const rules = { toggle: function () {}, syncFromMonth: function () {}, reset: function () {} };
global.window = {
  setTimeout: setTimeout, clearTimeout: clearTimeout, addEventListener: function () {},
  JzoEditorMetaFields: { create: function () { return fields; } },
  JzoEditorMetaHist: {
    fieldRules: function () { return rules; },
    monthApplies: function () { return true; },
    isMockType: function () { return false; },
    semesterApplies: function () { return true; },
  },
};

vm.runInThisContext(fs.readFileSync(path.join(DIST, "ui_std_name.js"), "utf8"),
  { filename: "ui_std_name.js" });

const panel = {
  schools: [{ id: "sch_fa94ffb398d", full_name: "东北育才学校", short_name: "东北育才" }],
  schoolAdded: {}, schoolDropped: {},
};
const dom = {
  panelSrcNameEl: nodes.epSrcName,
  panelMetaYearEl: makeEl("epMetaYear"),
  panelMetaMonthEl: makeEl("epMetaMonth"),
  panelMetaMockRoundEl: makeEl("epMetaMockRound"),
  panelMetaExamLevelEl: nodes.epMetaExamLevel,
  panelMetaConfirmNoteEl: nodes.epMetaConfirmNote,
  panelMetaFillNoteEl: nodes.epMetaFillNote,
  panelMetaSecEl: nodes.epMetaSec,
};
const std = global.window.JzoEditorStdName.create({
  coreState: { panel: panel }, dom: dom,
  dockWarn: function () {}, errorDetail: function () { return ""; },
  hostCall: hostCall, panelSay: function () {}, refreshBatches: function () {},
  renderFoldSummary: function () {},
});

function lastMetaPayload() {
  const items = calls.filter(function (item) { return item.method === "pending.set_meta"; });
  return items.length ? items[items.length - 1].payload : null;
}
function emitUserInput(id) {
  const handlers = nodes.epMetaSec.listeners.input || [];
  must(handlers.length > 0, "ui_std_name 没挂 input 监听");
  handlers.forEach(function (fn) { fn({ target: nodes[id] }); });
}
const tick = function () { return new Promise(function (resolve) { setImmediate(resolve); }); };

(async function () {
  const result = {};
  await std.loadBatchMeta("B-216", { silent: true });
  result.loadedBody = values.body;

  // 老师把自由填写的学校简称删光（input 事件），还没点确定。
  values.body = "";
  emitUserInput("epMetaBody");

  // 自动同步（silent）不带显式清空标记；晚到回执把旧 body 写回来后，界面仍保持空。
  await std.applyMetaSync({ silent: true });
  result.silentPayload = lastMetaPayload();
  result.bodyAfterStaleReceipt = values.body;

  // 点【确定】：带 cleared_fields:["body"]，school_id / school_ids 一并送空。
  await std.applyMetaSync();
  result.confirmPayload = lastMetaPayload();
  result.bodyAfterConfirm = values.body;

  // 清空标记已消费：再点一次不会重复发。
  await std.applyMetaSync();
  result.secondPayload = lastMetaPayload();

  must(result.loadedBody === "东北育才", "加载 meta 后应显示东北育才");
  must(result.silentPayload && JSON.stringify(result.silentPayload.cleared_fields) === "[]",
    "silent 自动同步不应带清空标记");
  must(result.bodyAfterStaleReceipt === "", "晚到旧回执不许可把已清空的 body 回填："
    + JSON.stringify(result.bodyAfterStaleReceipt));
  must(result.confirmPayload && JSON.stringify(result.confirmPayload.cleared_fields) === '["body"]',
    "确认必须发送 cleared_fields=[body]：" + JSON.stringify(result.confirmPayload));
  must(result.confirmPayload.body === "", "确认载荷 body 必须为空");
  must(result.confirmPayload.school_id === "", "确认载荷 school_id 必须为空");
  must(Array.isArray(result.confirmPayload.school_ids) && result.confirmPayload.school_ids.length === 0,
    "确认载荷 school_ids 必须为空数组");
  must(result.secondPayload && JSON.stringify(result.secondPayload.cleared_fields) === "[]",
    "保存成功后清空标记要消费掉：" + JSON.stringify(result.secondPayload));

  process.stdout.write("RESULT:" + JSON.stringify(result));
})().catch(function (error) {
  process.stderr.write("DRIVER_ERROR:" + String((error && error.stack) || error));
  process.exitCode = 1;
});
"""


class MetaExplicitClearFrontendTest(unittest.TestCase):
    def test_frontend_sends_cleared_fields_only_on_confirm(self) -> None:
        if not NODE:
            self.skipTest("没有 node，跳过真实插件 JS 回归")
        if not (DIST / "ui_std_name.js").exists():
            self.skipTest(f"插件源码不在场：{DIST}")
        with tempfile.TemporaryDirectory() as tmp:
            driver = Path(tmp) / "driver.js"
            driver.write_text(_DRIVER, encoding="utf-8")
            completed = subprocess.run(
                [NODE, str(driver), str(DIST)], capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=30,
                cwd=str(Path(tmp) / ".."),
            )
        if completed.returncode != 0:
            self.fail("插件 JS 执行失败：" + (completed.stderr or completed.stdout)[:4000])
        line = next((row for row in completed.stdout.splitlines() if row.startswith("RESULT:")), "")
        self.assertTrue(line, completed.stdout[:2000])
        result = json.loads(line[len("RESULT:"):])
        self.assertEqual(result["confirmPayload"]["cleared_fields"], ["body"])
        self.assertEqual(result["bodyAfterStaleReceipt"], "")
        self.assertEqual(result["secondPayload"]["cleared_fields"], [])


if __name__ == "__main__":
    unittest.main()
