// 宿主侧中继/代理与录题入口基准（Node vm，真实加载 static/js 模块，fetch 用可控延迟桩）。
// 用法：node tools/bench/bench_relay.mjs --root <仓库根> [--latency 10] [--runs 30] [--label x]
// 说明：mock 的 latency 模拟外部服务/磁盘等待，单列；缓存/去重/解析的宿主净收益看调用次数与热路径耗时。
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

function arg(name, fallback) {
  const at = process.argv.indexOf("--" + name);
  return at >= 0 && process.argv[at + 1] ? process.argv[at + 1] : fallback;
}
const ROOT = path.resolve(arg("root", path.resolve(path.dirname(new URL(import.meta.url).pathname), "..", "..")));
const LATENCY = Number(arg("latency", "10"));
const TOKEN_LATENCY = Number(arg("token-latency", "0"));
const INGEST_LATENCY = Number(arg("ingest-latency", "0"));
const RUNS = Number(arg("runs", "30"));
const LABEL = arg("label", ROOT);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const now = () => Number(process.hrtime.bigint()) / 1e6;
const pct = (vals, p) => {
  if (!vals.length) return 0;
  const a = [...vals].sort((x, y) => x - y);
  return a[Math.min(a.length - 1, Math.max(0, Math.round((a.length - 1) * p)))];
};

let tokenSeq = 0;
let token = "tok-0";
const calls = [];
function response(status, body) {
  const text = typeof body === "string" ? body : JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300, status, statusText: "OK",
    headers: { get: () => null },
    text: () => Promise.resolve(text),
    json: () => Promise.resolve(JSON.parse(text)),
    blob: () => Promise.resolve(new Blob([text])),
  };
}
function makeQuestions(count) {
  return Array.from({ length: count }, (_, i) => ({
    id: "q_bench" + String(i).padStart(4, "0"),
    stem: "已知函数 $f(x)=x^2+" + i + "$，求 $f(1)$ 的值。",
    type: "solution", difficulty: "L2", answer: String(i + 1),
    options: [], solution: "代入即可。", tags: ["函数", "基础"],
  }));
}
function makeCatalog() {
  return {
    textbooks: Array.from({ length: 20 }, (_, i) => ({ id: "tb" + i, name: "教材" + i })),
    chapters: Array.from({ length: 200 }, (_, i) => ({ id: "ch" + i, name: "章节" + i, textbook_id: "tb" + (i % 20) })),
    topics: Array.from({ length: 400 }, (_, i) => ({ id: "tp" + i, name: "知识点" + i })),
    types: ["单选", "多选", "填空", "解答"], difficulties: ["L1", "L2", "L3", "L4"],
  };
}
function makeRecords() {
  return { records: Array.from({ length: 40 }, (_, i) => ({ id: "pr_" + i.toString(16).padStart(12, "0"), title: "试卷 " + i, updated_at: "2026-12-24T00:00:00Z" })) };
}
const QUESTIONS = makeQuestions(100);
const CATALOG = makeCatalog();
const RECORDS = makeRecords();

function mockFetch(url, options = {}) {
  const method = String(options.method || "GET").toUpperCase();
  const entry = { url: String(url), method };
  calls.push(entry);
  const u = String(url);
  let delay = LATENCY;
  if (u.startsWith("/api/settings")) delay = TOKEN_LATENCY;
  if (u.startsWith("/api/ingest/files")) delay = INGEST_LATENCY;
  const wait = delay > 0 ? sleep(delay) : Promise.resolve();
  return wait.then(() => {
    if (u === "/api/settings") return response(200, { local_token: token, workspace_id: "default" });
    if (u.startsWith("/api/bank/plugins/") && u.includes("/questions?")) return response(200, { items: QUESTIONS, total: 5000, page: 1, page_size: 100 });
    if (u.startsWith("/api/bank/paper/catalog")) return response(200, CATALOG);
    if (u.startsWith("/api/paper-gen/records")) return response(200, RECORDS);
    if (u.startsWith("/api/ingest/files")) return response(200, { batch_id: "B-1", saved_ids: ["p1"], parsing: true, parse_workers: 1 });
    if (method !== "GET") { tokenSeq += 1; token = "tok-" + tokenSeq; return response(200, { ok: true, id: "q_bench0000" }); }
    return response(200, { ok: true, url: u });
  });
}

const sandbox = {
  console, setTimeout, clearTimeout, Promise, Date, Math, JSON, Object, Array, String, Number,
  Boolean, RegExp, Error, URLSearchParams, TextEncoder, AbortController, Blob, isFinite,
  fetch: mockFetch,
  addEventListener() {}, removeEventListener() {},
  localStorage: { getItem() { return null; }, setItem() {}, removeItem() {} },
  JzoHttp: {
    failure(o) { const e = new Error(o.text || "fail"); Object.assign(e, { status: o.status, url: o.url, method: o.method }); return e; },
    detail: () => "", fromResponse: () => new Error("http"), readText: async (r, h) => h(await r.text(), null),
  },
  document: { getElementById: () => null, createElement: () => ({}), addEventListener() {} },
};
sandbox.window = sandbox;
sandbox.global = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);

function load(name) {
  const code = fs.readFileSync(path.join(ROOT, "static", "js", name), "utf8");
  vm.runInContext(code, sandbox, { filename: name });
}
load("stage_http.js");
load("intake.js");
load("stage_relay_bank.js");
load("stage_relay_paper.js");

const http = sandbox.JzoStageHttp.create({ RELAY_TIMEOUT_MS: 20000 });
const bankDeps = {
  ID_RE: /^[A-Za-z0-9_-]{1,80}$/, EXAM_POINT_ID_RE: /^tp_(bo|ch|se|kx)[0-9a-f]{8}$/,
  bankProviderBase: () => "/api/bank/plugins/bank-engine", emit() {},
  fetchJson: http.fetchJson, filterValue: http.filterValue, hasCapability: () => true,
  intValue: http.intValue, loadBankProvider: () => Promise.resolve({ plugin_id: "bank-engine" }),
  noteBasketChange() {}, plainObject: http.plainObject, replyHost() {},
  sourceList: http.sourceList, stageState: { bankProviderId: "bank-engine" },
  textValue: http.textValue, withWriteToken: http.withWriteToken,
};
const bank = sandbox.JzoStageRelayBank.create(bankDeps);
const paper = sandbox.JzoStageRelayPaper.create({
  fetchJson: http.fetchJson, textValue: http.textValue, withWriteToken: http.withWriteToken,
  broadcast() {}, bus: { on() {} }, invalidateReadCache: http.invalidateReadCache,
});

function send(relay, method, payload) {
  return new Promise((resolve, reject) => {
    const ctx = {
      tab: { plugin: { id: "org.example.bench", permissions: ["questions:write", "questions:read"], capabilities: ["bank.provider"] },
             frame: { contentWindow: { postMessage() {} } } },
      message: { id: "m1", method }, method, payload: payload || {},
      pluginId: "org.example.bench", base: "/api/bank/plugins/org.example.bench",
      sharedBase: "/api/bank/plugins/bank-engine",
      done: resolve, fail: reject,
      failWith: (code, message) => reject(new Error(code + ": " + message)),
      emitPendingUpdated() {},
    };
    const handled = relay(ctx);
    if (handled === false) reject(new Error("unhandled " + method));
  });
}

async function benchRepeated(label, fn, runs) {
  calls.length = 0;
  const firstStart = now();
  const first = await fn();
  const firstMs = now() - firstStart;
  const callsAfterFirst = calls.length;
  const ms = [];
  let last = first;
  for (let i = 0; i < runs; i += 1) {
    const t0 = now();
    last = await fn();
    ms.push(now() - t0);
  }
  const totalCalls = calls.length;
  return {
    label, first_ms: +firstMs.toFixed(3), hot_p50: +pct(ms, 0.5).toFixed(3),
    hot_p95: +pct(ms, 0.95).toFixed(3), hot_mean: +(ms.reduce((a, b) => a + b, 0) / ms.length).toFixed(3),
    total_ms: +(firstMs + ms.reduce((a, b) => a + b, 0)).toFixed(3),
    fetch_calls_first: callsAfterFirst, fetch_calls_total: totalCalls,
    fetch_calls_hot: totalCalls - callsAfterFirst,
    equal: JSON.stringify(first) === JSON.stringify(last),
  };
}

const report = {
  label: LABEL, root: ROOT, mock_latency_ms: LATENCY, token_latency_ms: TOKEN_LATENCY,
  ingest_latency_ms: INGEST_LATENCY, runs: RUNS, results: {},
};

report.results.paper_catalog = await benchRepeated("bank.paper_catalog",
  () => send(bank.relayBank, "bank.paper_catalog", {}), RUNS);
report.results.bank_list = await benchRepeated("bank.list",
  () => send(bank.relayBank, "bank.list", { page: 1, page_size: 100, grade: "", difficulty: "", type: "" }), RUNS);
report.results.records_list = await benchRepeated("paper.records_list",
  () => send(paper.relayPaper, "paper.records_list", {}), RUNS);

// 并发同 URL 合并（single-flight）；先清缓存保证冷启动
if (typeof http.invalidateReadCache === "function") http.invalidateReadCache();
calls.length = 0;
const concurrentStart = now();
const results = await Promise.all(Array.from({ length: 8 }, () => send(bank.relayBank, "bank.paper_catalog", {})));
report.results.singleflight = {
  calls: 8, fetch_calls: calls.length, elapsed_ms: +(now() - concurrentStart).toFixed(3),
  equal: results.every((r) => JSON.stringify(r) === JSON.stringify(results[0])),
};

// 写成功后缓存失效
await http.withWriteToken("/api/bank/plugins/bank-engine/questions/q_bench0000", { method: "PATCH", body: "{}" });
calls.length = 0;
await send(bank.relayBank, "bank.paper_catalog", {});
report.results.invalidation = { fetch_calls_after_write: calls.length, works: calls.length >= 1 };

// 录题宿主侧：单次与 8 个并发（串行队列）；latency 单列为外部等待
const entries = [{ name: "卷子.pdf", data_url: "data:application/pdf;base64," + "A".repeat(1024), file_mtime: 1 }];
calls.length = 0;
const singleStart = now();
await sandbox.JzoIntake.ingestEntries(entries, { silent: true });
const singleMs = now() - singleStart;
const singleCalls = calls.length;
calls.length = 0;
const batchStart = now();
await Promise.all(Array.from({ length: 8 }, (_, i) =>
  sandbox.JzoIntake.ingestEntries([{ name: "卷" + i + ".pdf", data_url: entries[0].data_url, file_mtime: 1 }], { silent: true })));
const batchMs = now() - batchStart;
report.results.ingest = {
  single_host_ms: +singleMs.toFixed(3), single_fetch_calls: singleCalls,
  batch_8_ms: +batchMs.toFixed(3), batch_fetch_calls: calls.length,
  note: "host_ms 含 mock 的 settings 与 ingest 往返；外部解析/模型等待不在本口径内",
};

// 10 个文件的 ingest.files 中继
const prepared = Array.from({ length: 10 }, (_, i) => ({ name: "p" + i + ".pdf", data_url: entries[0].data_url, file_mtime: 1, meta: {} }));
calls.length = 0;
const relayStart = now();
await send(bank.relayIngest, "ingest.files", { files: prepared, layout_engine: "auto", recognize_engine: "auto" });
report.results.ingest_relay = {
  files: prepared.length, host_ms: +(now() - relayStart).toFixed(3),
  fetch_calls: calls.length,
};

console.log(JSON.stringify(report, null, 2));
