(function () {
  "use strict";
  var PROTOCOL = "jzo-plugin/1";
  var SANDBOX = "allow-scripts allow-modals";
  var MAX_LIVE_FRAMES = 3;
  var REQUEST_TIMEOUT_MS = 30000;   // PLUGIN_SPEC §5.1：宿主对插件请求 30 秒超时
  var TAB_OVERFLOW = 10;            // 军令 #16 模块三：超过 10 个页签固定 120px + 横滚 + 分组合并
  var TAB_GROUP_MIN = 2;            // 组内凑满两页才收成下拉，单页收成下拉只是添堵
  var UNGROUPED_KEY = "ungrouped";  // 没进任何文件夹的插件，共用这一个集合分组
  var RELAY_TIMEOUT_MS = 20000;
  var AI_INVOKE_PERMISSION = "ai:invoke";
  var ID_RE = /^[A-Za-z0-9_-]{1,80}$/;
  var tabsEl = document.getElementById("wsTabs");
  var bodyEl = document.getElementById("wsCanvasBody");
  var bus = window.JzoBus;
  var busCore = window.JzoCoreBus.create({ bus: bus });
  var stageState = {
    tabs: [],
    panels: [],
    activeKey: null,
    requestSeq: 0,
    openSeq: 0,
    groupTree: [],        // 左栏那棵树的镜像：分组页签只显示文件夹名，名字从这里取
    holders: {},          // 分组 key -> {chip, btn, list, count}
    expandedKey: "",      // 同一时刻只许一个分组下拉摊开
    scrollBtns: null,     // 页签栏溢出时的左右小箭头
    immersiveKey: "",     // 沉浸全屏中的页签 key，空串表示没沉浸
    nativeDefs: {},       // 原生页签登记表：关掉后能按原样重建（控制台可从左栏再打开）
    bankProviderId: "",
  };
  var tabsCore = window.JzoCoreTabs;
  var stageTabbar = window.JzoStageTabbar.create({
    TAB_GROUP_MIN: TAB_GROUP_MIN,
    TAB_OVERFLOW: TAB_OVERFLOW,
    UNGROUPED_KEY: UNGROUPED_KEY,
    dock: dock,
    liveFrames: liveFrames,
    notify: function () { return stageFrame.notify.apply(stageFrame, arguments); },
    orderPluginTabs: orderPluginTabs,
    stageState: stageState,
    tabsEl: tabsEl,
  });
  var applySleepPolicy = stageTabbar.applySleepPolicy;
  var dismissGroup = stageTabbar.dismissGroup;
  var groupKeyOf = stageTabbar.groupKeyOf;
  var heavyLiveFrames = stageTabbar.heavyLiveFrames;
  var hydrateConsole = stageTabbar.hydrateConsole;
  var paintGroupStates = stageTabbar.paintGroupStates;
  var paintOverflowBar = stageTabbar.paintOverflowBar;
  var pushParams = stageTabbar.pushParams;
  var renderTabBar = stageTabbar.renderTabBar;
  var setImmersive = stageTabbar.setImmersive;
  var setSidebarTree = stageTabbar.setSidebarTree;
  var toggleImmersive = stageTabbar.toggleImmersive;
  var weightOf = stageTabbar.weightOf;
  var stageInbound = window.JzoStageInbound.create({
    AI_INVOKE_PERMISSION: AI_INVOKE_PERMISSION,
    ID_RE: ID_RE,
    PROTOCOL: PROTOCOL,
    activate: function () { return stageFrame.activate.apply(stageFrame, arguments); },
    busCore: busCore,
    dock: dock,
    emit: emit,
    fetchJson: function () { return stageHttp.fetchJson.apply(stageHttp, arguments); },
    hasCapability: function () { return stageCommand.hasCapability.apply(stageCommand, arguments); },
    notify: function () { return stageFrame.notify.apply(stageFrame, arguments); },
    openPlugin: function () { return stageFrame.openPlugin.apply(stageFrame, arguments); },
    relay: relay,
    replyHost: function () { return stageCommand.replyHost.apply(stageCommand, arguments); },
    stageState: stageState,
  });
  var deliverEditorIntent = stageInbound.deliverEditorIntent;
  var findPluginTab = stageInbound.findPluginTab;
  var hasAiGrant = stageInbound.hasAiGrant;
  var openEditor = stageInbound.openEditor;
  var stageFrame = window.JzoStageFrame.create({
    MAX_LIVE_FRAMES: MAX_LIVE_FRAMES,
    PROTOCOL: PROTOCOL,
    REQUEST_TIMEOUT_MS: REQUEST_TIMEOUT_MS,
    SANDBOX: SANDBOX,
    deliverEditorIntent: deliverEditorIntent,
    dock: dock,
    emit: emit,
    heavyLiveFrames: heavyLiveFrames,
    liveFrames: liveFrames,
    pushParams: pushParams,
    stageState: stageState,
    tabsCore: tabsCore,
    toggleImmersive: toggleImmersive,
    applySleepPolicy: applySleepPolicy,
    bodyEl: bodyEl,
    dismissGroup: dismissGroup,
    findTab: findTab,
    hydrateConsole: hydrateConsole,
    orderPluginTabs: orderPluginTabs,
    paintGroupStates: paintGroupStates,
    priorityOf: priorityOf,
    setImmersive: setImmersive,
    tabsEl: tabsEl,
    touch: touch,
  });
  var addTab = stageFrame.addTab;
  var attachPanel = stageFrame.attachPanel;
  var broadcast = stageFrame.broadcast;
  var notify = stageFrame.notify;
  var request = stageFrame.request;
  var activate = stageFrame.activate;
  var closeTab = stageFrame.closeTab;
  var openPlugin = stageFrame.openPlugin;
  var registerNative = stageFrame.registerNative;
  var rehydratePlugin = stageFrame.rehydratePlugin;
  var updatePlugin = stageFrame.updatePlugin;
  var stageHttp = window.JzoStageHttp.create({
    RELAY_TIMEOUT_MS: RELAY_TIMEOUT_MS,
  });
  var fetchBinary = stageHttp.fetchBinary;
  var fetchJson = stageHttp.fetchJson;
  var filterValue = stageHttp.filterValue;
  var intValue = stageHttp.intValue;
  var plainObject = stageHttp.plainObject;
  var sourceList = stageHttp.sourceList;
  var textValue = stageHttp.textValue;
  var urlValue = stageHttp.urlValue;
  var withWriteToken = stageHttp.withWriteToken;
  var stageCommand = window.JzoStageCommand.create({
    PROTOCOL: PROTOCOL,
    RELAY_TIMEOUT_MS: RELAY_TIMEOUT_MS,
    activate: activate,
    dock: dock,
    fetchJson: fetchJson,
    findPluginTab: findPluginTab,
    notify: notify,
    openPlugin: openPlugin,
    plainObject: plainObject,
    request: request,
    stageState: stageState,
    textValue: textValue,
  });
  var AGENT_READ_METHODS = stageCommand.AGENT_READ_METHODS;
  var AGENT_TIMEOUT_MS = stageCommand.AGENT_TIMEOUT_MS;
  var AI_ONLY_METHODS = stageCommand.AI_ONLY_METHODS;
  var CLEAN_TEXT_MAX = stageCommand.CLEAN_TEXT_MAX;
  var RELAY_MAX_PER_WINDOW = stageCommand.RELAY_MAX_PER_WINDOW;
  var RELAY_METHODS = stageCommand.RELAY_METHODS;
  var EXAM_POINT_ID_RE = stageCommand.EXAM_POINT_ID_RE;
  var bankProviderBase = stageCommand.bankProviderBase;
  var executeCommand = stageCommand.executeCommand;
  var hasCapability = stageCommand.hasCapability;
  var listCommands = stageCommand.listCommands;
  var loadBankProvider = stageCommand.loadBankProvider;
  var relayBudget = stageCommand.relayBudget;
  var replyHost = stageCommand.replyHost;
  var setPluginCatalog = stageCommand.setPluginCatalog;
  var stagePortal = window.JzoStagePortal
    ? window.JzoStagePortal.create({
      replyHost: replyHost,
      notify: function (tab, event, payload) { return stageFrame.notify(tab, event, payload); }
    }) : null;
  document.addEventListener("keydown", function (event) {
    if (event.defaultPrevented) return;
    if (event.key !== "Escape" && event.key !== "Esc") return;
    if (document.querySelector(".ws-dialog-backdrop")) return;
    var openTab = null;
    stageState.tabs.some(function (tab) {
      if (tab && tab.portal) { openTab = tab; return true; }
      return false;
    });
    if (!openTab) return;
    event.preventDefault();
    event.stopPropagation();
    notify(openTab, "stage.escape", {});
  }, true);
  var stageDraft = window.JzoStageDraft.create({
  });
  var loadDraft = stageDraft.loadDraft;
  var resolveDraftBox = stageDraft.resolveDraftBox;
  var saveDraft = stageDraft.saveDraft;
  var stageRelayIo = window.JzoStageRelayIo.create({
    AGENT_TIMEOUT_MS: AGENT_TIMEOUT_MS,
    CLEAN_TEXT_MAX: CLEAN_TEXT_MAX,
    emit: emit,
    fetchBinary: fetchBinary,
    fetchJson: fetchJson,
    intValue: intValue,
    plainObject: plainObject,
    replyHost: replyHost,
    textValue: textValue,
    withWriteToken: withWriteToken,
  });
  var relayMeta = stageRelayIo.relayMeta;
  var relayPending = stageRelayIo.relayPending;
  var relayText = stageRelayIo.relayText;
  var relayModels = stageRelayIo.relayModels; var stageRelayT6 = window.JzoStageRelayT6.create({ fetchJson: fetchJson, intValue: intValue, replyHost: replyHost, textValue: textValue, withWriteToken: withWriteToken }); var relayT6 = stageRelayT6.relayT6;
  var stageRelayPaper = window.JzoStageRelayPaper.create({
    broadcast: broadcast,
    bus: bus,
    fetchJson: fetchJson,
    invalidateReadCache: stageHttp.invalidateReadCache,
    textValue: textValue,
    withWriteToken: withWriteToken,
  });
  var relayPaper = stageRelayPaper.relayPaper;
  var stageRelayLecture = window.JzoStageRelayLecture.create({
    fetchJson: fetchJson,
    textValue: textValue,
    withWriteToken: withWriteToken,
  });
  var relayLecture = stageRelayLecture.relayLecture;
  var stageRelayBank = window.JzoStageRelayBank.create({
    ID_RE: ID_RE,
    EXAM_POINT_ID_RE: EXAM_POINT_ID_RE,
    bankProviderBase: bankProviderBase,
    emit: emit,
    fetchJson: fetchJson,
    filterValue: filterValue,
    hasCapability: hasCapability,
    intValue: intValue,
    loadBankProvider: loadBankProvider,
    noteBasketChange: noteBasketChange,
    plainObject: plainObject,
    replyHost: replyHost,
    sourceList: sourceList,
    stageState: stageState,
    textValue: textValue,
    withWriteToken: withWriteToken,
  });
  var relayBank = stageRelayBank.relayBank;
  var relayBasket = stageRelayBank.relayBasket;
  var relayIngest = stageRelayBank.relayIngest;
  var stageRelayAgent = window.JzoStageRelayAgent.create({
    AGENT_TIMEOUT_MS: AGENT_TIMEOUT_MS,
    broadcast: broadcast,
    dock: dock,
    fetchJson: fetchJson,
    intValue: intValue,
    plainObject: plainObject,
    textValue: textValue,
    urlValue: urlValue,
    withWriteToken: withWriteToken,
  });
  var relayAgent = stageRelayAgent.relayAgent;
  var stageDict = window.JzoStageDict.create({
    dictView: window.JzoStageDictView.create({ dock: dock, bizDock: dock }),
    canvasTab: function () { return findTab(stageState.activeKey); },
    fetchJson: fetchJson,
    replyHost: replyHost,
    textValue: textValue,
  });
  function priorityOf(tab) {
    return tabsCore.priorityOf(tab);
  }
  function orderPluginTabs() {
    if (!tabsEl) return;
    var pluginTabs = stageState.tabs.filter(function (tab) { return tab.kind === "plugin"; });
    pluginTabs = tabsCore.sortPluginTabs(pluginTabs);
    var many = pluginTabs.length > TAB_OVERFLOW;
    renderTabBar(pluginTabs, many);
    paintOverflowBar(many);
  }
  function emit(topic, payload) {
    busCore.emit(topic, payload);
  }
  function dock(text, topic, level) {
    busCore.dock(text, topic, level);
  }
  function findTab(key) {
    return tabsCore.find(stageState.tabs, key);
  }
  function liveFrames() {
    return tabsCore.liveFrames(stageState.tabs);
  }
  function touch(tab) {
    tabsCore.touch(tab);
  }
  function relay(tab, message) {
    var method = String(message.method || "");
    if (RELAY_METHODS.indexOf(method) < 0) {
      replyHost(tab, message, false, {
        code: "UNSUPPORTED_METHOD",
        message: "宿主未开放方法：" + method.slice(0, 80)
      });
      return;
    }
    if (AI_ONLY_METHODS.indexOf(method) >= 0 && !hasAiGrant(tab)) {
      replyHost(tab, message, false, {
        code: "PERMISSION_DENIED",
        message: "方法 " + method.slice(0, 60) + " 需要清单 permissions 声明 " + AI_INVOKE_PERMISSION
      });
      return;
    }
    if (!relayBudget(tab)) {
      replyHost(tab, message, false, {
        code: "RATE_LIMITED",
        message: "请求过于频繁（每 10 秒最多 " + RELAY_MAX_PER_WINDOW + " 次），请稍后再试"
      });
      return;
    }
    var pluginId = tab.plugin && tab.plugin.id;
    if (!pluginId) {
      replyHost(tab, message, false, { code: "NO_PLUGIN", message: "页签没有绑定插件" });
      return;
    }
    var payload = message.payload;
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) payload = {};
    if (method === "command.list") {
      replyHost(tab, message, true, { commands: listCommands() });
      return;
    }
    if (method === "command.execute") {
      executeCommand(tab, payload, function (result) {
        replyHost(tab, message, true, result);
      }, function (code, text, retryable) {
        replyHost(tab, message, false, { code: code, message: text, retryable: Boolean(retryable) });
      });
      return;
    }
    if (method === "draft.save" || method === "draft.load") {
      var draftKey = textValue(payload, "key", 80);
      var draftValue = payload.value === undefined ? null : payload.value;
      resolveDraftBox().then(function () {
        done(method === "draft.save"
          ? saveDraft(pluginId, draftKey, draftValue)
          : loadDraft(pluginId, draftKey));
      });
      return;
    }
    if (method === "stage.overlay") {
      var overlayOn = payload.on === true;
      if (tab.panel) tab.panel.classList.toggle("ws-plugin-overlay", overlayOn);
      replyHost(tab, message, true, { on: overlayOn });
      return;
    }
    if (method === "stage.portal" && stagePortal) {
      stagePortal.handle(tab, message, payload);
      return;
    }
    if (stageDict.handle(tab, message, method, payload)) return;
    var base = "/api/bank/plugins/" + encodeURIComponent(pluginId);
    var sharedBase = bankProviderBase();
    function done(result) {
      replyHost(tab, message, true, result);
    }
    function fail(error) {
      var detail = error && error.detail;
      var method = String((error && error.method) || "GET");
      var target = String((error && error.url) || "");
      var timedOut = Boolean(error && (error.timeout || error.name === "AbortError"));
      var payload = {
        code: timedOut ? "HOST_TIMEOUT" : "HOST_" + (error.status || 0),
        message: String((error && error.message) || "宿主请求失败").slice(0, 400),
        retryable: Boolean(timedOut || (error && error.status >= 500)),
        status: Number(error && error.status) || 0,
        url: target,
        method: method
      };
      var full = window.JzoHttp && typeof window.JzoHttp.detail === "function"
        ? window.JzoHttp.detail(error) : "";
      var lines = full ? [full] : [];
      if (!full) {
        if (target) lines.push(method + " " + target);
        if (error && error.status) {
          lines.push("HTTP " + error.status + (error.statusText ? " " + error.statusText : "")); }
        if (error && error.message) lines.push(String(error.message));
      }
      if (detail && typeof detail === "object") {
        lines.push("detail: " + JSON.stringify(detail));
        if (Array.isArray(detail.ai_log)) payload.ai_log = detail.ai_log;
      }
      payload.detail = lines.join("\n").slice(0, 20000);
      if (detail && typeof detail === "object") {
        if (detail.existing_id) payload.existing_id = String(detail.existing_id);
        if (detail.duplicate === true) payload.duplicate = true;
        if (detail.code) payload.detail_code = String(detail.code);
        if (detail.existing_full_name) payload.existing_full_name = String(detail.existing_full_name);
      }
      replyHost(tab, message, false, payload);
    }
    function failWith(code, text, retryable) {
      replyHost(tab, message, false, {
        code: code,
        message: String(text || "宿主请求失败").slice(0, 200),
        retryable: Boolean(retryable)
      });
    }
    function emitPendingUpdated(action, pendingIds, result) {
      var batch = (result && result.batch) || null;
      emit("system.pending_updated", {
        action: action,
        pending_ids: (pendingIds || []).map(function (id) { return String(id); }),
        batch_id: String((batch && batch.batch_id) || (result && result.batch_id) || ""),
        pluginId: pluginId
      });
    }
    if (AI_ONLY_METHODS.indexOf(method) >= 0 || AGENT_READ_METHODS.indexOf(method) >= 0) {
      relayAgent(method, payload, done, fail, failWith);
      return;
    }
    var ctx = {
      tab: tab, message: message, method: method, payload: payload, pluginId: pluginId,
      base: base, sharedBase: sharedBase,
      done: done, fail: fail, failWith: failWith, emitPendingUpdated: emitPendingUpdated,
    };
    var families = [relayText, relayPending, relayMeta, relayIngest, relayBank, relayBasket, relayModels, relayT6, relayPaper, relayLecture];
    for (var f = 0; f < families.length; f += 1) {
      if (families[f](ctx)) return;
    }
    failWith("UNSUPPORTED_METHOD", "宿主转发表未实现方法：" + method.slice(0, 60));
  }
  /** 题篮变动记一笔，让底栏与其它插件（如组卷）能跟上；插件名不进 DOM 以外的地方。 */
  function noteBasketChange(tab, action, result, count) {
    var total = result && typeof result.total === "number" ? result.total : null;
    dock("插件「" + (tab.plugin.name || tab.plugin.id) + "」" + (
      action === "add" ? "向题篮加入 " + count + " 题" :
      action === "remove" ? "从题篮移除 1 题" : "清空了题篮"
    ) + (total == null ? "。" : "，现共 " + total + " 题。"), "basket.changed");
    emit("basket.changed", { action: action, total: total, pluginId: tab.plugin.id });
  }
  function isEditorPluginId(pluginId) {
    var wanted = String(pluginId || "");
    if (!wanted) return false;
    var i;
    for (i = 0; i < stageState.tabs.length; i += 1) {
      var tab = stageState.tabs[i];
      if (tab.plugin && tab.plugin.id === wanted && hasCapability(tab, "question.edit")) return true;
    }
    for (i = 0; i < stageState.panels.length; i += 1) {
      var panel = stageState.panels[i];
      if (panel.plugin && panel.plugin.id === wanted && hasCapability(panel, "question.edit")) return true;
    }
    return false;
  }
  function findEditorTab() {
    for (var i = 0; i < stageState.tabs.length; i += 1) {
      var tab = stageState.tabs[i];
      if (tab.kind === "plugin" && hasCapability(tab, "question.edit")) return tab;
    }
    return null;
  }
  function editorPairPayload(event) {
    var payload = (event && event.payload) || {};
    if (!isEditorPluginId(payload.pluginId)) return null;
    var raw = (payload.raw && typeof payload.raw === "object") ? payload.raw : payload;
    return { payload: payload, from: String(raw.from || "") };
  }
  function eachEditorCanvas(node) {
    var canvasTab = findEditorTab();
    if (canvasTab && canvasTab.frame && canvasTab.state === "live") node(canvasTab);
  }
  function eachEditorPanel(node) {
    stageState.panels.forEach(function (panel) {
      if (hasCapability(panel, "question.edit") && panel.frame) node(panel);
    });
  }
  function init() {
    if (!tabsEl || !bodyEl) return;
    registerNative({
      key: "console", title: "设置与控制台", panelId: "wsPanelConsole", lazy: true
    });
    if (bus && typeof bus.on === "function") {
      bus.on("ui.params.changed", function (event) { broadcast("ui.params.changed", event.payload); });
      bus.on("stage.tab.activated", function (event) { broadcast("stage.tab.activated", event.payload); });
      bus.on("stage.tab.closed", function (event) { broadcast("stage.tab.closed", event.payload); });
      bus.on("stage.selection", function (event) {
        stageState.panels.forEach(function (panel) { notify(panel, "stage.selection", event.payload); });
      });
      bus.on("editor.canvas_state", function (event) {
        stageState.panels.forEach(function (panel) { notify(panel, "editor.canvas_state", event.payload); });
      });
      bus.on("editor.dup_review", function (event) {
        var payload = (event && event.payload) || {};
        if (!isEditorPluginId(payload.pluginId)) return;
        var dupTab = findEditorTab();
        if (dupTab && dupTab.frame && dupTab.state === "live") {
          notify(dupTab, "editor.dup_review", payload); }
      });
      bus.on("editor.pool_review", function (event) {
        var pair = editorPairPayload(event);
        if (!pair) return;
        if (pair.from === "panel") {
          eachEditorCanvas(function (tab) { notify(tab, "editor.pool_review", pair.payload); });
        } else if (pair.from === "canvas") {
          eachEditorPanel(function (panel) { notify(panel, "editor.pool_review", pair.payload); }); }
      });
      bus.on("editor.batch_review", function (event) {
        var pair = editorPairPayload(event);
        if (!pair) return;
        if (pair.from === "panel") {
          eachEditorCanvas(function (tab) { notify(tab, "editor.batch_review", pair.payload); });
        } else if (pair.from === "canvas") {
          eachEditorPanel(function (panel) { notify(panel, "editor.batch_review", pair.payload); }); }
      });
      bus.on("editor.dup_compare", function (event) {
        var pair = editorPairPayload(event);
        if (!pair) return;
        if (pair.from === "panel") {
          eachEditorCanvas(function (tab) { notify(tab, "editor.dup_compare", pair.payload); });
        } else if (pair.from === "canvas") {
          eachEditorPanel(function (panel) { notify(panel, "editor.dup_compare", pair.payload); }); }
      });
      bus.on("editor.settings", function (event) {
        var pair = editorPairPayload(event);
        if (!pair) return;
        if (pair.from === "panel") {
          eachEditorCanvas(function (tab) { notify(tab, "editor.settings", pair.payload); });
        } else if (pair.from === "canvas") {
          eachEditorPanel(function (panel) { notify(panel, "editor.settings", pair.payload); }); }
      });
      bus.on("editor.clean_review", function (event) {
        var payload = (event && event.payload) || {};
        if (!isEditorPluginId(payload.pluginId)) return;
        var cleanRaw = (payload.raw && typeof payload.raw === "object") ? payload.raw : {};
        var cleanTab = findEditorTab();
        if (cleanTab && cleanTab.frame && cleanTab.state === "live") {
          notify(cleanTab, "editor.clean_review", payload);
          return; }
        stageState.panels.forEach(function (panel) {
          if (hasCapability(panel, "question.edit") && panel.frame) {
            notify(panel, "editor.clean_review_state", {
              key: String(cleanRaw.key || ""), phase: "tab_not_live", reason: "canvas_not_live" }); } });
      });
      bus.on("editor.clean_review_state", function (event) {
        var payload = (event && event.payload) || {};
        if (!isEditorPluginId(payload.pluginId)) return;
        stageState.panels.forEach(function (panel) {
          if (hasCapability(panel, "question.edit") && panel.frame) {
            notify(panel, "editor.clean_review_state", payload); } });
      });
      bus.on("basket.changed", function (event) { broadcast("basket.changed", event.payload); });
      bus.on("system.question_updated", function (event) {
        broadcast("system.question_updated", event.payload);
        broadcast("question.updated", event.payload);
      });
      bus.on("question.updated", function (event) { broadcast("question.updated", event.payload); });
      bus.on("system.pending_updated", function (event) {
        broadcast("system.pending_updated", event.payload);
      });
      bus.on("plugin.updated", function (event) { broadcast("plugin.updated", event.payload); });
      bus.on("editor.collect_files", function (event) {
        var payload = (event && event.payload) || {};
        if (!isEditorPluginId(payload.pluginId)) return;
        var files = (payload.raw && payload.raw.files) || [];
        if (!Array.isArray(files) || !files.length) return;
        var editorTab = findEditorTab();
        if (editorTab && editorTab.frame && editorTab.state === "live") {
          notify(editorTab, "editor.collect_files", { files: files });
          return; }
        if (window.JzoIntake && typeof window.JzoIntake.ingestFiles === "function") {
          window.JzoIntake.ingestFiles(files, { source: "panel" }); }
      });
      bus.on("system.open_editor", function (event) { openEditor(event.payload); });
      bus.on("system.return_from_editor", function (event) {
        var raw = (event.payload && event.payload.raw) || {};
        var origin = typeof raw.plugin_id === "string" ? raw.plugin_id : "";
        var tab = origin && !isEditorPluginId(origin) ? findPluginTab(origin) : null;
        if (tab) {
          activate(tab.key);
          dock("已回到「" + tab.title + "」。", "stage.editor.returned");
        } else {
          dock("没有可返回的来源页签，留在录题工作台。", "stage.editor.returned"); }
      });
      bus.on("system.editor_close", function (event) {
        var raw = (event.payload && event.payload.raw) || {};
        var origin = typeof raw.plugin_id === "string" ? raw.plugin_id : "";
        var editor = findEditorTab();
        var target = origin && !isEditorPluginId(origin) ? findPluginTab(origin) : null;
        if (editor) closeTab(editor.key);
        if (target) {
          activate(target.key);
          dock("已保存，录题页自动收起，回到「" + target.title + "」。", "stage.editor.closed");
        } else {
          dock("已保存，录题页自动收起。", "stage.editor.closed"); }
      });
      bus.on("stage.broadcast", function (event) {
        var payload = event.payload || {};
        if (typeof payload.event === "string") broadcast(payload.event, payload.payload);
      });
    }
  }
  init();
  window.JzoStage = {
    openPlugin: openPlugin,
    updatePlugin: updatePlugin,
    rehydratePlugin: rehydratePlugin,
    setSidebarTree: setSidebarTree,
    setPluginCatalog: setPluginCatalog,
    commands: listCommands,
    activate: activate,
    close: closeTab,
    attachPanel: attachPanel,
    tabs: function () {
      return stageState.tabs.map(function (tab) {
        return {
          key: tab.key,
          title: tab.title,
          state: tab.state,
          ready: tab.ready === true,
          kind: tab.kind,
          priority: tab.kind === "plugin" ? priorityOf(tab) : null,
          group: tab.kind === "plugin" ? groupKeyOf(tab) : "",
          weight: tab.kind === "plugin" ? weightOf(tab) : "native",
          suspended: tab.kind === "plugin" ? tab.suspended === true : false,
          singleton: tab.kind === "plugin" && tab.plugin && tab.plugin.stage
            ? tab.plugin.stage.singleton !== false
            : null };
      });
    },
    request: function (key, method, payload) {
      var tab = findTab(key);
      return tab ? request(tab, method, payload) : Promise.reject(new Error("页签不存在"));
    },
    notifyPlugin: function (pluginId, event, payload) {
      var reached = false;
      var tab = findPluginTab(pluginId);
      if (tab && tab.frame && tab.state === "live") {
        notify(tab, event, payload);
        reached = true;
      }
      stageState.panels.forEach(function (panel) {
        if (panel.plugin && panel.plugin.id === pluginId && panel.frame) {
          notify(panel, event, payload);
          reached = true; }
      });
      return reached;
    },
    notifyCanvas: function (pluginId, event, payload) {
      var tab = findPluginTab(pluginId);
      if (!tab || !tab.frame || tab.state !== "live") return false;
      notify(tab, event, payload);
      return true;
    },
    broadcast: broadcast
  };
})();
