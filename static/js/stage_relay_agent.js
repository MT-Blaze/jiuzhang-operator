(function (global) {
  "use strict";
  function create(deps) {
    var AGENT_TIMEOUT_MS = deps.AGENT_TIMEOUT_MS;
    var broadcast = deps.broadcast;
    var dock = deps.dock;
    var fetchJson = deps.fetchJson;
    var intValue = deps.intValue;
    var plainObject = deps.plainObject;
    var textValue = deps.textValue;
    var urlValue = deps.urlValue;
    var withWriteToken = deps.withWriteToken;
  function intValueOr(payload, key, fallback, min, max) {
    if (typeof intValue === "function") return intValue(payload, key, fallback, min, max);
    var value = Math.floor(Number(payload && payload[key]));
    if (!Number.isFinite(value) || value < min) return fallback;
    return Math.min(value, max);
  }
  var AI_TASKS = ["ocr", "solve", "meta", "mineru"];
  var ACCOUNT_ID_RE = /^acc_[0-9a-f]{10}$/;
  var AI_RECOGNIZE_TIMEOUT_MS = 125000;
  var AI_IMAGE_URI_MAX = 12 * 1024 * 1024;
  function relayAgent(method, payload, done, fail, failWith) {
    var jsonHeaders = { "Content-Type": "application/json" };
    if (method === "ui.params.set") {
      if (!window.JzoWorkspace || typeof window.JzoWorkspace.applyAiParams !== "function") {
        failWith("NOT_READY", "宿主面板仲裁器未就绪");
        return; }
      var outcome = window.JzoWorkspace.applyAiParams(
        payload.params, payload.snapshot, textValue(payload, "plugin_id", 80));
      if (outcome && outcome.error) {
        failWith(outcome.error.code || "PARAM_REJECTED", outcome.error.message);
        return; }
      done(outcome);
      return;
    }
    if (method === "editor.apply_patch") {
      var patchValue = textValue(payload, "value", 20000);
      if (!patchValue) { failWith("BAD_REQUEST", "回填内容为空"); return; }
      var patchField = textValue(payload, "field", 20);
      if (patchField !== "solution" && patchField !== "answer") patchField = "stem";
      var patch = {
        id: textValue(payload, "id", 80),
        field: patchField,
        value: patchValue };
      broadcast("editor.apply_patch", patch);
      var patchLabel = patch.field === "solution" ? "解析" : patch.field === "answer" ? "答案" : "题干";
      dock("辅助栏请求把改写的" + patchLabel + "回填到录题表单。", "agent.patch");
      done({ ok: true, field: patch.field, id: patch.id });
      return;
    }
    if (method === "ai.center") {
      fetchJson("/api/ai-center").then(done, fail);
      return;
    }
    if (method === "ai.account_save") {
      var accountName = textValue(payload, "name", 40);
      var accountBase = urlValue(payload.base_url, 512);
      var accountId = textValue(payload, "id", 64);
      if (!accountName) { failWith("BAD_REQUEST", "账号名称不能为空"); return; }
      if (!accountBase) { failWith("BAD_URL", "Base URL 必须是 http(s) 直链"); return; }
      if (accountId && !ACCOUNT_ID_RE.test(accountId)) {
        failWith("BAD_REQUEST", "账号 id 形状不对");
        return; }
      var accountBody = { name: accountName, base_url: accountBase };
      if (accountId) accountBody.id = accountId;
      if (typeof payload.api_key === "string") {
        accountBody.api_key = payload.api_key.trim().slice(0, 512); }
      withWriteToken("/api/ai-center/accounts", {
        method: "POST",
        headers: jsonHeaders,
        timeout: AGENT_TIMEOUT_MS,
        body: JSON.stringify(accountBody)
      }).then(done, fail);
      return;
    }
    if (method === "ai.account_delete") {
      var deleteId = textValue(payload, "account_id", 64);
      if (!ACCOUNT_ID_RE.test(deleteId)) { failWith("BAD_REQUEST", "账号 id 形状不对"); return; }
      withWriteToken("/api/ai-center/accounts/" + encodeURIComponent(deleteId), {
        method: "DELETE",
        headers: jsonHeaders,
        timeout: AGENT_TIMEOUT_MS
      }).then(done, fail);
      return;
    }
    if (method === "ai.assign") {
      var assignTaskKey = textValue(payload, "task", 16);
      var assignAccount = textValue(payload, "account_id", 64);
      var assignModel = textValue(payload, "model", 128);
      var assignEffort = "";
      if (payload.reasoning_effort != null) {
        if (typeof payload.reasoning_effort !== "string") {
          failWith("BAD_REQUEST", "思考档位必须是字符串"); return; }
        assignEffort = payload.reasoning_effort.trim();
        if (assignEffort.length > 32 || !/^[A-Za-z0-9_.-]*$/.test(assignEffort)) {
          failWith("BAD_REQUEST", "思考档位格式不合法（最长 32 个字母数字/下划线/点/横线）");
          return; } }
      if (AI_TASKS.indexOf(assignTaskKey) < 0) { failWith("BAD_REQUEST", "未知任务"); return; }
      if (!ACCOUNT_ID_RE.test(assignAccount)) { failWith("BAD_REQUEST", "账号 id 形状不对"); return; }
      if (!assignModel) { failWith("BAD_REQUEST", "模型名不能为空；下拉里没有就手动输入"); return; }
      withWriteToken("/api/ai-center/assign", {
        method: "POST",
        headers: jsonHeaders,
        timeout: AGENT_TIMEOUT_MS,
        body: JSON.stringify({
          task: assignTaskKey, account_id: assignAccount, model: assignModel,
          reasoning_effort: assignEffort })
      }).then(done, fail);
      return;
    }
    if (method === "ai.models") {
      var modelAccount = textValue(payload, "account_id", 64);
      if (modelAccount && !ACCOUNT_ID_RE.test(modelAccount)) {
        failWith("BAD_REQUEST", "账号 id 形状不对");
        return; }
      var modelBase = urlValue(payload.base_url, 512);
      if (!modelAccount && !modelBase) {
        failWith("BAD_REQUEST", "先保存账号，或填 Base URL 与 Key 再拉模型");
        return; }
      withWriteToken("/api/ai-center/models", {
        method: "POST",
        headers: jsonHeaders,
        timeout: AGENT_TIMEOUT_MS,
        body: JSON.stringify({
          account_id: modelAccount,
          base_url: modelAccount ? "" : modelBase,
          api_key: typeof payload.api_key === "string" ? payload.api_key.trim().slice(0, 512) : "" })
      }).then(done, fail);
      return;
    }
    if (method === "ai.complete") {
      var completePrompt = textValue(payload, "prompt", 20000);
      if (!completePrompt) { failWith("BAD_REQUEST", "缺少 prompt"); return; }
      var completeSystem = textValue(payload, "system", 8000);
      var completeBody = {
        system: completeSystem,
        prompt: completePrompt,
        max_tokens: intValueOr(payload, "max_tokens", 1200, 1, 4000),
        temperature: Number.isFinite(Number(payload.temperature)) ? Number(payload.temperature) : 0.2 };
      if (typeof payload.model === "string" && payload.model.trim()) {
        completeBody.model = payload.model.trim().slice(0, 128); }
      withWriteToken("/api/ai/complete", {
        method: "POST",
        headers: jsonHeaders,
        timeout: AI_RECOGNIZE_TIMEOUT_MS,
        body: JSON.stringify(completeBody)
      }).then(done, fail);
      return;
    }
    if (method === "ai.recognize") {
      var rawImages = Array.isArray(payload.images) ? payload.images : [];
      var images = [];
      for (var index = 0; index < rawImages.length && images.length < 3; index += 1) {
        var uri = textValue({ v: rawImages[index] }, "v", AI_IMAGE_URI_MAX);
        if (uri) images.push(uri); }
      var requestedTask = textValue(payload, "task", 16);
      var aiTask = requestedTask === "solve" ? "solve"
        : requestedTask === "solution_ocr" ? "solution_ocr" : "ocr";
      if ((aiTask === "ocr" || aiTask === "solution_ocr") && !images.length) {
        failWith("BAD_REQUEST",
          aiTask === "solution_ocr" ? "没有可解析的截图" : "这道题没有可识别的题图");
        return; }
      withWriteToken("/api/ai-center/recognize", {
        method: "POST",
        headers: jsonHeaders,
        timeout: AI_RECOGNIZE_TIMEOUT_MS,
        body: JSON.stringify({
          images: images,
          context: plainObject(payload.context),
          task: aiTask })
      }).then(done, fail);
      return;
    }
    failWith("UNSUPPORTED_METHOD", "宿主未开放方法：" + String(method).slice(0, 60));
  }
    return {
      relayAgent: relayAgent,
    };
  }
  global.JzoStageRelayAgent = { create: create };
})(window);
