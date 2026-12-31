(function (global) {
  "use strict";
  function create(deps) {
    var RELAY_TIMEOUT_MS = deps.RELAY_TIMEOUT_MS;
  function textValue(payload, key, max) {
    var value = payload[key];
    if (typeof value !== "string") return "";
    return value.trim().slice(0, max);
  }
  var SOURCE_FIELD_LIMITS = { paper_title: 120, school: 64, exam_type: 64, question_no: 20 };
  function sourceList(payload) {
    if (!Object.prototype.hasOwnProperty.call(payload, "sources")) {
      return { ok: true, items: undefined };
    }
    var raw = payload.sources;
    if (!Array.isArray(raw) || raw.length > 8) {
      return { ok: false, message: "sources 必须是不超过 8 条的来源数组" };
    }
    var items = [];
    for (var index = 0; index < raw.length; index += 1) {
      var entry = raw[index];
      if (!entry || typeof entry !== "object" || Array.isArray(entry)) {
        return { ok: false, message: "sources[" + index + "] 必须是对象" }; }
      var keys = Object.keys(entry);
      for (var k = 0; k < keys.length; k += 1) {
        if (keys[k] !== "year" && !SOURCE_FIELD_LIMITS.hasOwnProperty(keys[k])) {
          return { ok: false, message: "sources[" + index + "] 不支持字段 " + keys[k] }; } }
      var paper = typeof entry.paper_title === "string" ? entry.paper_title.trim() : "";
      if (!paper) return { ok: false, message: "sources[" + index + "] 缺少原卷标题" };
      var clean = { paper_title: paper.slice(0, SOURCE_FIELD_LIMITS.paper_title) };
      if (entry.year !== undefined && entry.year !== null && entry.year !== "") {
        var year = Number(entry.year);
        if (!Number.isInteger(year) || year < 1900 || year > 2100) {
          return { ok: false, message: "sources[" + index + "] 年份必须是 1900–2100 的整数" }; }
        clean.year = year; }
      for (var field in SOURCE_FIELD_LIMITS) {
        if (field === "paper_title") continue;
        var value = entry[field];
        if (typeof value === "string" && value.trim()) {
          clean[field] = value.trim().slice(0, SOURCE_FIELD_LIMITS[field]); } }
      items.push(clean);
    }
    return { ok: true, items: items };
  }
  function filterValue(payload, key, max) {
    var value = textValue(payload, key, max);
    if (value === "全部" || value.toLowerCase() === "all") return "";
    return value;
  }
  function intValue(payload, key, fallback, min, max) {
    var value = Number(payload[key]);
    if (!Number.isFinite(value)) return fallback;
    value = Math.floor(value);
    if (value < min) return fallback;
    return Math.min(value, max);
  }
  var READ_CACHE_TTL_MS = 2000;
  var readCache = Object.create(null);
  var readInflight = Object.create(null);
  var NEVER_CACHE = [
    "/api/settings", "/api/healthz", "/api/startup", "/api/plugins",
    "/api/workspaces", "/api/pending/", "/api/models/mineru/status"
  ];
  function cacheableGet(url, settings) {
    if (String(settings.method || "GET").toUpperCase() !== "GET") return "";
    if (settings.body !== undefined) return "";
    if (String(url).indexOf("/api/") !== 0) return "";
    for (var i = 0; i < NEVER_CACHE.length; i += 1) {
      if (String(url).indexOf(NEVER_CACHE[i]) === 0) return "";
    }
    return String(url);
  }
  function invalidateReadCache() {
    readCache = Object.create(null);
  }
  function fetchJson(url, options) {
    var settings = Object.assign({}, options || {});
    var method = String(settings.method || "GET").toUpperCase();
    var cacheKey = cacheableGet(url, settings);
    if (cacheKey) {
      var hit = readCache[cacheKey];
      if (hit && hit.until > Date.now()) return Promise.resolve(hit.data);
      if (readInflight[cacheKey]) return readInflight[cacheKey];
    }
    settings.headers = Object.assign({ Accept: "application/json" }, settings.headers || {});
    var controller = typeof AbortController === "function" ? new AbortController() : null;
    var timer = 0;
    var timeoutMs = Number(settings.timeout);
    delete settings.timeout;
    if (!(timeoutMs >= 1000)) timeoutMs = RELAY_TIMEOUT_MS;
    if (controller) {
      settings.signal = controller.signal;
      timer = window.setTimeout(function () { controller.abort(); }, timeoutMs);
    }
    var request = fetch(url, settings)
      .then(function (response) {
        return response.text().then(function (text) {
          var data = null;
          try {
            data = text ? JSON.parse(text) : {};
          } catch (error) {
            data = null; }
          if (!response.ok) {
            throw window.JzoHttp.failure({
              status: response.status,
              statusText: response.statusText || "",
              method: method,
              url: url,
              text: text,
              data: data,
              payload: settings.body }); }
          if (data === null) throw new Error("宿主接口返回了非 JSON 内容：" + method + " " + url);
          return data; }); })
      .then(function (data) {
        if (timer) window.clearTimeout(timer);
        return data;
      }, function (error) {
        if (timer) window.clearTimeout(timer);
        if (error && error.name === "AbortError") {
          var timeout = new Error("宿主接口超时（" + Math.round(timeoutMs / 1000) + "s）："
            + method + " " + url);
          timeout.url = url;
          timeout.method = method;
          timeout.timeout = timeoutMs;
          throw timeout; }
        if (error && !error.url) {
          error.url = url;
          error.method = method; }
        throw error; });
    if (cacheKey) {
      readInflight[cacheKey] = request;
      request.then(function (data) {
        if (readInflight[cacheKey] === request) {
          delete readInflight[cacheKey];
          readCache[cacheKey] = { until: Date.now() + READ_CACHE_TTL_MS, data: data }; }
      }, function () {
        if (readInflight[cacheKey] === request) delete readInflight[cacheKey]; });
    } else if (method !== "GET") {
      request.then(invalidateReadCache, function () {});
    }
    return request;
  }
  var writeQueue = Promise.resolve();
  function serializeWrite(task) {
    var intake = window.JzoIntake;
    if (intake && typeof intake.serialize === "function") return intake.serialize(task);
    var next = writeQueue.then(task, task);
    writeQueue = next.then(function () {}, function () {});
    return next;
  }
  function withWriteToken(url, options) {
    return serializeWrite(function () {
      return fetchJson("/api/settings").then(function (data) {
        var token = data && data.local_token;
        if (!token) throw new Error("拿不到本地写操作令牌");
        var writeOptions = Object.assign({}, options || {});
        writeOptions.headers = Object.assign({}, writeOptions.headers || {}, { "X-JZO-Token": token });
        return fetchJson(url, writeOptions); });
    });
  }
  function encodeDataUrl(buffer, mime) {
    var fallback = function () {
      var bytes = new Uint8Array(buffer);
      var parts = [];
      var chunk = 0x8000;
      for (var index = 0; index < bytes.length; index += chunk) {
        parts.push(String.fromCharCode.apply(null, bytes.subarray(index, index + chunk))); }
      return "data:" + mime + ";base64," + window.btoa(parts.join(""));
    };
    if (typeof FileReader === "function" && typeof Blob === "function") {
      return new Promise(function (resolve, reject) {
        var reader = new FileReader();
        reader.onload = function () { resolve(String(reader.result || "")); };
        reader.onerror = function () { try { resolve(fallback()); } catch (error) { reject(error); } };
        reader.readAsDataURL(new Blob([buffer], { type: mime })); });
    }
    try { return Promise.resolve(fallback()); } catch (error) { return Promise.reject(error); }
  }
  function fetchBinary(url) {
    return fetch(url, { cache: "no-store" }).then(function (response) {
      if (!response.ok) {
        var failure = new Error("宿主取图失败：" + response.status);
        failure.status = response.status;
        throw failure; }
      var mime = String(response.headers.get("Content-Type") || "").split(";")[0].trim() || "image/png";
      return response.arrayBuffer().then(function (buffer) {
        return encodeDataUrl(buffer, mime).then(function (dataUrl) {
          return { dataUrl: dataUrl, mime: mime, bytes: new Uint8Array(buffer).length }; }); });
    });
  }
  function plainObject(value) {
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  }
  function urlValue(value, max) {
    var text = String(value == null ? "" : value).trim().slice(0, max || 500);
    return /^https?:\/\//i.test(text) ? text : "";
  }
    return {
      READ_CACHE_TTL_MS: READ_CACHE_TTL_MS,
      SOURCE_FIELD_LIMITS: SOURCE_FIELD_LIMITS,
      encodeDataUrl: encodeDataUrl,
      fetchBinary: fetchBinary,
      fetchJson: fetchJson,
      filterValue: filterValue,
      intValue: intValue,
      invalidateReadCache: invalidateReadCache,
      plainObject: plainObject,
      serializeWrite: serializeWrite,
      sourceList: sourceList,
      textValue: textValue,
      urlValue: urlValue,
      withWriteToken: withWriteToken,
      writeQueue: writeQueue,
    };
  }
  global.JzoStageHttp = { create: create };
})(window);
