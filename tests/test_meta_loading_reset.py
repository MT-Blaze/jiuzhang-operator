# -*- coding: utf-8 -*-
"""loadBatchMeta 的加载态复位回归（2026-12-07 现场事故）。

现象：``dist/ui_std_name.js`` 的 ``loadBatchMeta`` 有两条 ``return null`` 分支没复位
``panel.metaLoading``——「拿不到卡片」与「回执回来时已经换批」。任何一条踩中，
``metaLoading`` 就永远停在 true：``setMetaLoading`` 把公共元数据整段 ``hidden``，
``applyMetaSync`` / ``applyNameSync`` 的守卫又见它就一个字节都不发，而且全程不报错。

真实踩法（切到另一批）：A 批的 loadBatchMeta 已经在飞 → 面板已经凭 B 的卡片与 meta
切到 B（review 切批时预置好 panel.batchId=B 并 ``claimBatchMeta`` 认领；批次列表态自
2026-12-29 方案 B 起改为 ``resetBatchMeta`` 归零，不再认领任何批次）；在飞的 A 回执
回来时 ``panel.batchId`` 已是 B，早退且不复位，面板从此整段 hidden，B 的自动同步全部
静默停摆。

本模块用**真实插件 JS** 在 Node 里跑（不是读源码字符串），六条路径：

1. 拿不到卡片 → ``metaLoading`` 回 false、面板可见（``hidden`` 去掉、``aria-busy`` 摘掉）；
2. 回执回来已换批（列表选中那条路）→ ``metaLoading`` 回 false、面板可见，且 B 的
   meta / 卡片 / 认领态一个字节都没被 A 的旧响应污染（面板补画成 B 的值，不是 A 的），
   B 的自动同步当场发得出去；
3. 后一批的 loading 正在飞时旧响应先回 → 旧响应**不许**替新批复位（loading 仍是 true），
   新批自己的回执落地才放开——复位权只归点亮它的那次请求；
4. 对照组：正常落到这一批 → 复位后照常重画（年份真的写进输入框）；
5. 方案 B：列表态 resetBatchMeta 归零 → 卡片 / meta / 批次号 / 字段全空，加载态收干净，
   applyMetaSync / queueMetaSync 一个字节都不发；
6. 方案 B：loadBatchMeta 在飞时回到列表 resetBatchMeta → 晚到的旧响应不许回灌旧批。

**反证**（人工做过一次，见回传单）：把 ``try/finally`` 里的 ``endMetaLoading`` 摘掉，
第 1、2 条当场变红（``metaLoading=True``、``hidden=True``），第 3、4 条仍绿——
说明红的是被钉住的那两条分支，不是整套垫片。

运行：``.venv/Scripts/python.exe -m unittest tests.test_meta_loading_reset``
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

// ---------- 最小 DOM 垫片：只做 ui_std_name 实际用到的那几个 API ----------
function makeEl(tag) {
  const el = {
    tagName: String(tag || "div").toUpperCase(),
    id: "", className: "", textContent: "", value: "", hidden: false,
    style: {}, attrs: {}, _classes: {}, scrollHeight: 0,
    setAttribute: function (name, value) { el.attrs[name] = String(value); },
    getAttribute: function (name) {
      return Object.prototype.hasOwnProperty.call(el.attrs, name) ? el.attrs[name] : "";
    },
    removeAttribute: function (name) { delete el.attrs[name]; },
    addEventListener: function () {},
    removeEventListener: function () {},
    contains: function (node) { return node === el; },
    getClientRects: function () { return []; },
    getBoundingClientRect: function () {
      return { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 };
    },
  };
  el.classList = {
    add: function (name) { el._classes[name] = true; },
    remove: function (name) { delete el._classes[name]; },
    contains: function (name) { return Boolean(el._classes[name]); },
    toggle: function (name) {
      if (el._classes[name]) delete el._classes[name]; else el._classes[name] = true;
    },
  };
  return el;
}

function boot() {
  const nodes = {
    epMetaSec: makeEl("section"),
    epSrcName: makeEl("textarea"),
    epMetaYear: makeEl("input"),
    epMetaMonth: makeEl("input"),
    epMetaMockRound: makeEl("input"),
    epMetaExamLevel: makeEl("input"),
    epMetaConfirmNote: makeEl("div"),
    epMetaFillNote: makeEl("div"),
    epSemesterField: makeEl("label"),
    epMonthField: makeEl("label"),
    epMockRoundField: makeEl("label"),
  };
  const doc = {
    activeElement: null,
    body: makeEl("body"),
    getElementById: function (id) { return nodes[id] || null; },
    createElement: makeEl,
  };
  global.document = doc;

  const state = { values: { exam_level: "高考", exam_type: "模考" }, calls: [], waiters: [] };

  function take(method) {
    for (let index = 0; index < state.waiters.length; index += 1) {
      if (state.waiters[index].method === method) {
        const waiter = state.waiters[index];
        state.waiters.splice(index, 1);
        return waiter;
      }
    }
    throw new Error("没有在飞的 " + method + " 请求（在飞："
      + state.waiters.map(function (item) { return item.method; }).join(",") + "）");
  }

  function maybeTake(method) {
    for (let index = 0; index < state.waiters.length; index += 1) {
      if (state.waiters[index].method === method) return take(method);
    }
    return null;
  }

  function hostCall(method, payload) {
    state.calls.push({ method: method, payload: payload });
    return new Promise(function (resolve, reject) {
      state.waiters.push({ method: method, payload: payload, resolve: resolve, reject: reject });
    });
  }

  const fields = {
    getValue: function (name) { return state.values[name] == null ? "" : state.values[name]; },
    setValue: function (name, value) { state.values[name] = value; },
    showError: function () {},
    clearError: function () {},
    refresh: function () {},
    syncFromMeta: function () {},
    applyExamLevelCascade: function () {},
    applyGlobalsFallback: function () {},
    renderBodyRegion: function () {},
    syncAcademicYear: function () {},
    reset: function () {},
    levelNames: function () { return ["高考", "模考"]; },
    normalizeExamType: function (value) { return value || ""; },
    getIds: function () { return {}; },
    bindFields: function () {},
  };
  const rules = { toggle: function () {}, syncFromMonth: function () {}, reset: function () {} };

  global.window = {
    setTimeout: setTimeout,
    clearTimeout: clearTimeout,
    addEventListener: function () {},
    JzoEditorMetaFields: { create: function () { return fields; } },
    JzoEditorMetaHist: {
      fieldRules: function () { return rules; },
      monthApplies: function () { return true; },
      isMockType: function () { return false; },
      semesterApplies: function () { return true; },
    },
  };

  vm.runInThisContext(
    fs.readFileSync(path.join(DIST, "ui_std_name.js"), "utf8"),
    { filename: "ui_std_name.js" });

  const panel = { schools: [], schoolAdded: {}, schoolDropped: {} };
  const dom = {
    panelSrcNameEl: nodes.epSrcName,
    panelMetaYearEl: nodes.epMetaYear,
    panelMetaMonthEl: nodes.epMetaMonth,
    panelMetaMockRoundEl: nodes.epMetaMockRound,
    panelMetaExamLevelEl: nodes.epMetaExamLevel,
    panelMetaConfirmNoteEl: nodes.epMetaConfirmNote,
    panelMetaFillNoteEl: nodes.epMetaFillNote,
    panelMetaSecEl: nodes.epMetaSec,
    panelSemesterFieldEl: nodes.epSemesterField,
    panelMonthFieldEl: nodes.epMonthField,
    panelMockRoundFieldEl: nodes.epMockRoundField,
  };
  const std = global.window.JzoEditorStdName.create({
    coreState: { panel: panel },
    dom: dom,
    dockWarn: function () {},
    errorDetail: function () { return ""; },
    hostCall: hostCall,
    panelSay: function () {},
    refreshBatches: function () {},
    renderFoldSummary: function () {},
  });
  return { std: std, panel: panel, nodes: nodes, state: state, take: take, maybeTake: maybeTake };
}

function panelState(ctx) {
  const node = ctx.nodes.epMetaSec;
  return {
    metaLoading: ctx.panel.metaLoading,
    hidden: node.hidden,
    ariaBusy: node.getAttribute("aria-busy"),
    dataLoading: node.getAttribute("data-loading"),
    metaHiddenBefore: ctx.panel.metaHiddenBefore == null ? null : ctx.panel.metaHiddenBefore,
  };
}

// ---- 1. 拿不到卡片：必须复位，面板必须可见 ----
async function noCard() {
  const ctx = boot();
  const pending = ctx.std.loadBatchMeta("B-002");
  const during = panelState(ctx);
  must(during.metaLoading === true, "loadBatchMeta 在飞时应当是加载态");
  must(during.hidden === true, "加载态下面板应当整段 hidden");
  // 列表里没有这一批（被别的客户端删了 / 回执里没有它）。
  ctx.take("pending.batch_list").resolve({
    batches: [{ batch_id: "B-001", meta: { display_name: "别的卷" } }],
  });
  const card = await pending;
  return {
    during: during,
    after: panelState(ctx),
    card: card,
    batchMeta: ctx.panel.batchMeta || {},
    yearValue: ctx.nodes.epMetaYear.value,
  };
}

// ---- 2. 回执回来时已经换批（列表选中那条路）：复位且不污染新批 ----
async function switched() {
  const ctx = boot();
  const pending = ctx.std.loadBatchMeta("B-001");
  // 等 A 的回执时，面板已经切到 B（review 切批）：预置 B 的卡片与 meta 再认领。
  ctx.panel.batchId = "B-002";
  ctx.panel.batchCard = { batch_id: "B-002", meta: { display_name: "B 卷", year: 2023 } };
  ctx.panel.batchMeta = { display_name: "B 卷", year: 2023 };
  ctx.panel.schoolBatchId = "B-002";
  const claimed = ctx.std.claimBatchMeta("B-002");
  // A 的旧回执这时候才回来。
  ctx.take("pending.batch_list").resolve({
    batches: [{ batch_id: "B-001", meta: { display_name: "A 卷", region_id: 44 } }],
  });
  const card = await pending;
  const after = {
    state: panelState(ctx),
    card: card,
    claimed: claimed,
    batchMeta: ctx.panel.batchMeta,
    batchCard: ctx.panel.batchCard,
    yearValue: ctx.nodes.epMetaYear.value,
    nameValue: ctx.nodes.epSrcName.value,
    schools: ctx.panel.schools.length,
  };
  // 新批的自动同步必须当场发得出去（没被旧响应的 loading 卡死）。
  const sync = ctx.std.applyMetaSync({ silent: true });
  const waiter = ctx.maybeTake("pending.set_meta");
  const sentBatch = waiter ? String((waiter.payload && waiter.payload.batch_id) || "") : "";
  if (waiter) waiter.resolve({ meta: ctx.panel.batchMeta, batch: ctx.panel.batchCard, synced: 2 });
  const result = await sync;
  after.sentBatch = sentBatch;
  after.synced = Number(result && result.synced);
  after.metaAfterSync = ctx.panel.batchMeta;
  return after;
}

// ---- 3. 后一批还在等：旧响应不许替新批复位 ----
async function newerInFlight() {
  const ctx = boot();
  const pendingA = ctx.std.loadBatchMeta("B-001");
  const pendingB = ctx.std.loadBatchMeta("B-002");
  const both = panelState(ctx);
  ctx.take("pending.batch_list").resolve({
    batches: [{ batch_id: "B-001", meta: { display_name: "A 卷" } }],
  });
  await pendingA;
  const stale = panelState(ctx);
  const staleMeta = ctx.panel.batchMeta || {};
  ctx.take("pending.batch_list").resolve({
    batches: [{ batch_id: "B-002", meta: { display_name: "B 卷", year: 2025 } }],
  });
  const cardB = await pendingB;
  return {
    both: both,
    stale: stale,
    staleMeta: staleMeta,
    after: panelState(ctx),
    cardB: Boolean(cardB),
    batchMeta: ctx.panel.batchMeta || {},
    batchCard: ctx.panel.batchCard || {},
    yearValue: ctx.nodes.epMetaYear.value,
  };
}

// ---- 4. 对照组：正常落到这一批 ----
async function normal() {
  const ctx = boot();
  const pending = ctx.std.loadBatchMeta("B-002");
  const during = panelState(ctx);
  ctx.take("pending.batch_list").resolve({
    batches: [{ batch_id: "B-002", meta: { display_name: "B 卷", year: 2024 } }],
  });
  const card = await pending;
  return {
    during: during,
    after: panelState(ctx),
    card: Boolean(card),
    batchMeta: ctx.panel.batchMeta || {},
    yearValue: ctx.nodes.epMetaYear.value,
    nameValue: ctx.nodes.epSrcName.value,
  };
}

// ---- 5. 方案 B：列表态归零，字段全空且不再自动同步 ----
async function listReset() {
  const ctx = boot();
  const pending = ctx.std.loadBatchMeta("B-001");
  ctx.take("pending.batch_list").resolve({
    batches: [{ batch_id: "B-001", meta: { display_name: "A 卷", year: 2024, region_id: 66 } }],
  });
  await pending;
  const loaded = {
    batchId: ctx.panel.batchId,
    nameValue: ctx.nodes.epSrcName.value,
    yearValue: ctx.nodes.epMetaYear.value,
  };
  ctx.std.resetBatchMeta();
  const reset = {
    batchId: ctx.panel.batchId,
    batchCard: ctx.panel.batchCard,
    batchMeta: ctx.panel.batchMeta,
    schools: ctx.panel.schools.length,
    yearValue: ctx.nodes.epMetaYear.value,
    nameValue: ctx.nodes.epSrcName.value,
    state: panelState(ctx),
  };
  ctx.state.calls.length = 0;
  const silentSync = ctx.std.applyMetaSync({ silent: true });
  const loudSync = ctx.std.applyMetaSync({ silent: false });
  ctx.std.queueMetaSync();
  await new Promise(function (resolve) { setTimeout(resolve, 500); });
  await Promise.all([silentSync, loudSync]);
  return {
    loaded: loaded,
    reset: reset,
    callsAfter: ctx.state.calls.map(function (call) { return call.method; }),
    waiters: ctx.state.waiters.map(function (waiter) { return waiter.method; }),
  };
}

// ---- 6. 方案 B：加载在飞时回到列表，旧响应不许回灌 ----
async function listResetLate() {
  const ctx = boot();
  const pending = ctx.std.loadBatchMeta("B-001");
  const during = panelState(ctx);
  ctx.std.resetBatchMeta();
  const afterReset = {
    batchId: ctx.panel.batchId,
    yearValue: ctx.nodes.epMetaYear.value,
    state: panelState(ctx),
  };
  ctx.take("pending.batch_list").resolve({
    batches: [{ batch_id: "B-001", meta: { display_name: "A 卷", year: 2024, region_id: 66 } }],
  });
  const card = await pending;
  return {
    during: during,
    afterReset: afterReset,
    card: card,
    after: {
      batchId: ctx.panel.batchId,
      batchCard: ctx.panel.batchCard,
      batchMeta: ctx.panel.batchMeta,
      schools: ctx.panel.schools.length,
      yearValue: ctx.nodes.epMetaYear.value,
      nameValue: ctx.nodes.epSrcName.value,
      state: panelState(ctx),
    },
    calls: ctx.state.calls.map(function (call) { return call.method; }),
  };
}

const scenarios = { noCard: noCard, switched: switched, newerInFlight: newerInFlight, normal: normal, listReset: listReset, listResetLate: listResetLate };
const run = scenarios[SCENARIO];
if (!run) {
  process.stderr.write("DRIVER_ERROR:未知场景 " + SCENARIO + "\n");
  process.exitCode = 1;
} else {
  run().then(function (result) {
    process.stdout.write("RESULT:" + JSON.stringify(result));
  }).catch(function (error) {
    process.stderr.write("DRIVER_ERROR:" + String((error && error.stack) || error) + "\n");
    process.exitCode = 1;
  });
}
"""


class MetaLoadingResetTest(unittest.TestCase):
    """四条路径都跑真实插件 JS；没有 node 就跳过并说明，不假装通过。"""

    @unittest.skipUnless(NODE, "本机没有 node：跑不了真实插件 JS")
    def test_load_batch_meta_resets_loading_when_card_is_missing(self) -> None:
        result = self._run("noCard")
        during = result["during"]
        self.assertTrue(during["metaLoading"], "请求在飞时应当处于加载态")
        self.assertTrue(during["hidden"], "加载态下面板应当整段 hidden（复现前置条件）")
        after = result["after"]
        self.assertIsNone(result["card"], "拿不到卡片时返回值仍是 null")
        self.assertFalse(after["metaLoading"], "拿不到卡片也必须把 metaLoading 复位，否则永远卡死")
        self.assertFalse(after["hidden"], "复位后面板必须重新可见")
        self.assertEqual(after["ariaBusy"], "", "aria-busy 要跟着摘掉")
        self.assertEqual(after["dataLoading"], "", "data-loading 要跟着摘掉")
        self.assertIsNone(after["metaHiddenBefore"], "metaHiddenBefore 要清干净，别把下一批的初始态带歪")
        self.assertEqual(result["batchMeta"], {}, "没有卡片就一个字段都不许写进面板")

    @unittest.skipUnless(NODE, "本机没有 node：跑不了真实插件 JS")
    def test_load_batch_meta_resets_loading_when_batch_switched(self) -> None:
        result = self._run("switched")
        self.assertTrue(result["claimed"], "切到 B 之后 claimBatchMeta(B) 应当成功")
        self.assertIsNone(result["card"], "已换批的旧回执丢弃，返回值仍是 null")
        state = result["state"]
        self.assertFalse(state["metaLoading"], "已换批也必须复位，否则 B 的自动同步全停摆")
        self.assertFalse(state["hidden"], "复位后面板必须重新可见")
        self.assertEqual(state["ariaBusy"], "")
        self.assertEqual(state["dataLoading"], "")
        # 旧响应不许污染新批：卡片 / meta / 认领态都还是 B 的。
        self.assertEqual(result["batchCard"]["batch_id"], "B-002", "旧响应不许改面板上的批次卡片")
        self.assertEqual(result["batchMeta"]["display_name"], "B 卷", "旧响应的 A 卷不许盖到 B 上")
        self.assertNotIn("region_id", result["batchMeta"], "上一批的字段一个都不许跟过来")
        self.assertEqual(result["yearValue"], "2023", "复位后要补画新批的值：输入框里不许留上一批的年")
        self.assertEqual(result["nameValue"], "B 卷", "卷名补画成 B 的")
        self.assertEqual(result["schools"], 0, "补画走的是新批的 meta，学校名单按 B 重算")
        self.assertEqual(result["sentBatch"], "B-002", "复位后 B 的自动同步必须真的发得出去")
        self.assertEqual(result["synced"], 2, "同步回执照常结算")
        self.assertEqual(result["metaAfterSync"]["display_name"], "B 卷", "同步后 B 的卷名不变")

    @unittest.skipUnless(NODE, "本机没有 node：跑不了真实插件 JS")
    def test_late_response_does_not_clear_a_newer_loading(self) -> None:
        result = self._run("newerInFlight")
        self.assertTrue(result["both"]["metaLoading"], "两批都在飞时处于加载态")
        self.assertTrue(result["stale"]["metaLoading"], "旧响应不许替后一批复位加载态")
        self.assertTrue(result["stale"]["hidden"], "后一批还在等：面板不许提前放开")
        self.assertEqual(result["staleMeta"], {}, "旧响应不许把 A 的 meta 写进面板")
        after = result["after"]
        self.assertFalse(after["metaLoading"], "后一批自己的回执落地才复位")
        self.assertFalse(after["hidden"], "B 落地后面板可见")
        self.assertEqual(result["batchMeta"]["display_name"], "B 卷")
        self.assertEqual(result["batchCard"]["batch_id"], "B-002")
        self.assertEqual(result["yearValue"], "2025", "B 的值真的画上去了")

    @unittest.skipUnless(NODE, "本机没有 node：跑不了真实插件 JS")
    def test_normal_load_still_renders_after_reset(self) -> None:
        result = self._run("normal")
        self.assertTrue(result["during"]["metaLoading"], "请求在飞时应当是加载态")
        self.assertTrue(result["during"]["hidden"], "加载态下面板应当整段 hidden")
        after = result["after"]
        self.assertFalse(after["metaLoading"])
        self.assertFalse(after["hidden"])
        self.assertTrue(result["card"], "拿到卡片时照旧返回卡片")
        self.assertEqual(result["batchMeta"]["display_name"], "B 卷")
        self.assertEqual(result["yearValue"], "2024", "复位必须先于重画：年份要真的落进输入框")
        self.assertEqual(result["nameValue"], "B 卷", "卷名照旧从 meta 画出来")

    @unittest.skipUnless(NODE, "本机没有 node：跑不了真实插件 JS")
    def test_list_reset_empties_fields_and_stops_auto_sync(self) -> None:
        result = self._run("listReset")
        self.assertEqual(result["loaded"]["batchId"], "B-001", "前置：先真的进过一批")
        self.assertEqual(result["loaded"]["yearValue"], "2024", "前置：面板上确实摆着旧批的值")
        reset = result["reset"]
        self.assertEqual(reset["batchId"], "", "列表态不许认领任何批次")
        self.assertIsNone(reset["batchCard"], "列表态不许残留旧批次卡片")
        self.assertEqual(reset["batchMeta"], {}, "列表态 meta 必须为空")
        self.assertEqual(reset["schools"], 0, "列表态学校名单必须清空")
        self.assertEqual(reset["yearValue"], "", "年份输入框必须清空")
        self.assertEqual(reset["nameValue"], "", "卷名输入框必须清空")
        state = reset["state"]
        self.assertFalse(state["metaLoading"], "列表态不许卡在加载态")
        self.assertFalse(state["hidden"], "列表态面板必须可见（显示为空，不是整块藏掉）")
        self.assertEqual(state["ariaBusy"], "")
        self.assertEqual(state["dataLoading"], "")
        self.assertEqual(result["callsAfter"], [], "列表空态下自动同步 / 改名不许发任何请求")
        self.assertEqual(result["waiters"], [], "不许留下 pending.set_meta 在飞")

    @unittest.skipUnless(NODE, "本机没有 node：跑不了真实插件 JS")
    def test_list_reset_discards_a_late_batch_response(self) -> None:
        result = self._run("listResetLate")
        self.assertTrue(result["during"]["metaLoading"], "前置：A 的加载确实在飞")
        self.assertEqual(result["afterReset"]["batchId"], "", "回到列表立刻归零")
        self.assertFalse(result["afterReset"]["state"]["metaLoading"], "归零时加载态必须收干净")
        after = result["after"]
        self.assertEqual(result["card"], None, "回到列表后旧卡片响应一律丢弃")
        self.assertEqual(after["batchId"], "", "旧响应不许把批号认领回来")
        self.assertIsNone(after["batchCard"], "旧响应不许把卡片摆回面板")
        self.assertEqual(after["batchMeta"], {}, "旧响应不许把 meta 灌回列表")
        self.assertEqual(after["schools"], 0)
        self.assertEqual(after["yearValue"], "", "列表态年份必须保持为空")
        self.assertEqual(after["nameValue"], "", "列表态卷名必须保持为空")
        self.assertFalse(after["state"]["metaLoading"])
        self.assertFalse(after["state"]["hidden"])
        self.assertEqual(result["calls"], ["pending.batch_list"], "旧响应之后也不许补发同步")

    def _run(self, scenario: str) -> dict:
        if not DIST.is_dir():
            self.fail("找不到插件 dist 目录：" + str(DIST))
        with tempfile.TemporaryDirectory() as work:
            driver = Path(work) / "meta_loading_driver.js"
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
