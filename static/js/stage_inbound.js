(function (global) {
  "use strict";
  function create(deps) {
    var AI_INVOKE_PERMISSION = deps.AI_INVOKE_PERMISSION;
    var ID_RE = deps.ID_RE;
    var PROTOCOL = deps.PROTOCOL;
    var activate = deps.activate;
    var busCore = deps.busCore;
    var dock = deps.dock;
    var emit = deps.emit;
    var fetchJson = deps.fetchJson;
    var hasCapability = deps.hasCapability;
    var notify = deps.notify;
    var openPlugin = deps.openPlugin;
    var relay = deps.relay;
    var replyHost = deps.replyHost;
    var stageState = deps.stageState;
  window.addEventListener("message", function (event) {
    var message = event.data;
    if (!message || message.protocol !== PROTOCOL) return;
    var tab = null;
    for (var i = 0; i < stageState.tabs.length; i += 1) {
      if (stageState.tabs[i].frame && stageState.tabs[i].frame.contentWindow === event.source) {
        tab = stageState.tabs[i];
        break; }
    }
    if (!tab) {
      for (var p = 0; p < stageState.panels.length; p += 1) {
        if (stageState.panels[p].frame && stageState.panels[p].frame.contentWindow === event.source) {
          tab = stageState.panels[p];
          break; } }
    }
    if (!tab) return;   // 不认识的发信人一律丢弃
    if (message.kind === "request") {
      if (typeof message.id !== "string" || !ID_RE.test(message.id)) {
        var badName = (tab.plugin && tab.plugin.name) || tab.plugin.id || "未命名插件";
        replyHost(tab, { id: message.id }, false, {
          code: "BAD_REQUEST_ID",
          message: "请求 id 不合法：宿主要求匹配 ^[A-Za-z0-9_-]{1,80}$（带点号会被拒），本次请求未转发" });
        dock("插件「" + badName + "」的请求 id 不合法，宿主已拒发（未转发到数据通道）——"
          + "id 须匹配 ^[A-Za-z0-9_-]{1,80}$，不要用带点号的插件 id 拼", "plugin.error");
        return; }
      relay(tab, message);
      return;
    }
    if (message.kind === "response" && tab.pending) {
      var waiter = tab.pending.get(message.id);
      if (!waiter) return;
      tab.pending.delete(message.id);
      if (message.ok) {
        waiter.resolve(message.result || {});
      } else {
        var error = message.error || {};
        waiter.reject(new Error(error.message || error.code || "插件返回失败")); }
      return;
    }
    if (message.kind === "notification") {
      var topic = String(message.event || "").toLowerCase();
      if (busCore.denies(topic)) {
        dock("插件「" + (tab.plugin.name || tab.plugin.id) + "」想发未授权事件 " + topic + "，已丢弃。", "bus.denied");
        return; }
      var text = message.payload && typeof message.payload.text === "string"
        ? message.payload.text.slice(0, 400)
        : JSON.stringify(message.payload || {}).slice(0, 400);
      var level = String(message.payload && message.payload.level || "");
      if (!level && message.payload && message.payload.tone) {
        var tone = String(message.payload.tone).toLowerCase();
        if (tone === "warn" || tone === "warning") level = "warn";
        else if (tone === "error" || tone === "fatal") level = "error";
        else if (tone === "note") level = "note";
        else if (tone === "ok" || tone === "success") level = "ok"; }
      if (["note", "ok", "error", "info", "system", "warn"].indexOf(level) < 0) level = "";
      var dockTopic = String(message.payload && message.payload.topic || "").slice(0, 60);
      var dockDetail = message.payload && typeof message.payload.detail === "string"
        ? message.payload.detail.slice(0, 20000)
        : "";
      emit(topic, {
        text: text, pluginId: tab.plugin.id, level: level,
        topic: dockTopic, detail: dockDetail, raw: message.payload || null });
    }
  });
  var pendingEditorIntent = null;
  function findPluginTab(pluginId) {
    for (var i = 0; i < stageState.tabs.length; i += 1) {
      if (stageState.tabs[i].kind === "plugin" && stageState.tabs[i].plugin && stageState.tabs[i].plugin.id === pluginId) return stageState.tabs[i];
    }
    return null;
  }
  function findEditorTab() {
    for (var i = 0; i < stageState.tabs.length; i += 1) {
      if (stageState.tabs[i].kind === "plugin" && hasCapability(stageState.tabs[i], "question.edit")) {
        return stageState.tabs[i]; }
    }
    return null;
  }
  function deliverEditorIntent(tab) {
    if (!pendingEditorIntent || !tab || tab.state !== "live") return;
    var intent = pendingEditorIntent;
    pendingEditorIntent = null;
    notify(tab, "system.open_editor", { question_id: intent.question_id, from: intent.from });
  }
  function openEditor(payload) {
    var raw = (payload && payload.raw) || {};
    var questionId = typeof raw.question_id === "string" ? raw.question_id.slice(0, 80) : "";
    if (questionId && !ID_RE.test(questionId)) {
      dock("编辑跳转带来的题目 id 不合法，已拒绝。", "bus.denied");
      return;
    }
    pendingEditorIntent = { question_id: questionId, from: (payload && payload.pluginId) || "" };
    var tab = findEditorTab();
    if (tab) {
      activate(tab.key);
      deliverEditorIntent(tab);
      return;
    }
    fetchJson("/api/plugins").then(function (data) {
      var plugin = ((data && data.plugins) || []).filter(function (item) {
        return item.enabled !== false
          && Array.isArray(item.capabilities)
          && item.capabilities.indexOf("question.edit") >= 0;
      })[0];
      if (!plugin) {
        pendingEditorIntent = null;
        dock("没找到录题工作台插件，编辑跳转未完成。", "stage.editor.missing");
        return; }
      openPlugin(plugin);   // 挂载就绪后由 mountFrame 补发注入
      dock("正在唤醒录题工作台…", "stage.editor.wake");
    }, function (error) {
      pendingEditorIntent = null;
      dock("读插件清单失败，编辑跳转未完成：" + error.message, "stage.editor.missing");
    });
  }
  function hasAiGrant(tab) {
    var list = tab.plugin && tab.plugin.permissions;
    return Array.isArray(list) && list.indexOf(AI_INVOKE_PERMISSION) >= 0;
  }
    return {
      deliverEditorIntent: deliverEditorIntent,
      findPluginTab: findPluginTab,
      hasAiGrant: hasAiGrant,
      openEditor: openEditor,
      pendingEditorIntent: pendingEditorIntent,
    };
  }
  global.JzoStageInbound = { create: create };
})(window);
