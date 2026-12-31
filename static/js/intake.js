(function () {
  "use strict";
  var INGEST_URL = "/api/ingest/files";
  var MAX_FILE_BYTES = 32 * 1024 * 1024;
  var INGEST_CHUNK_FILES = 20;
  var INGEST_CHUNK_CHARS = 40 * 1024 * 1024;
  var INGEST_CHUNK_BYTES = 30 * 1024 * 1024;
  var GLOBALS_KEY = "jzo.dictConsole.globals.v1";
  var writeQueue = Promise.resolve();
  function dock(text, tone, detail) {
    if (!window.JzoBus || typeof window.JzoBus.emit !== "function") return;
    var level = tone === "error" ? "error" : (tone === "warn" ? "warn" : "info");
    window.JzoBus.emit("region.dock", {
      text: String(text || "").slice(0, 400),
      topic: level === "error" ? "host.error" : (level === "warn" ? "host.warn" : "host.notice"),
      level: level,
      detail: String(detail || "")
    });
  }
  function suffixOf(name) {
    var text = String(name || "");
    var dot = text.lastIndexOf(".");
    return dot < 0 ? "" : text.slice(dot).toLowerCase();
  }
  function isZip(name) {
    return suffixOf(name) === ".zip";
  }
  function readAsDataUrl(file) {
    return new Promise(function (resolve, reject) {
      var reader = new FileReader();
      reader.onload = function () { resolve(String(reader.result || "")); };
      reader.onerror = function () {
        reject(new Error("读取文件失败：" + (file && file.name ? file.name : "未命名"))); };
      reader.readAsDataURL(file);
    });
  }
  function readGlobals() {
    try {
      var raw = window.localStorage.getItem(GLOBALS_KEY);
      var parsed = raw ? JSON.parse(raw) : null;
      if (!parsed || typeof parsed !== "object") return null;
      var out = {};
      var stage = String(parsed.stage || "").slice(0, 20);
      if (stage) out.stage = stage;
      var subjectId = Math.floor(Number(parsed.subject_id));
      if (subjectId > 0) out.subject_id = subjectId;
      var versionId = Math.floor(Number(parsed.version_id));
      if (versionId > 0) out.version_id = versionId;
      return (out.stage || out.subject_id || out.version_id) ? out : null;
    } catch (error) {
      return null;
    }
  }
  function failureOf(response, text, data, url, method, payload) {
    if (window.JzoHttp && typeof window.JzoHttp.fromResponse === "function") {
      return window.JzoHttp.fromResponse(response, text, data, {
        method: method, url: url, payload: payload });
    }
    var error = new Error("HTTP " + response.status + " " + url + "：" + String(text || "").slice(0, 300));
    error.url = url;
    error.method = method;
    error.status = response.status;
    error.body = String(text || "");
    return error;
  }
  function postJson(url, body) {
    return fetch("/api/settings", { cache: "no-store" })
      .then(function (response) {
        return response.text().then(function (text) {
          var data = null;
          try { data = text ? JSON.parse(text) : null; } catch (error) { data = null; }
          if (!response.ok) throw failureOf(response, text, data, "/api/settings", "GET", null);
          return data || {}; }); })
      .then(function (data) {
        var token = data && data.local_token;
        if (!token) throw new Error("拿不到本地写操作令牌：GET /api/settings 返回里没有 local_token");
        return fetch(url, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-JZO-Token": token },
          body: JSON.stringify(body) }); })
      .then(function (response) {
        return response.text().then(function (text) {
          var data = null;
          try { data = text ? JSON.parse(text) : {}; } catch (error) { data = null; }
          if (!response.ok) throw failureOf(response, text, data, url, "POST", body);
          return data || {}; }); });
  }
  function serialize(task) {
    var next = writeQueue.then(task, task);
    writeQueue = next.then(function () {}, function () {});
    return next;
  }
  function announce(result) {
    var batchId = String((result && result.batch_id) || "");
    var batchIds = Array.isArray(result && result.batch_ids)
      ? result.batch_ids.map(function (id) { return String(id); })
      : (batchId ? [batchId] : []);
    var saved = Array.isArray(result && result.saved_ids) ? result.saved_ids.length : 0;
    var warnings = Array.isArray(result && result.warnings) ? result.warnings : [];
    var parsing = Boolean(result && result.parsing);
    var label = batchIds.length > 1
      ? batchIds.length + " 个批次（" + batchIds.join("、") + "）"
      : "批次 " + (batchIds[0] || "");
    if (batchId) {
      window.JzoBus.emit("system.pending_updated", {
        action: "ingest",
        pending_ids: (result.saved_ids || []).map(function (id) { return String(id); }),
        batch_id: batchId,
        batch_ids: batchIds,
        pluginId: "" });
    }
    if (saved) {
      dock(parsing
        ? "已收下 " + saved + " 份，分成 " + label + "，正在后台解析。"
        : "已入池 " + saved + " 道题，" + label + "，去批次列表里审。");
    } else if (warnings.length) {
      dock("没有认出题目：" + warnings[0], "warn");
    } else {
      dock("这次没能从文件里认出题目。", "warn");
    }
    warnings.slice(0, 5).forEach(function (text) { dock(String(text), "warn"); });
    if (warnings.length > 5) dock("另有 " + (warnings.length - 5) + " 条文件提示未逐条显示。", "warn");
  }
  function emptyResult() {
    return { batch_id: "", batch_ids: [], batches: [], saved_ids: [],
      warnings: [], ignored: [], kinds: [], skipped: [], parsing: false };
  }
  function mergeResult(total, result) {
    if (!result || typeof result !== "object") return total;
    if (!total.batch_id && result.batch_id) total.batch_id = String(result.batch_id);
    if (result.batch && !total.batch) total.batch = result.batch;
    ["batch_ids", "batches", "saved_ids", "warnings", "ignored", "kinds", "skipped"].forEach(function (key) {
      if (Array.isArray(result[key])) total[key] = (total[key] || []).concat(result[key]);
    });
    if (result.parsing) total.parsing = true;
    if (result.layout_engine !== undefined && total.layout_engine === undefined) total.layout_engine = result.layout_engine;
    if (result.recognize_engine !== undefined && total.recognize_engine === undefined) total.recognize_engine = result.recognize_engine;
    if (result.parse_workers != null) total.parse_workers = result.parse_workers;
    if (result.parse_workers_effective != null) total.parse_workers_effective = result.parse_workers_effective;
    if (result.parse_workers_note != null) total.parse_workers_note = result.parse_workers_note;
    return total;
  }
  function chunkPrepared(files) {
    var chunks = [];
    var current = [];
    var chars = 0;
    files.forEach(function (entry) {
      var size = String((entry && entry.data_url) || "").length;
      if (current.length && (current.length >= INGEST_CHUNK_FILES || chars + size > INGEST_CHUNK_CHARS)) {
        chunks.push(current);
        current = [];
        chars = 0;
      }
      current.push(entry);
      chars += size;
    });
    if (current.length) chunks.push(current);
    return chunks;
  }
  function oversizedNote(names, count) {
    var head = names.slice(0, 5).join("、");
    var tail = count > names.slice(0, 5).length ? " 等 " + count + " 个" : "";
    return "文件超过大小上限（32 MB），没收：" + head + tail;
  }
  function ingestEntries(entries, options) {
    var opts = options || {};
    var layoutEngine = String(opts.layout_engine || "auto");
    var recognizeEngine = String(opts.recognize_engine || "");
    if (!recognizeEngine && opts.channel) {
      recognizeEngine = { auto: "auto", local_ai: "auto", full_ocr: "full_ocr",
        mineru: "mineru" }[String(opts.channel)] || "auto";
    }
    var prepared = [];
    var oversized = 0;
    var oversizedNames = [];
    for (var i = 0; i < (entries || []).length; i += 1) {
      var entry = entries[i] || {};
      var name = String(entry.name || "").slice(0, 120);
      var dataUrl = typeof entry.data_url === "string" ? entry.data_url : "";
      if (!name || !dataUrl) continue;
      if (dataUrl.length > 48 * 1024 * 1024) {
        oversized += 1;
        if (oversizedNames.length < 5) oversizedNames.push(name);
        continue;
      }
      var mtime = Number(entry.file_mtime);
      if (!isFinite(mtime) || mtime <= 0) mtime = 0;
      prepared.push({ name: name, data_url: dataUrl, file_mtime: mtime, meta: entry.meta && typeof entry.meta === "object" && !Array.isArray(entry.meta) ? entry.meta : {} });
    }
    var overText = oversized ? oversizedNote(oversizedNames, oversized) : "";
    if (!prepared.length) {
      return Promise.resolve({ skipped: true, warnings: oversized ? [overText] : [] });
    }
    var bodyBase = {
      layout_engine: layoutEngine,
      recognize_engine: recognizeEngine
    };
    var parseWorkers = Number(opts.parse_workers);
    if ([1, 2, 4, 8].indexOf(parseWorkers) >= 0) bodyBase.parse_workers = parseWorkers;
    var globalsHint = readGlobals();
    if (globalsHint) bodyBase.globals = globalsHint;
    var chunks = chunkPrepared(prepared);
    var total = prepared.length;
    var submitted = 0;
    var merged = emptyResult();
    var chain = Promise.resolve();
    chunks.forEach(function (chunk) {
      chain = chain.then(function () {
        var body = Object.assign({}, bodyBase, { files: chunk });
        return serialize(function () {
          return postJson(INGEST_URL, body);
        }).then(function (result) {
          mergeResult(merged, result);
          submitted += chunk.length;
          if (typeof opts.onProgress === "function") opts.onProgress(submitted, total);
          return result;
        });
      });
    });
    return chain.then(function () {
      if (overText) merged.warnings = [overText].concat(merged.warnings || []);
      if (opts.silent !== true) announce(merged);
      return merged;
    }, function (error) {
      if (opts.silent !== true) {
        var detail = window.JzoHttp && typeof window.JzoHttp.detail === "function"
          ? window.JzoHttp.detail(error) : "";
        if (!detail) {
          detail = ["POST " + INGEST_URL];
          if (error && error.status) {
            detail.push("HTTP " + error.status + (error.statusText ? " " + error.statusText : "")); }
          if (error && error.message) detail.push(String(error.message));
          if (error && error.body) detail.push("响应全文：" + String(error.body));
          detail = detail.join("\n"); }
        dock("文件入池失败：" + String((error && error.message) || "未知错误"),
          "error", detail); }
      throw error;
    });
  }
  function chunkDocs(docs) {
    var chunks = [];
    var current = [];
    var bytes = 0;
    docs.forEach(function (file) {
      var size = Number(file && file.size) || 0;
      if (current.length && (current.length >= INGEST_CHUNK_FILES || bytes + size > INGEST_CHUNK_BYTES)) {
        chunks.push(current);
        current = [];
        bytes = 0;
      }
      current.push(file);
      bytes += size;
    });
    if (current.length) chunks.push(current);
    return chunks;
  }
  function ingestFiles(fileList, options) {
    var opts = options || {};
    var files = Array.prototype.slice.call(fileList || []);
    var docs = [];
    var ignored = 0;
    var oversized = 0;
    var oversizedNames = [];
    for (var i = 0; i < files.length; i += 1) {
      var file = files[i];
      if (!file) continue;
      if (isZip(file.name)) { ignored += 1; continue; }
      if (file.size > MAX_FILE_BYTES) {
        oversized += 1;
        if (oversizedNames.length < 5) oversizedNames.push(String(file.name || "未命名文件"));
        continue;
      }
      docs.push(file);
    }
    var overText = oversized ? oversizedNote(oversizedNames, oversized) : "";
    if (!docs.length) {
      if (oversized && opts.silent !== true) dock(overText, "warn");
      return Promise.resolve({ skipped: true, ignored: ignored,
        warnings: oversized ? [overText] : [] });
    }
    var chunks = chunkDocs(docs);
    var merged = emptyResult();
    var submitted = 0;
    var chain = Promise.resolve();
    chunks.forEach(function (chunk) {
      chain = chain.then(function () {
        return Promise.all(chunk.map(function (file) {
          return readAsDataUrl(file).then(function (dataUrl) {
            var stamp = Number(file.lastModified);
            return {
              name: file.name || "未命名文件",
              data_url: dataUrl,
              file_mtime: isFinite(stamp) && stamp > 0 ? stamp : 0 }; });
        })).then(function (entries) {
          submitted += chunk.length;
          if (typeof opts.onProgress === "function") opts.onProgress(submitted, docs.length);
          else if (opts.silent !== true && docs.length > INGEST_CHUNK_FILES) {
            dock("正在提交文件：" + submitted + "/" + docs.length + "…");
          }
          return ingestEntries(entries, Object.assign({}, opts, { silent: true }));
        }).then(function (result) {
          mergeResult(merged, result);
        });
      });
    });
    return chain.then(function () {
      if (overText) merged.warnings = [overText].concat(merged.warnings || []);
      if (opts.silent !== true) announce(merged);
      return merged;
    });
  }
  function clipboardImageFiles(event) {
    var data = event && event.clipboardData;
    if (!data) return [];
    var files = [];
    var seen = [];
    function push(file) {
      if (!file) return;
      var type = String(file.type || "").toLowerCase();
      if (type.indexOf("image/") !== 0) return;
      var name = String(file.name || "");
      var size = Number(file.size || 0);
      for (var i = 0; i < seen.length; i += 1) {
        if (seen[i].type === type && seen[i].name === name && seen[i].size === size) return; }
      seen.push({ type: type, name: name, size: size });
      files.push(file);
    }
    var items = data.items || [];
    for (var i = 0; i < items.length; i += 1) {
      if (items[i].kind !== "file") continue;
      var file = items[i].getAsFile();
      if (file) push(file);
    }
    var listed = data.files || [];
    for (var j = 0; j < listed.length; j += 1) push(listed[j]);
    return files;
  }
  function isTypingTarget(target) {
    if (!target || !target.tagName) return false;
    var tag = String(target.tagName).toUpperCase();
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable === true;
  }
  function collectIntoEditor(files) {
    var active = window.JzoWorkspace && typeof window.JzoWorkspace.activeCanvasPlugin === "function"
      ? window.JzoWorkspace.activeCanvasPlugin() : "";
    var isEditor = window.JzoWorkspace
      && typeof window.JzoWorkspace.pluginHasCapability === "function"
      && window.JzoWorkspace.pluginHasCapability(active, "question.edit");
    if (!isEditor) return false;
    if (!window.JzoStage || typeof window.JzoStage.notifyCanvas !== "function") return false;
    return window.JzoStage.notifyCanvas(active, "editor.collect_files", { files: files });
  }
  window.addEventListener("paste", function (event) {
    if (isTypingTarget(event.target)) return;
    var files = clipboardImageFiles(event);
    if (!files.length) return;
    event.preventDefault();
    if (collectIntoEditor(files)) return;
    ingestFiles(files, { source: "paste" });
  });
  window.JzoIntake = {
    ingestFiles: ingestFiles,
    ingestEntries: ingestEntries,
    collectIntoEditor: collectIntoEditor,
    serialize: serialize
  };
})();
