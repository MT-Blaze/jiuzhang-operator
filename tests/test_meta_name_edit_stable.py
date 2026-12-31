# -*- coding: utf-8 -*-
"""连续编辑卷名时学校/地区/考试层级不跳动（真实插件 JS 在 Node 里跑）。

钉住 2026-12-27 反馈：
1. 在卷名输入框里连续删改字符：不触发 ``pending.set_meta``，光标选区不变，
   学校简称/学校全称/参考地区/考试层级一个字节都不动；
2. 正在编辑卷名时收到晚到的批次元数据回执（哪怕回执里是旧的/别的学校地区）：
   不重写字段控件，已显示的值保持不变；
3. 失焦保存卷名：只发 ``name_only: true`` + ``display_name``，其余字段一律不送值；
   回执落地后学校/地区/考试层级仍不变；卷名没改时失焦不发 PATCH。

运行：``.venv/Scripts/python.exe -m unittest tests.test_meta_name_edit_stable``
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
    attrs: {}, listeners: {}, selectionStart: 0, selectionEnd: 0, selectionDirection: "none",
    scrollHeight: 58,
    setAttribute: function (n, v) { el.attrs[n] = String(v); },
    getAttribute: function (n) { return el.attrs[n] == null ? "" : el.attrs[n]; },
    removeAttribute: function (n) { delete el.attrs[n]; },
    addEventListener: function (type, fn) {
      if (!el.listeners[type]) el.listeners[type] = [];
      el.listeners[type].push(fn);
    },
    removeEventListener: function () {},
    contains: function (node) { return node === el; },
    getClientRects: function () { return [{}]; },
    getBoundingClientRect: function () { return { left: 0, top: 0, width: 300, height: 30 }; },
    setSelectionRange: function (start, end, direction) {
      el.selectionStart = start; el.selectionEnd = end;
      el.selectionDirection = direction == null ? "none" : direction;
    },
    fire: function (type, event) {
      (el.listeners[type] || []).forEach(function (fn) { fn(event || {}); });
    },
  };
  el.classList = {
    add: function () {}, remove: function () {}, contains: function () { return false; },
    toggle: function () {},
  };
  return el;
}

const nodes = {
  epSrcName: makeEl("epSrcName"),
  epMetaSec: makeEl("epMetaSec"),
  epMetaYear: makeEl("epMetaYear"),
  epMetaMonth: makeEl("epMetaMonth"),
  epMetaMockRound: makeEl("epMetaMockRound"),
  epMetaExamLevel: makeEl("epMetaExamLevel"),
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

const values = {
  body: "", region: "", exam_level: "", exam_type: "", grade: "", year: "",
  month: "", mock_round: "", semester: "",
};
let syncCount = 0;
let refreshCount = 0;
const fakeFields = {
  getValue: function (name) { return values[name] == null ? "" : values[name]; },
  setValue: function (name, value) { values[name] = value == null ? "" : String(value); },
  clearField: function (name) { values[name] = ""; },
  showError: function () {}, clearError: function () {},
  refresh: function () { refreshCount += 1; },
  syncFromMeta: function (meta) {
    syncCount += 1;
    ["body", "region", "exam_level", "exam_type", "grade", "year",
     "month", "mock_round", "semester"].forEach(function (key) {
      if (Object.prototype.hasOwnProperty.call(meta || {}, key)) {
        values[key] = meta[key] == null ? "" : String(meta[key]);
      }
    });
  },
  applyExamLevelCascade: function () {}, applyGlobalsFallback: function () {},
  renderBodyRegion: function () {}, syncAcademicYear: function () {},
  levelNames: function () { return ["学校统考", "市级统考", "全国统考"]; },
  normalizeExamType: function (value) { return value || ""; },
  getIds: function () {
    return { region_id: "107", exam_level_id: "7", exam_type_id: "3",
      grade_id: "12", school_id: "sch_aafa985ced2332ae" };
  },
  bindFields: function () {},
};
const rules = { toggle: function () {}, syncFromMonth: function () {}, reset: function () {} };
global.window = {
  setTimeout: setTimeout, clearTimeout: clearTimeout, addEventListener: function () {},
  JzoEditorMetaFields: {
    create: function (deps) {
      // 与真实 ui_meta_fields.js 一样把卷名输入事件接到 onSourceEdited / onSourceBlur。
      nodes.epSrcName.addEventListener("input", deps.onSourceEdited);
      nodes.epSrcName.addEventListener("blur", deps.onSourceBlur);
      return fakeFields;
    },
  },
  JzoEditorMetaHist: {
    fieldRules: function () { return rules; },
    monthApplies: function () { return true; },
    isMockType: function () { return false; },
    semesterApplies: function () { return true; },
  },
};

vm.runInThisContext(fs.readFileSync(path.join(DIST, "ui_std_name.js"), "utf8"),
  { filename: "ui_std_name.js" });

const baseMeta = {
  source_name: "2024安徽合肥八中高三最后一卷数学试题及参考答案.pdf",
  display_name: "2024安徽合肥八中高三最后一卷数学试题",
  body: "合肥八中", school_id: "sch_aafa985ced2332ae",
  school_ids: ["sch_aafa985ced2332ae"],
  school_details: [{ id: "sch_aafa985ced2332ae", full_name: "合肥第八中学",
    short_name: "合肥八中", region: "合肥", province: "安徽", region_id: 107 }],
  region: "合肥", region_id: 107, exam_level: "学校统考", exam_level_id: 7,
  exam_type: "模拟考", exam_type_id: 3, grade: "高三", grade_id: 12, year: 2024,
};
const staleMeta = {
  source_name: baseMeta.source_name, display_name: baseMeta.display_name,
  body: "东北育才", school_id: "sch_fa94ffb398d", school_ids: ["sch_fa94ffb398d"],
  school_details: [{ id: "sch_fa94ffb398d", full_name: "东北育才学校",
    short_name: "东北育才", region: "沈阳", province: "辽宁", region_id: 41 }],
  region: "齐齐哈尔", region_id: 67, exam_level: "市级统考", exam_level_id: 5,
  exam_type: "模拟考", exam_type_id: 3, grade: "高三", grade_id: 12, year: 2024,
};
let batchListMeta = baseMeta;
const calls = [];
function hostCall(method, payload) {
  calls.push({ method: method, payload: JSON.parse(JSON.stringify(payload || {})) });
  if (method === "pending.batch_list") {
    return Promise.resolve({ batches: [{ batch_id: "B-220", source_name: baseMeta.source_name,
      meta: JSON.parse(JSON.stringify(batchListMeta)) }] });
  }
  if (method === "pending.set_meta") {
    const meta = JSON.parse(JSON.stringify(baseMeta));
    if (payload && payload.display_name) meta.display_name = payload.display_name;
    return Promise.resolve({ meta: meta, batch: { batch_id: "B-220", meta: meta },
      sync: { state: "done", synced: 2, patched: 0 } });
  }
  return Promise.resolve({});
}

const panel = {
  schools: [{ id: "sch_aafa985ced2332ae", full_name: "合肥第八中学", short_name: "合肥八中" }],
  schoolAdded: {}, schoolDropped: {},
};
const dom = {
  panelSrcNameEl: nodes.epSrcName,
  panelMetaYearEl: nodes.epMetaYear,
  panelMetaMonthEl: nodes.epMetaMonth,
  panelMetaMockRoundEl: nodes.epMetaMockRound,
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
function setMetaCalls() {
  return calls.filter(function (item) { return item.method === "pending.set_meta"; });
}
const tick = function () { return new Promise(function (resolve) { setImmediate(resolve); }); };

(async function () {
  const result = {};
  await std.loadBatchMeta("B-220", { silent: true });
  result.loaded = { body: values.body, region: values.region,
    exam_level: values.exam_level, school_id: fakeFields.getIds().school_id,
    name: nodes.epSrcName.value };
  const beforeIdentity = JSON.stringify({
    body: values.body, region: values.region, exam_level: values.exam_level,
    exam_type: values.exam_type, grade: values.grade, year: values.year,
  });
  const syncBeforeInput = syncCount;

  // 连续删改卷名（中间删字），保持选区在中间。
  doc.activeElement = nodes.epSrcName;
  nodes.epSrcName.value = "2024安徽合肥八中高三最后一卷数学";
  nodes.epSrcName.selectionStart = 6;
  nodes.epSrcName.selectionEnd = 6;
  nodes.epSrcName.fire("input", { target: nodes.epSrcName, isComposing: false });
  nodes.epSrcName.value = "2024安徽八中高三最后一卷数学";
  nodes.epSrcName.selectionStart = 6;
  nodes.epSrcName.selectionEnd = 6;
  nodes.epSrcName.fire("input", { target: nodes.epSrcName, isComposing: false });
  result.afterInput = {
    setMetaCalls: setMetaCalls().length,
    selection: [nodes.epSrcName.selectionStart, nodes.epSrcName.selectionEnd],
    identity: JSON.stringify({
      body: values.body, region: values.region, exam_level: values.exam_level,
      exam_type: values.exam_type, grade: values.grade, year: values.year,
    }),
    syncDelta: syncCount - syncBeforeInput,
  };

  // 编辑卷名期间收到旧/别的元数据回执：字段控件不许被重写。
  batchListMeta = staleMeta;
  await std.loadBatchMeta("B-220", { silent: true });
  result.afterStaleReceipt = {
    body: values.body, region: values.region, exam_level: values.exam_level,
    school_id: fakeFields.getIds().school_id,
    selection: [nodes.epSrcName.selectionStart, nodes.epSrcName.selectionEnd],
    name: nodes.epSrcName.value,
  };

  // 失焦保存卷名：只发 name_only + display_name。
  doc.activeElement = null;
  nodes.epSrcName.fire("blur");
  await tick(); await tick();
  result.savedPayload = setMetaCalls().length
    ? setMetaCalls()[setMetaCalls().length - 1].payload : null;
  result.afterSave = {
    body: values.body, region: values.region, exam_level: values.exam_level,
    exam_type: values.exam_type, grade: values.grade, year: values.year,
    identity: JSON.stringify({
      body: values.body, region: values.region, exam_level: values.exam_level,
      exam_type: values.exam_type, grade: values.grade, year: values.year,
    }),
  };

  // 没改卷名再次失焦：不再发 PATCH。
  const countBefore = setMetaCalls().length;
  nodes.epSrcName.fire("blur");
  await tick();
  result.blurWithoutChangeAddedCalls = setMetaCalls().length - countBefore;

  must(result.afterInput.setMetaCalls === 0, "输入卷名时不该自动 PATCH");
  must(result.afterInput.selection[0] === 6 && result.afterInput.selection[1] === 6,
    "删改卷名时选区/光标必须留在原位：" + JSON.stringify(result.afterInput.selection));
  must(result.afterInput.identity === beforeIdentity, "编辑卷名时字段不许跳");
  must(result.afterInput.syncDelta === 0, "编辑卷名时不该 syncFromMeta 重写字段");
  must(result.afterStaleReceipt.body === "合肥八中"
    && result.afterStaleReceipt.region === "合肥"
    && result.afterStaleReceipt.exam_level === "学校统考"
    && result.afterStaleReceipt.school_id === "sch_aafa985ced2332ae",
    "编辑卷名期间旧回执不许改字段：" + JSON.stringify(result.afterStaleReceipt));
  must(result.afterStaleReceipt.name === "2024安徽八中高三最后一卷数学",
    "编辑卷名期间旧回执不许刷回卷名");
  must(result.savedPayload && result.savedPayload.name_only === true,
    "保存卷名必须带 name_only=true：" + JSON.stringify(result.savedPayload));
  must(result.savedPayload.display_name === "2024安徽八中高三最后一卷数学",
    "display_name 必须是编辑后的卷名");
  ["year", "region", "grade", "body", "exam_level", "exam_type", "month",
   "mock_round", "semester", "region_id", "exam_level_id", "exam_type_id",
   "grade_id", "exam_org_id", "school_id"].forEach(function (key) {
    must(result.savedPayload[key] === "", "name_only 载荷不许夹带字段 " + key
      + "：" + JSON.stringify(result.savedPayload[key]));
  });
  must(Array.isArray(result.savedPayload.school_ids)
    && result.savedPayload.school_ids.length === 0,
    "name_only 载荷 school_ids 必须为空数组");
  must(JSON.stringify(result.savedPayload.cleared_fields) === "[]",
    "name_only 载荷不许夹带清空标记");
  must(result.afterSave.identity === beforeIdentity, "保存卷名后字段不许变");
  must(result.blurWithoutChangeAddedCalls === 0, "卷名没改时失焦不该发 PATCH");

  process.stdout.write("RESULT:" + JSON.stringify(result));
})().catch(function (error) {
  process.stderr.write("DRIVER_ERROR:" + String((error && error.stack) || error));
  process.exitCode = 1;
});
"""


class MetaNameEditStableTest(unittest.TestCase):
    def test_editing_name_never_moves_school_region_exam_level(self) -> None:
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
        self.assertTrue(result["savedPayload"]["name_only"])
        self.assertEqual(result["afterInput"]["setMetaCalls"], 0)


if __name__ == "__main__":
    unittest.main()
