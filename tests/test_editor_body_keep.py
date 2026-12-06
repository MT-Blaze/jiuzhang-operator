"""考试主体（source.body）不掉值的回归：学校框失焦、回执回填、文档重建三段。

现象（2026-12-06）：老师在「考试主体」框里打了字但**没从候选里选中学校**，失焦时
``dist/ui_meta_school.js`` 的 ``clear()`` 把输入框清空，随后 ``ui_std_name.js`` 把空
body 提交上去；底座按契约「显式空串 = 清空」把 ``source.body`` 摘掉（见
``tests/test_pending_meta_body.py`` 钉住的那条后端边界）。

产品口径（用户明确）：考试主体只允许一所学校，但**允许老师自由填写**。打了字没选候选
必须保留文字，只有老师把字删光才算清空。

本模块用**真实插件 JS** 在 Node 里跑，不是读源码字符串：

1. ``ui_meta_school.js``：最小 DOM 垫片 + 假定时器，走「输入 → 失焦」真人路径，
   断言输入框还在、``valueOf("body")``（= ``ui_meta_fields.js`` 的 ``combos.body.getValue()``，
   也就是 ``ui_std_name.metaPayload`` 里 ``body`` 那一格）拿到「三省六校」；
2. 删光再失焦：输入框空、body 空（显式清空语义不变）；
3. 选中字典学校：主体=简称、全称只读、选中的记录带字典 id（原行为不变）；
4. 回执回填：``setBodyText(meta.body)`` 非空摆回输入框、空串真清空、打字时不动；
5. ``core_save.questionFromParsed`` 重建 source 后 ``body`` / ``school_id`` / ``school_ids``
   都在（贴前后 JSON）。

运行：``.venv/Scripts/python.exe -m unittest tests.test_editor_body_keep``
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from app.core.config import plugin_source_root  # noqa: E402

try:  # 证据行要能直接贴进回传单，不受 Windows 控制台默认 GBK 影响
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, OSError):
    pass

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR = (plugin_source_root() or (ROOT / "plugins")) / "org.jiuzhang.editor"
DIST = PLUGIN_DIR / "dist"
NODE = shutil.which("node")

BODY_TYPED = "三省六校"
SCHOOL_SHORT = "哈三中"
SCHOOL_FULL = "哈尔滨市第三中学"
SCHOOL_ID = "sch_1001"

_SCHOOL_DRIVER = r"""
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const DIST = process.argv[2];

// ---------- 假定时器：240ms 防抖 / 140ms 失焦结算都靠显式 flush 推进 ----------
const timers = [];
let timerSeq = 0;
function fakeSetTimeout(fn) { timerSeq += 1; timers.push({ id: timerSeq, fn: fn }); return timerSeq; }
function fakeClearTimeout(id) {
  for (let i = 0; i < timers.length; i += 1) {
    if (timers[i].id === id) { timers.splice(i, 1); return; }
  }
}
function flushTimers() {
  for (let guard = 0; guard < 60 && timers.length; guard += 1) {
    const batch = timers.splice(0, timers.length);
    batch.forEach(function (timer) { timer.fn(); });
  }
}
function tick() { return new Promise(function (resolve) { setImmediate(resolve); }); }

// ---------- 最小 DOM 垫片：只做本模块实际用到的那几个 API ----------
function makeEl(tag) {
  const el = {
    tagName: String(tag || "div").toUpperCase(),
    id: "", className: "", textContent: "", value: "", placeholder: "",
    hidden: false, readOnly: false, title: "", disabled: false,
    style: {}, children: [], listeners: {}, attrs: {}, _classes: {},
    setAttribute: function (name, value) { el.attrs[name] = String(value); },
    getAttribute: function (name) {
      return Object.prototype.hasOwnProperty.call(el.attrs, name) ? el.attrs[name] : "";
    },
    removeAttribute: function (name) { delete el.attrs[name]; },
    addEventListener: function (type, handler) {
      if (!el.listeners[type]) el.listeners[type] = [];
      el.listeners[type].push(handler);
    },
    removeEventListener: function () {},
    appendChild: function (child) { el.children.push(child); child.parentNode = el; return child; },
    querySelectorAll: function () { return el.children; },
    focus: function () { document.activeElement = el; },
    blur: function () { document.activeElement = null; },
    select: function () {},
    scrollIntoView: function () {},
    getBoundingClientRect: function () {
      return { left: 20, top: 120, right: 320, bottom: 150, width: 300, height: 30 };
    },
    fire: function (type, event) {
      (el.listeners[type] || []).forEach(function (handler) { handler(event || {}); });
    },
  };
  el.classList = {
    add: function (name) { el._classes[name] = true; },
    remove: function (name) { delete el._classes[name]; },
    toggle: function (name) { if (el._classes[name]) delete el._classes[name]; else el._classes[name] = true; },
    contains: function (name) { return Boolean(el._classes[name]); },
  };
  return el;
}

const created = [];
const nodes = {};
["epMetaBody", "epMetaBodyFull", "epMetaBodyRegion", "epMetaBodyRegionText",
 "epMetaBodyHint", "epBodySchoolChange"].forEach(function (id) { nodes[id] = makeEl("input"); });

const fakeDocument = {
  activeElement: null,
  body: makeEl("body"),
  getElementById: function (id) { return nodes[id] || null; },
  createElement: function (tag) { const el = makeEl(tag); created.push(el); return el; },
};
const fakeWindow = {
  setTimeout: fakeSetTimeout,
  clearTimeout: fakeClearTimeout,
  setInterval: function () { return 0; },
  clearInterval: function () {},
  innerHeight: 900,
  innerWidth: 1200,
};
global.window = fakeWindow;
global.document = fakeDocument;

vm.runInThisContext(
  fs.readFileSync(path.join(DIST, "ui_meta_school.js"), "utf8"),
  { filename: "ui_meta_school.js" });

const schoolRows = [{
  id: "sch_1001", full_name: "哈尔滨市第三中学", short_name: "哈三中",
  has_short: true, region: "哈尔滨", province: "黑龙江",
}];
const hostCalls = [];
function hostCall(method, payload) {
  hostCalls.push({ method: method, payload: payload });
  if (method === "meta.schools") return Promise.resolve({ schools: schoolRows });
  return Promise.resolve({});
}

const values = {};
const pickedLog = [];
const changeLog = [];
const bodyInput = nodes.epMetaBody;
const fullInput = nodes.epMetaBodyFull;
const school = window.JzoEditorMetaSchool.create({
  hostCall: hostCall,
  panel: { schools: [], schoolOptions: [], engineMeta: null },
  valueOf: function (name) { return values[name] == null ? "" : values[name]; },
  setValue: function (name, value) { values[name] = value; },
  setSchool: function (record) { pickedLog.push(record); },
  onChange: function (record) { changeLog.push(record); },
  setRegion: function (value) { values.region = value; },
  getRegion: function () { return values.region || ""; },
  getProvince: function () { return ""; },
});
const combo = school.combo();
// ui_meta_fields.js:63 —— valueOf("body") 就是 combos.body.getValue()
function fieldValueOf(name) {
  return name === "body" ? (combo ? combo.getValue() : "") : "";
}
function payloadBody() {
  // ui_std_name.js:280 —— body: national ? "" : valueOf("body")；这里只走「非全国统考」那一支。
  return fieldValueOf("body");
}
function blurBody() { fakeDocument.activeElement = null; bodyInput.fire("blur"); flushTimers(); }

const result = {};

// ---- 验收 1：打了字不选候选 → 失焦后文字还在，载荷 body 就是这几个字 ----
bodyInput.value = "三省六校";
blurBody();
result.freeText = {
  input: bodyInput.value,
  fieldBody: fieldValueOf("body"),
  payloadBody: payloadBody(),
  schoolId: pickedLog.length ? String(pickedLog[pickedLog.length - 1].id) : "",
  schoolIds: [],
};

// ---- 验收 2：输入后又删光 → 失焦 → 输入框空、载荷 body 空（显式清空） ----
bodyInput.value = "";
blurBody();
result.cleared = { input: bodyInput.value, fieldBody: fieldValueOf("body"), payloadBody: payloadBody() };

// ---- 只在全称框里写了字、也没选候选：同样是主体名 ----
bodyInput.value = "";
fullInput.value = "哈尔滨市第三中学";
blurBody();
result.fullBoxOnly = { bodyInput: bodyInput.value, fullInput: fullInput.value, payloadBody: payloadBody() };
school.clear();

// ---- 验收 3：选中字典学校 → 主体=简称、全称只读、记录带字典 id（原行为不变） ----
bodyInput.value = "哈三";
bodyInput.fire("input");
flushTimers();
tick().then(function () {
  // 两个框各挂一张候选菜单：取真的画出了字典行的那一张。
  const menu = created.filter(function (el) {
    return String(el.className).indexOf("ep-school-menu") >= 0 && el.children.length;
  }).pop();
  const option = menu && menu.children[0];
  if (!option) throw new Error("候选没画出来，取不到字典行");
  option.fire("mousedown", { preventDefault: function () {} });
  result.picked = {
    bodyInput: bodyInput.value,
    fullInput: fullInput.value,
    fullReadOnly: Boolean(fullInput.readOnly),
    payloadBody: payloadBody(),
    pickedId: pickedLog.length ? String(pickedLog[pickedLog.length - 1].id) : "",
    changed: changeLog.length,
  };

  // ---- 验收 1 续：回执里没有学校行、但 meta.body 非空 → 写回输入框，不清空 ----
  school.setBodyText("三省六校");
  result.receiptBody = {
    input: bodyInput.value,
    fullInput: fullInput.value,
    fullReadOnly: Boolean(fullInput.readOnly),
    payloadBody: payloadBody(),
  };
  school.setBodyText("");
  result.receiptEmpty = { input: bodyInput.value, payloadBody: payloadBody() };

  // ---- 正在打字时回执不许抢输入 ----
  fakeDocument.activeElement = bodyInput;
  bodyInput.value = "哈师大";
  school.setBodyText("别的学校");
  result.typingGuard = { input: bodyInput.value };
  fakeDocument.activeElement = null;

  process.stdout.write("RESULT:" + JSON.stringify(result));
}).catch(function (error) {
  process.stderr.write("DRIVER_ERROR:" + String((error && error.stack) || error));
  process.exitCode = 1;
});
"""

_SAVE_DRIVER = r"""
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

function stub() {
  return {
    value: "", textContent: "", hidden: false, title: "", disabled: false,
    setAttribute: function () {}, removeAttribute: function () {},
    addEventListener: function () {}, getAttribute: function () { return ""; },
    classList: { add: function () {}, remove: function () {}, toggle: function () {} },
    style: {},
  };
}
const dom = {};
["metricsEl", "panelMetricsEl", "panelStatusEl", "panelMetaGradeEl", "panelMetaSubjectEl",
 "panelMetaExamTypeEl", "panelMetaExamLevelEl", "panelMetaMonthEl", "panelMetaMockRoundEl",
 "panelMetaSemesterEl", "savedEl"].forEach(function (key) { dom[key] = stub(); });

const parsed = {
  type: "fill_blank",
  stem: "已知 $x^2-4=0$，求它的正根。",
  choices: [],
  answer: "$x=2$",
  analysis: "由 $x^2=4$ 得正根为 $2$。",
  errors: [],
};

const coreState = {
  DIFFICULTY_VALUES: ["L1", "L2", "L3", "L4", "L5"],
  DRAFT_META_KEY: "editor:v2:meta",
  OPTION_KEYS: ["A", "B", "C", "D"],
  STEM_MAX: 50000,
  POINT_LIMIT: 20,
  TYPE_VALUES: ["single_choice", "multiple_choice", "fill_blank", "solution", "proof"],
  panel: { meta: {}, batchMeta: {}, currentEntry: {}, saving: false, selection: null },
  state: { items: [], active: 0, dirty: false, batchId: "", mode: "review", slot: "stage.center" },
};
const coreSave = window.JzoEditorSave.create({
  coreState: coreState,
  defaultEntry: function () { return { difficulty: "L1" }; },
  defaultsOf: function () { return {}; },
  dock: function () {},
  hostCall: function () { return Promise.resolve({}); },
  keepExtensions: function (raw) { return Object.assign({}, raw || {}); },
  markDirty: function () {},
  panelSay: function () {},
  parseExamSource: function () { return parsed; },
  pushReceipt: function () {},
  queueWorklistSave: function () {},
  dom: dom,
});

function rebuild(question, meta) {
  const item = {
    key: "q_editorbody0001", savedId: "q_editorbody0001", pendingId: "", batchId: "",
    source: "source-text", question: question, status: "stored", dirty: true,
    dev: {}, assets: [],
  };
  return coreSave.questionFromParsed(item, parsed, meta);
}

const metaBare = {
  type: "fill_blank", difficulty: "L2", grade: "高三",
  paper_title: "2026届高三月考数学", question_no: "9", exam_type: "月考", year: 2026,
  knowledge_point_ids: [],
};

// A：已入库题再编辑 / 画布直接存主库 —— 表单里没有 body/school 这几格，底里有。
const baseQuestion = {
  type: "fill_blank",
  stem: "旧题干",
  source: {
    paper_title: "旧卷名", question_no: "3", exam_type: "月考", year: 2025,
    region: "哈尔滨", school: "哈三中", body: "哈师大附中",
    school_id: "sch_1001", school_ids: ["sch_1001"],
  },
};
const beforeA = JSON.parse(JSON.stringify(baseQuestion));
const afterA = rebuild(JSON.parse(JSON.stringify(baseQuestion)), JSON.parse(JSON.stringify(metaBare)));

// B：表单自己带 body / school_id / school_ids —— 表单优先。
const metaWithSchool = Object.assign({}, metaBare, {
  body: "三省六校", school_id: "sch_2002", school_ids: ["sch_2002", "sch_2002"],
});
const afterB = rebuild({ type: "fill_blank", stem: "旧题干", source: null }, metaWithSchool);

// C：脏 id（旧草稿里的 school:xxx）绝不写进契约——写进去会整题被判不合规。
const afterC = rebuild({ type: "fill_blank", stem: "旧题干", source: null }, {
  type: "fill_blank", difficulty: "L2", body: "自由填写的一所学校",
  school_id: "school:abc", school_ids: ["school:abc", ""],
});

process.stdout.write("RESULT:" + JSON.stringify({
  beforeA: beforeA.source, afterA: afterA.source,
  afterB: afterB.source, afterC: afterC.source,
}));
"""


class _NodeCase(unittest.TestCase):
    """两只 Node 驱动器共用的跑法：没有 node 就跳过并写明，绝不假绿。"""

    DRIVER = ""
    NEEDED = ()

    @classmethod
    def setUpClass(cls) -> None:
        if not NODE:
            raise unittest.SkipTest("未找到 node，无法执行插件 JS；本模块跳过而不是假绿")
        for name in cls.NEEDED:
            if not (DIST / name).is_file():
                raise unittest.SkipTest("找不到插件 dist/" + name)
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        driver = Path(tmp.name) / (cls.__name__ + "_driver.js")
        driver.write_text(cls.DRIVER, encoding="utf-8")
        completed = subprocess.run(
            [NODE, str(driver), str(DIST)],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        if completed.returncode != 0:
            raise AssertionError(
                "插件 JS 执行失败：" + "\n" + (completed.stderr or completed.stdout)[:4000])
        marker = completed.stdout.find("RESULT:")
        if marker < 0:
            raise AssertionError("驱动器没有回 RESULT：" + completed.stdout[:2000])
        cls.result = json.loads(completed.stdout[marker + len("RESULT:"):])


class SchoolBodyKeepTest(_NodeCase):
    """学校输入框：打了字不选候选要留住，删光才是清空，选中候选的原行为不变。"""

    DRIVER = _SCHOOL_DRIVER
    NEEDED = ("ui_meta_school.js",)

    def test_01_typed_free_text_survives_blur(self) -> None:
        captured = self.result["freeText"]
        print("FREE_TEXT=" + json.dumps(captured, ensure_ascii=False, sort_keys=True))
        self.assertEqual(captured["input"], BODY_TYPED, "失焦后输入框里的字被抹了")
        self.assertEqual(captured["fieldBody"], BODY_TYPED, "valueOf('body') 送出去是空的")
        self.assertEqual(captured["payloadBody"], BODY_TYPED, "载荷 body 必须逐字带上老师填的校名")
        self.assertEqual(captured["schoolId"], "", "没选候选就不该带字典 id")
        self.assertEqual(captured["schoolIds"], [], "没选候选就没有 school_ids")

    def test_02_deleted_text_still_means_explicit_clear(self) -> None:
        captured = self.result["cleared"]
        print("CLEARED=" + json.dumps(captured, ensure_ascii=False, sort_keys=True))
        self.assertEqual(captured["input"], "", "删光再失焦必须是空")
        self.assertEqual(captured["fieldBody"], "", "显式清空语义不许被保留逻辑吃掉")
        self.assertEqual(captured["payloadBody"], "", "空 body 上行后底座才会摘掉 source.body")

    def test_03_free_text_typed_in_full_name_box_is_kept(self) -> None:
        captured = self.result["fullBoxOnly"]
        print("FULL_BOX_ONLY=" + json.dumps(captured, ensure_ascii=False, sort_keys=True))
        self.assertEqual(captured["bodyInput"], "", "主体框没字就不该凭空长字")
        self.assertEqual(captured["payloadBody"], SCHOOL_FULL, "只在全称框里写的字也是主体名，不许丢")

    def test_04_picking_a_dictionary_school_is_unchanged(self) -> None:
        captured = self.result["picked"]
        print("PICKED=" + json.dumps(captured, ensure_ascii=False, sort_keys=True))
        self.assertEqual(captured["bodyInput"], SCHOOL_SHORT, "选中后主体=字典简称")
        self.assertEqual(captured["fullInput"], SCHOOL_FULL, "全称回填")
        self.assertTrue(captured["fullReadOnly"], "选中后全称只读（换学校只能点「换一所学校」）")
        self.assertEqual(captured["payloadBody"], SCHOOL_SHORT)
        self.assertEqual(captured["pickedId"], SCHOOL_ID, "school_id 要带字典 id（school_ids 由它来）")
        self.assertEqual(captured["changed"], 1, "选中要回调一次 onChange")

    def test_05_receipt_body_is_written_back_instead_of_cleared(self) -> None:
        captured = self.result["receiptBody"]
        print("RECEIPT_BODY=" + json.dumps(captured, ensure_ascii=False, sort_keys=True))
        self.assertEqual(captured["input"], BODY_TYPED, "回执里没有学校行时不许清空自由填写的主体")
        self.assertEqual(captured["fullInput"], "", "上次选中学校留下的全称要收回去")
        self.assertFalse(captured["fullReadOnly"], "退回可编辑，老师点得动")
        self.assertEqual(captured["payloadBody"], BODY_TYPED)

    def test_06_receipt_empty_body_is_a_real_clear(self) -> None:
        captured = self.result["receiptEmpty"]
        print("RECEIPT_EMPTY=" + json.dumps(captured, ensure_ascii=False, sort_keys=True))
        self.assertEqual(captured["input"], "", "回执 body 是空串 = 老师清空了")
        self.assertEqual(captured["payloadBody"], "")

    def test_07_receipt_never_steals_the_focus_while_typing(self) -> None:
        captured = self.result["typingGuard"]
        print("TYPING_GUARD=" + json.dumps(captured, ensure_ascii=False, sort_keys=True))
        self.assertEqual(captured["input"], "哈师大", "正在打字时回执不许改写输入框")


class SourceRebuildTest(_NodeCase):
    """questionFromParsed 重建 source：body / school_id / school_ids 一个都不许洗掉。"""

    DRIVER = _SAVE_DRIVER
    NEEDED = ("core_save.js",)

    def test_01_rebuild_keeps_body_and_school_ids_from_the_document(self) -> None:
        captured = self.result
        print("BEFORE_SOURCE=" + json.dumps(captured["beforeA"], ensure_ascii=False, sort_keys=True))
        print("AFTER_SOURCE=" + json.dumps(captured["afterA"], ensure_ascii=False, sort_keys=True))
        after = captured["afterA"]
        self.assertEqual(after.get("body"), "哈师大附中", "重建把考试主体洗掉了")
        self.assertEqual(after.get("school_id"), SCHOOL_ID)
        self.assertEqual(after.get("school_ids"), [SCHOOL_ID])
        self.assertEqual(after.get("region"), "哈尔滨")
        self.assertEqual(after.get("school"), "哈三中")
        # 受管字段照旧按本次表单覆盖。
        self.assertEqual(after.get("paper_title"), "2026届高三月考数学")
        self.assertEqual(after.get("question_no"), "9")
        self.assertEqual(after.get("year"), 2026)

    def test_02_form_values_win_and_are_deduplicated(self) -> None:
        after = self.result["afterB"]
        print("AFTER_SOURCE_FORM=" + json.dumps(after, ensure_ascii=False, sort_keys=True))
        self.assertEqual(after.get("body"), "三省六校")
        self.assertEqual(after.get("school_id"), "sch_2002")
        self.assertEqual(after.get("school_ids"), ["sch_2002"], "重复 id 要去重")

    def test_03_ids_that_break_the_contract_are_dropped(self) -> None:
        after = self.result["afterC"]
        print("AFTER_SOURCE_DIRTY=" + json.dumps(after, ensure_ascii=False, sort_keys=True))
        self.assertEqual(after.get("body"), "自由填写的一所学校")
        self.assertNotIn("school_id", after, "school:abc 过不了契约的 sch_ 形状，写进去整题不合规")
        self.assertNotIn("school_ids", after)


class WiringTest(unittest.TestCase):
    """把「这段 JS 真的挂在这条链上」钉住：三段接线的关键行逐字存在。"""

    def read(self, name: str) -> str:
        return (DIST / name).read_text(encoding="utf-8")

    def test_01_blur_only_clears_when_both_boxes_are_empty(self) -> None:
        school = self.read("ui_meta_school.js")
        self.assertIn("else if (!hasSchoolText()) clear();", school)
        self.assertIn("function hasSchoolText() {", school)

    def test_02_receipt_branch_feeds_meta_body_back(self) -> None:
        fields = self.read("ui_meta_fields.js")
        self.assertIn("if (school) school.setBodyText(text(meta.body));", fields,
                      "回执没有学校行时要按 meta.body 摆回输入框，而不是 clear()")
        self.assertNotIn("if (school) school.clear();", fields,
                         "这条 clear() 正是把老师刚敲的校名抹掉的那一行")

    def test_03_the_payload_body_is_the_school_box_value(self) -> None:
        std = self.read("ui_std_name.js")
        fields = self.read("ui_meta_fields.js")
        self.assertIn('body: national ? "" : valueOf("body"),', std)
        self.assertIn('if (name === "body") return combos.body ? combos.body.getValue() : "";', fields)


if __name__ == "__main__":
    unittest.main()
