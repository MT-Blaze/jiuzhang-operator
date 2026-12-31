(function () {
  "use strict";
  var wsState = {
    installedPlugins: [],
    writeToken: null,
    userPickedPlugin: false,
    pluginViewSignature: null,
    currentTask: "",
    activePlugin: null,
    uiState: { pluginId: null, values: {}, revisions: {} },
    uiPanelControls: [],
    activeCanvasPluginId: "",
    runtimeEntries: [],
    sysEntries: [],
    dockView: "log",
    consoleFrameLoaded: false,
    consolePanelPending: null,
    updateNoticeCount: 0,
    legacyOrderMigrated: false,
    sidebarTree: [],
    collapsedFolders: {},   // 折叠只是视图态：留在内存，不落盘
    pluginSignature: null,
    knownPluginIds: {},
    dragDepth: 0,
  };
  var stageTitle = document.getElementById("wsStageTitle");
  var pluginListEl = document.getElementById("wsPluginList");
  var pluginCountEl = document.getElementById("wsPluginCount");
  var dockToggle = document.getElementById("wsToggleDock");
  var dockClearBtn = document.getElementById("wsDockClear");
  var dockLog = document.getElementById("wsDockLog");
  var dockTabs = document.getElementById("wsDockTabs");
  var wsDock = window.JzoWsDock.create({
    dockClearBtn: dockClearBtn,
    dockLog: dockLog,
    dockOpen: function () { return wsRail.dockOpen.apply(wsRail, arguments); },
    openDock: function (open) { return wsRail.setDock(open); },
    dockTabs: dockTabs,
    wsState: wsState,
  });
  var copyPlainText = wsDock.copyPlainText;
  var dockLine = wsDock.dockLine;
  var entriesForView = wsDock.entriesForView;
  var entryVisible = wsDock.entryVisible;
  var wireDock = wsDock.wireDock;
  var wsCtxmenu = window.JzoWsCtxmenu.create({
    addBubble: addBubble,
    applyPrefsLayer: applyPrefsLayer,
    resetUiState: function () { return wsPanel.resetUiState.apply(wsPanel, arguments); },
    commitTree: function () { return wsSidebar.commitTree.apply(wsSidebar, arguments); },
    copyPlainText: copyPlainText,
    dockLine: dockLine,
    dockLog: dockLog,
    entriesForView: entriesForView,
    entryVisible: entryVisible,
    findInstalled: function () { return wsSidebar.findInstalled.apply(wsSidebar, arguments); },
    keyPluginId: function () { return wsSidebar.keyPluginId.apply(wsSidebar, arguments); },
    markActiveEntry: markActiveEntry,
    notifyConsolePrefs: function () { return wsSidebar.notifyConsolePrefs.apply(wsSidebar, arguments); },
    pluginListEl: pluginListEl,
    postJson: function () { return wsSidebar.postJson.apply(wsSidebar, arguments); },
    renderPlugins: function () { return wsSidebar.renderPlugins.apply(wsSidebar, arguments); },
    rowTitle: function () { return wsSidebar.rowTitle.apply(wsSidebar, arguments); },
    setStage: setStage,
    syncContextSlot: function () { return wsPanel.syncContextSlot.apply(wsPanel, arguments); },
    syncStageTree: function () { return wsSidebar.syncStageTree.apply(wsSidebar, arguments); },
    syncUiState: function () { return wsPanel.syncUiState.apply(wsPanel, arguments); },
    wsState: wsState,
  });
  var loadPlugins = wsCtxmenu.loadPlugins;
  var wireDockMenu = wsCtxmenu.wireDockMenu;
  var wireSidebarMenu = wsCtxmenu.wireSidebarMenu;
  var wsPanel = window.JzoWsPanel.create({
    dockLine: dockLine,
    getCtxRail: function () { return wsRail; },
    loadPlugins: loadPlugins,
    publishUiParams: publishUiParams,
    stageTitle: stageTitle,
    wsState: wsState,
  });
  var initUiState = wsPanel.initUiState;
  var syncContextSlot = wsPanel.syncContextSlot;
  var wsRail = window.JzoWsRail.create({
    dockToggle: dockToggle,
  });
  var setCtx = wsRail.setCtx;
  var wsSidebar = window.JzoWsSidebar.create({
    dockLine: dockLine,
    enterPluginMode: enterPluginMode,
    fetchWriteToken: fetchWriteToken,
    pluginCountEl: pluginCountEl,
    pluginListEl: pluginListEl,
    wsState: wsState,
  });
  var commitTree = wsSidebar.commitTree;
  var wirePluginClicks = wsSidebar.wirePluginClicks;
  var wirePluginDrag = wsSidebar.wirePluginDrag;
  var wsDropzone = window.JzoWsDropzone.create({
    addBubble: addBubble,
    fetchWriteToken: fetchWriteToken,
    loadPlugins: loadPlugins,
    wsState: wsState,
  });
  function clampText(value, limit) {
    return String(value == null ? "" : value).trim().slice(0, limit);
  }
  function addBubble(role, text, opts) {
    if (role !== "sys") return null;
    var line = clampText(text, 300);
    if (!line) return null;
    var warn = Boolean(opts && opts.tone === "warn");
    var system = Boolean(opts && opts.scope === "system");
    dockLine(line, system ? "system.notice" : (warn ? "host.warn" : "host.notice"),
      warn ? "warn" : "", "", system ? "system" : "runtime");
    return null;
  }
  function setStage(taskName) {
    wsState.currentTask = taskName || "";
    if (stageTitle) stageTitle.textContent = wsState.currentTask || "新会话";
  }
  function markActiveEntry(activeEl) {
    var items = document.querySelectorAll(".ws-plugin-item");
    for (var i = 0; i < items.length; i += 1) {
      items[i].setAttribute("aria-current", String(items[i] === activeEl));
    }
  }
  function enterPluginMode(plugin, item) {
    wsState.activePlugin = plugin;
    if (window.JzoWsStartup) window.JzoWsStartup.remember(plugin.id);
    markActiveEntry(item);
    var name = plugin.name || plugin.id || "插件";
    setStage(name);
    initUiState(plugin);
    if (plugin.stage && window.JzoStage && typeof window.JzoStage.openPlugin === "function") {
      window.JzoStage.openPlugin(plugin);
    }
  }
  function applyStartupBehavior(plugins) {
    if (!wsState.userPickedPlugin && !wsState.activePlugin && window.JzoWsStartup &&
        window.JzoWsStartup.restore(plugins, enterPluginMode, pluginListEl)) {
      return Promise.resolve();
    }
    return fetch("/api/startup", { cache: "no-store" })
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (body) {
        if (!body) return;
        if (body.fallback_reason) {
          addBubble("sys", String(body.fallback_reason), { tone: "warn", scope: "system" }); }
        if (wsState.userPickedPlugin || wsState.activePlugin) return;
        var effective = String(body.effective || "");
        if (effective.indexOf("plugin:") !== 0 && window.JzoWsStartup) {
          var defaultId = window.JzoWsStartup.defaultPluginId(plugins);
          effective = defaultId ? "plugin:" + defaultId : ""; }
        if (effective.indexOf("plugin:") !== 0) return;
        var wantedId = effective.slice("plugin:".length);
        var target = null;
        (plugins || []).forEach(function (plugin) {
          if (!target && plugin.id === wantedId && plugin.enabled !== false) target = plugin; });
        if (!target) return;
        var item = null;
        var buttons = pluginListEl ? pluginListEl.querySelectorAll(".ws-plugin-item") : [];
        for (var i = 0; i < buttons.length; i += 1) {
          if (buttons[i].getAttribute("data-plugin-id") === wantedId) { item = buttons[i]; break; } }
        enterPluginMode(target, item); })
      .catch(function () {
        if (wsState.userPickedPlugin || wsState.activePlugin || !window.JzoWsStartup) return;
        window.JzoWsStartup.enter(
          plugins, window.JzoWsStartup.defaultPluginId(plugins), enterPluginMode, pluginListEl); });
  }
  function uiValuesCopy() {
    var copy = {};
    Object.keys(wsState.uiState.values).forEach(function (key) { copy[key] = wsState.uiState.values[key]; });
    return copy;
  }
  function publishUiParams(source, changedKey) {
    if (!window.JzoBus || typeof window.JzoBus.emit !== "function") return;
    window.JzoBus.emit("ui.params.changed", {
      pluginId: wsState.uiState.pluginId,
      key: changedKey || null,
      values: uiValuesCopy(),
      revisions: JSON.parse(JSON.stringify(wsState.uiState.revisions)),
      by: source
    }, { source: "workspace" });
  }
  window.JzoUiState = { snapshot: function () {
    return { pluginId: wsState.uiState.pluginId, values: uiValuesCopy(), by: "snapshot" };
  } };
  function fetchWriteToken() {
    return fetch("/api/settings", { cache: "no-store" })
      .then(function (r) {
        return window.JzoHttp.readText(r, function (text, data) {
          if (!r.ok) {
            throw window.JzoHttp.fromResponse(r, text, data, { method: "GET", url: "/api/settings" }); }
          return data || {}; }); })
      .then(function (data) {
        var token = data && data.local_token ? String(data.local_token) : "";
        if (!token) {
          throw new Error("本机未生成就绪令牌：GET /api/settings 返回里没有 local_token，请先启动服务再试"); }
        wsState.writeToken = token;
        return token; });
  }
  var UPDATE_NOTICE_KEY = "jzo.updateNotice";
  var consoleDot = document.getElementById("wsConsoleDot");
  function readUpdateNotice() {
    try {
      var raw = localStorage.getItem(UPDATE_NOTICE_KEY);
      if (!raw) return 0;
      var data = JSON.parse(raw);
      return data && Number(data.count) > 0 ? Number(data.count) : 0;
    } catch (error) {
      return 0;
    }
  }
  function renderUpdateNotice(count) {
    wsState.updateNoticeCount = Number(count) > 0 ? Number(count) : 0;
    var label = wsState.updateNoticeCount > 0 ? "有 " + wsState.updateNoticeCount + " 项更新" : "";
    if (consoleDot) {
      consoleDot.hidden = wsState.updateNoticeCount <= 0;
      consoleDot.textContent = wsState.updateNoticeCount > 0 ? String(wsState.updateNoticeCount) : "";
    }
    var btn = document.getElementById("wsConsoleBtn");
    if (btn) {
      btn.setAttribute("aria-label", wsState.updateNoticeCount > 0
        ? "打开设置与控制台（" + label + "待处理）"
        : "打开设置与控制台");
      btn.title = wsState.updateNoticeCount > 0 ? "设置与控制台 · " + label : "设置与控制台";
    }
  }
  function postConsolePanel(frame, panel, tab) {
    var message = { jzo: "console.panel", panel: panel };
    if (tab) message.tab = tab;
    try {
      frame.contentWindow.postMessage(message, window.location.origin);
    } catch (error) {
    }
  }
  function openConsoleTab(panel, tab) {
    var frame = document.getElementById("wsConsoleFrame");
    if (frame) {
      if (!wsState.consoleFrameLoaded) {
        frame.addEventListener("load", function () {
          wsState.consoleFrameLoaded = true;
          if (wsState.consolePanelPending) {
            postConsolePanel(frame, wsState.consolePanelPending.panel, wsState.consolePanelPending.tab);
            wsState.consolePanelPending = null; }
        }, { once: true });
        var src = frame.getAttribute("src") || "about:blank";
        if (src === "about:blank" && panel) {
          var target = "/settings?embedded=1&panel=" + encodeURIComponent(panel);
          if (tab) target += "&tab=" + encodeURIComponent(tab);
          frame.setAttribute("src", target);
          wsState.consolePanelPending = { panel: panel, tab: tab || "" };
        } else if (panel) {
          wsState.consolePanelPending = { panel: panel, tab: tab || "" }; }
      } else if (panel) {
        postConsolePanel(frame, panel, tab); }
    }
    if (window.JzoStage && typeof window.JzoStage.activate === "function") {
      window.JzoStage.activate("console");
    }
  }
  (function wireConsoleEntry() {
    renderUpdateNotice(readUpdateNotice());
    var btn = document.getElementById("wsConsoleBtn");
    if (btn) {
      btn.addEventListener("click", function () {
        if (wsState.updateNoticeCount > 0) openConsoleTab("plugin", "update");
        else openConsoleTab(); });
    }
    window.addEventListener("message", function (event) {
      if (event.origin !== window.location.origin) return;
      var data = event.data;
      if (data && data.jzo === "updates.available") {
        renderUpdateNotice(data.count);
        return; }
      if (data && data.jzo === "prefs.changed") loadPlugins({ announce: false }).catch(function () {});
    });
    window.addEventListener("message", function (event) {
      if (event.origin !== window.location.origin) return;
      var data = event.data;
      if (!data || data.jzo !== "plugins.updated") return;
      var updated = Array.isArray(data.updated) ? data.updated : [];
      loadPlugins({ announce: false }).then(function () {
        updated.forEach(function (row) {
          var id = row && row.id;
          if (!id) return;
          if (window.JzoBus && typeof window.JzoBus.emit === "function") {
            window.JzoBus.emit("plugin.updated", {
              id: id, from: String(row.from || ""), to: String(row.to || "") }); }
          if (window.JzoStage && typeof window.JzoStage.rehydratePlugin === "function") {
            window.JzoStage.rehydratePlugin(id); } });
      }).catch(function () {});
    });
  })();
  function migrateLegacySidebar(data) {
    if (wsState.legacyOrderMigrated || !window.JzoPrefs) return;
    wsState.legacyOrderMigrated = true;
    if (data && data.sidebar_customized) return;
    var legacy = window.JzoPrefs.legacyTree();
    if (!legacy.length) return;
    window.JzoPrefs.markLegacyMigrated();
    dockLine("把你以前在浏览器里排好的左栏顺序搬进了本机设置文件（此后分组随底座走）。", "prefs.sidebar");
    commitTree(legacy);
  }
  function applyPrefsLayer(data) {
    migrateLegacySidebar(data);
  }
  function wireStageSovereignty() {
    if (!window.JzoBus || typeof window.JzoBus.on !== "function") return;
    var selectionMode = "";   // 上次看到的选区模式：只在 list → review 那一刻触发一次
    window.JzoBus.on("stage.selection", function (event) {
      var payload = (event && event.payload) || {};
      var pluginId = String(payload.pluginId || "");
      if (pluginId && wsState.activeCanvasPluginId && pluginId !== wsState.activeCanvasPluginId) return;
      var raw = (payload.raw && typeof payload.raw === "object") ? payload.raw : payload;
      var mode = String(raw.mode || "");
      if (mode === "list") { selectionMode = "list"; return; }
      if (mode !== "review" && mode !== "pool" && mode !== "compare") return;
      var enteringReview = selectionMode !== "review";
      selectionMode = "review";
      if (!enteringReview) return;
      // 没有住户的右栏不自动弹开（test_sidebar_right_slot 的「无住户不弹开」口径）。
      var occupied = !!(window.JzoContextPanel && typeof window.JzoContextPanel.activeId === "function"
        && window.JzoContextPanel.activeId());
      if (!occupied) return;
      if (typeof wsRail.revealCtxForReview === "function") wsRail.revealCtxForReview();
    });
    window.JzoBus.on("stage.tab.activated", function (event) {
      var payload = (event && event.payload) || {};
      wsState.activeCanvasPluginId = typeof payload.pluginId === "string" ? payload.pluginId : "";
      if (payload.pluginId && window.JzoWsStartup) window.JzoWsStartup.remember(payload.pluginId);
      syncContextSlot();
    });
    window.JzoBus.on("stage.tab.closed", function () {
      wsState.activeCanvasPluginId = "";
      selectionMode = "";
      syncContextSlot();
    });
  }
  function wireGhostScroll() {
    var timers = typeof WeakMap === "function" ? new WeakMap() : null;
    document.addEventListener("scroll", function (event) {
      var node = event.target;
      if (!node || !node.classList || !node.classList.contains("ws-ghost-scroll")) return;
      node.classList.add("is-scrolling");
      if (!timers) return;
      var previous = timers.get(node);
      if (previous) window.clearTimeout(previous);
      timers.set(node, window.setTimeout(function () {
        node.classList.remove("is-scrolling");
      }, 900));
    }, true);
  }
  // ============ 初始化 ============
  wireDock();
  wireDockMenu();
  wireGhostScroll();
  wirePluginClicks();
  wirePluginDrag();
  wireSidebarMenu();
  wireStageSovereignty();
  setStage("工作台");
  markActiveEntry(null);
  addBubble("sys", "九章算子工作台已就绪 · 插件按需占用中栏与右栏", { scope: "system" });
  loadPlugins()
    .then(function (plugins) {
      return applyStartupBehavior(plugins);
    })
    .catch(function () { /* 探测失败保留「暂无插件」空态，不打扰用户 */ });
})();
