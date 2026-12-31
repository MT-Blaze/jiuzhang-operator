(function (global) {
  "use strict";
  function create(deps) {
    var dockClearBtn = deps.dockClearBtn;
    var dockLog = deps.dockLog;
    var dockOpen = deps.dockOpen;
    var dockTabs = deps.dockTabs;
    var openDock = deps.openDock || null;
    var wsState = deps.wsState;
  var DOCK_MAX = 120;
  var DOCK_VIEWS = window.JzoCoreLog.DOCK_VIEWS;
  var locatedEntry = null;
  var dockCore = window.JzoCoreLog.create({
    el: dockLog,
    entries: function () { return entriesForView(); },
    view: function () { return wsState.dockView; },
    located: function () { return locatedEntry; },
    scrollEl: function () {
      return dockOpen() ? document.getElementById("wsDockBody") : null;
    }
  });
  var SYSTEM_TOPIC_RE = /^(stage|region|layout|plugin|system|workspace|provider)\./i;
  var LEVELS = ["note", "info", "ok", "warn", "error", "system"];
  function isSystemTopic(topic) {
    return SYSTEM_TOPIC_RE.test(String(topic || ""));
  }
  function normalizeLevel(raw) {
    var kind = String(raw == null ? "" : raw).toLowerCase();
    if (kind === "warning") return "warn";
    if (kind === "success") return "ok";
    if (kind === "fatal") return "error";
    return LEVELS.indexOf(kind) >= 0 ? kind : "";
  }
  function allEntries() {
    return wsState.sysEntries.concat(wsState.runtimeEntries).sort(function (a, b) {
      return a.at - b.at;
    });
  }
  function entriesForView() {
    var view = wsState.dockView;
    if (view === "terminal") return wsState.sysEntries;
    if (view === "error") return allEntries();
    return wsState.runtimeEntries;
  }
  function clearDock() {
    wsState.sysEntries = [];
    wsState.runtimeEntries = [];
    locatedEntry = null;
    renderDock();
  }
  function locateDock(locate) {
    var text = String((locate && locate.text) || "");
    var detail = String((locate && locate.detail) || "");
    var found = null;
    allEntries().forEach(function (entry) {
      if (found) return;
      if ((detail && entry.detail === detail) ||
          (text && (entry.text === text || entry.text === "⚠ " + text))) found = entry;
    });
    if (!found) {
      dockLine("⚠ " + text, "editor.warn", "warn", detail, "runtime");
      var ledger = wsState.runtimeEntries;
      found = ledger.length ? ledger[ledger.length - 1] : null;
    }
    locatedEntry = found;
    if (openDock) openDock(true);
    setDockView("error");
  }
  function dockLevel(topic, text) {
    var name = String(topic || "");
    if (/^note[._-]/i.test(name)) return "note";
    if (/(^|[._-])(error|failed|failure|timeout)([._-]|$)/i.test(name) ||
      /失败|错误|异常|超时|冲突/.test(text) ||
      /\b(not found|unauthorized|forbidden|internal server error|bad gateway|gateway timeout)\b/i.test(text)) {
      return "error";
    }
    if (/(^|[._-])(warn|warning)([._-]|$)/i.test(name)) return "warn";
    if (/^(plugin|workspace|system|stage|layout|provider)\./.test(name)) return "system";
    return "info";
  }
  function stamp() {
    var now = new Date();
    return String(now.getHours()).padStart(2, "0") + ":" +
      String(now.getMinutes()).padStart(2, "0") + ":" +
      String(now.getSeconds()).padStart(2, "0");
  }
  function copyPlainText(value) {
    var text = String(value == null ? "" : value);
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      return navigator.clipboard.writeText(text).then(function () {
        return true;
      }, function () {
        return fallbackCopy(text); });
    }
    return Promise.resolve(fallbackCopy(text));
  }
  function fallbackCopy(text) {
    var active = document.activeElement;
    var area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "0";
    area.style.left = "0";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (error) { ok = false; }
    document.body.removeChild(area);
    if (active && active !== document.body && typeof active.focus === "function") {
      try { active.focus({ preventScroll: true }); } catch (error) { try { active.focus(); } catch (e) { /* 老内核不支持 options，尽力而为 */ } }
    }
    return ok;
  }
  function entryVisible(entry) {
    return dockCore.entryVisible(entry);
  }
  function renderDock() {
    dockCore.renderDock();
  }
  function setDockView(view) {
    wsState.dockView = DOCK_VIEWS[view] ? view : "log";
    if (dockTabs) {
      var buttons = dockTabs.querySelectorAll(".ws-dock-tab");
      for (var i = 0; i < buttons.length; i += 1) {
        buttons[i].setAttribute("aria-selected", String(buttons[i].getAttribute("data-view") === wsState.dockView)); }
    }
    renderDock();
  }
  if (dockLog) {
    dockLog.addEventListener("mousedown", function (event) {
      if (wsState.dockView !== "error") return;
      if (event.target && event.target.closest && event.target.closest(".ws-dock-detail")) return;
      var target = event.target && event.target.closest ? event.target.closest(".ws-dock-item") : null;
      if (target) event.preventDefault();
    });
    dockLog.addEventListener("selectstart", function (event) {
      if (wsState.dockView !== "error") return;
      if (event.target && event.target.closest && event.target.closest(".ws-dock-detail")) return;
      var target = event.target && event.target.closest ? event.target.closest(".ws-dock-item") : null;
      if (target) event.preventDefault();
    });
    dockLog.addEventListener("dblclick", function (event) {
      if (wsState.dockView !== "error") return;
      if (event.target && event.target.closest && event.target.closest(".ws-dock-detail")) return;
      var item = event.target && event.target.closest ? event.target.closest(".ws-dock-item") : null;
      if (!item) return;
      event.preventDefault();
      var selection = window.getSelection ? window.getSelection() : null;
      if (selection) selection.removeAllRanges();
      var hint = item.querySelector(".ws-dock-copy");
      var flash = function (label) {
        item.classList.add("is-copied");
        if (hint) hint.textContent = label;
        window.setTimeout(function () {
          item.classList.remove("is-copied");
          if (hint) hint.textContent = "双击复制";
        }, 1200); };
      copyPlainText(item.getAttribute("data-copy") || "").then(function (ok) {
        flash(ok ? "已复制" : "复制失败");
      }, function () {
        flash("复制失败"); });
    });
  }
  if (dockTabs) {
    dockTabs.addEventListener("click", function (event) {
      var button = event.target && event.target.closest ? event.target.closest(".ws-dock-tab") : null;
      if (button) setDockView(button.getAttribute("data-view"));
    });
    dockTabs.addEventListener("keydown", function (event) {
      var keys = { ArrowLeft: -1, ArrowRight: 1 };
      if (!(event.key in keys)) return;
      var buttons = Array.prototype.slice.call(dockTabs.querySelectorAll(".ws-dock-tab"));
      var index = buttons.indexOf(document.activeElement);
      if (index < 0) return;
      event.preventDefault();
      var next = buttons[(index + keys[event.key] + buttons.length) % buttons.length];
      next.focus();
      setDockView(next.getAttribute("data-view"));
    });
  }
  function dockLine(text, topic, level, detail, scope) {
    var full = String(text == null ? "" : text);
    var body = full.slice(0, 400);
    var name = String(topic || "");
    var at = stamp();
    var kind = normalizeLevel(level) || dockLevel(name, full);
    if (!kind) kind = "info";
    var target = scope === "system" || scope === "runtime"
      ? scope
      : (kind === "system" || isSystemTopic(name) ? "system" : "runtime");
    var detailText = String(detail == null ? "" : detail).slice(0, 20000);
    if (!detailText && (kind === "error" || kind === "warn")) detailText = full.slice(0, 20000);
    var line = kind === "note"
      ? "[" + at.slice(0, 5) + "] " + body
      : at + (name ? " [" + name + "] " : " ") + body;
    var ledger = target === "system" ? wsState.sysEntries : wsState.runtimeEntries;
    ledger.push({
      time: at,
      at: Date.now(),
      topic: name,
      text: body,
      detail: detailText,
      level: kind,
      scope: target,
      line: line,
    });
    while (ledger.length > DOCK_MAX) ledger.shift();
    renderDock();
  }
  function wireDock() {
    if (!window.JzoBus || typeof window.JzoBus.on !== "function") return;
    window.JzoBus.on("region.dock", function (event) {
      var payload = event.payload || {};
      var locate = payload.raw && payload.raw.locate;
      if (locate && typeof locate === "object") {
        locateDock(locate);
        return; }
      var tone = normalizeLevel(payload.level || payload.tone);
      var detail = typeof payload.detail === "string" ? payload.detail
        : (typeof payload.detail_text === "string" ? payload.detail_text : "");
      var fromPlugin = Boolean(payload.pluginId);
      var semantic = String(payload.topic || "");
      var route = payload.scope === "system" || payload.scope === "runtime"
        ? payload.scope
        : (fromPlugin ? "runtime"
          : (tone === "system" || isSystemTopic(semantic) || (!semantic && isSystemTopic(event.topic)))
            ? "system" : "runtime");
      dockLine(payload.text || "（空消息）", semantic || (fromPlugin ? "" : event.topic),
        tone, detail, route);
    });
    window.JzoBus.on("layout.changed", function (event) {
      var payload = event.payload || {};
      if (payload.by === "restore") return;   // 刷新恢复不必刷屏
      var sizes = payload.sizes || {};
      dockLine("布局已调整（" + (payload.by || "drag") + "）：左 " + sizes.side +
        " / 右 " + sizes.context + " / 下 " + sizes.dock, "layout.changed", "", "", "system");
    });
    if (dockClearBtn) {
      dockClearBtn.addEventListener("click", clearDock);
    }
  }
    window.JzoDockLedger = function () {
      return allEntries().map(function (entry) {
        return {
          time: entry.time, at: entry.at, topic: entry.topic, text: entry.text,
          level: entry.level, scope: entry.scope, line: entry.line, }; });
    };
    return {
      DOCK_MAX: DOCK_MAX,
      DOCK_VIEWS: DOCK_VIEWS,
      clearDock: clearDock,
      copyPlainText: copyPlainText,
      dockCore: dockCore,
      dockLevel: dockLevel,
      dockLine: dockLine,
      entriesForView: entriesForView,
      entryVisible: entryVisible,
      fallbackCopy: fallbackCopy,
      isSystemTopic: isSystemTopic,
      renderDock: renderDock,
      setDockView: setDockView,
      stamp: stamp,
      wireDock: wireDock,
    };
  }
  global.JzoWsDock = { create: create };
})(window);
