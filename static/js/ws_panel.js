(function (global) {
  "use strict";
  function create(deps) {
    var dockLine = deps.dockLine;
    var getCtxRail = deps.getCtxRail;
    var loadPlugins = deps.loadPlugins;
    var publishUiParams = deps.publishUiParams;
    var stageTitle = deps.stageTitle;
    var wsState = deps.wsState;
  function panelControls(plugin) {
    var ui = plugin && plugin.ui;
    return ui && Array.isArray(ui.controls) ? ui.controls : [];
  }
  function initUiState(plugin) {
    var controls = panelControls(plugin);
    var values = {};
    controls.forEach(function (control) {
      if (control.type !== "select") return;
      var options = Array.isArray(control.options) ? control.options : [];
      var fallback = options.length ? options[0].value : "";
      values[control.key] = control.default || fallback;
    });
    wsState.uiPanelControls = controls;
    wsState.uiState = { pluginId: plugin ? plugin.id : null, values: values, revisions: {} };
  }
  function syncUiState(plugin) {
    var controls = panelControls(plugin);
    var next = {};
    controls.forEach(function (control) {
      if (control.type !== "select") return;
      var options = Array.isArray(control.options) ? control.options : [];
      var fallback = options.length ? options[0].value : "";
      var previous = wsState.uiState.values[control.key];
      var valid = options.some(function (option) { return option.value === previous; });
      next[control.key] = valid ? previous : (control.default || fallback);
    });
    wsState.uiPanelControls = controls;
    wsState.uiState.pluginId = plugin ? plugin.id : null;
    wsState.uiState.values = next;
  }
  function resetUiState() {
    wsState.uiPanelControls = [];
    wsState.uiState = { pluginId: null, values: {}, revisions: {} };
  }
  function currentUiValues() {
    var values = {};
    Object.keys(wsState.uiState.values).forEach(function (key) {
      values[key] = wsState.uiState.values[key];
    });
    return values;
  }
  function compactControls() {
    return wsState.uiPanelControls.map(function (control) {
      if (control.type === "select") {
        return {
          id: control.id,
          type: "select",
          key: control.key,
          label: control.label,
          options: (control.options || []).map(function (option) {
            return { value: option.value, label: option.label }; }),
          default: control.default, }; }
      return { id: control.id, type: "button", label: control.label };
    });
  }
  function findUiControl(id, type) {
    for (var i = 0; i < wsState.uiPanelControls.length; i += 1) {
      var control = wsState.uiPanelControls[i];
      if (control.id === id && control.type === type) return control;
    }
    return null;
  }
  function snapshotRevisions() {
    var snapshot = {};
    Object.keys(wsState.uiState.revisions).forEach(function (key) {
      snapshot[key] = wsState.uiState.revisions[key];
    });
    return snapshot;
  }
  function applyUiParams(params, snapshot) {
    var applied = [];
    var skipped = [];
    if (!params || typeof params !== "object") return { applied: applied, skipped: skipped };
    Object.keys(params).forEach(function (key) {
      var control = findUiControl(key, "select");
      if (!control) return;
      var incoming = params[key];
      var valid = (control.options || []).some(function (option) { return option.value === incoming; });
      if (!valid) {
        skipped.push({ label: control.label, value: incoming, reason: "不是可选值" });
        return; }
      if (snapshot && snapshot[key] !== wsState.uiState.revisions[key]) {
        skipped.push({ label: control.label, value: incoming, reason: "你刚手动改过" });
        return; }
      wsState.uiState.values[key] = incoming;
      applied.push({ label: control.label, value: incoming });
    });
    if (applied.length) {
      publishUiParams("ai", null);
    }
    return { applied: applied, skipped: skipped };
  }
  function applyAiParams(params, snapshot, targetPluginId) {
    if (!wsState.uiState.pluginId) {
      return { error: { code: "NO_PANEL", message: "当前右栏没有可调参数的插件面板" } };
    }
    var wanted = String(targetPluginId || "");
    if (wanted && wanted !== wsState.uiState.pluginId) {
      return { error: { code: "PANEL_MOVED", message: "面板已切到「" + wsState.uiState.pluginId + "」，本次设定作废" } };
    }
    var outcome = applyUiParams(params, snapshot);
    dockLine("插件经宿主设定面板参数：应用 " + outcome.applied.length
      + " 项、跳过 " + outcome.skipped.length + " 项。", "agent.params");
    return outcome;
  }
  function stateSnapshot() {
    var snapshot = {
      current_task: wsState.currentTask || "未选择",
      stage: (stageTitle && stageTitle.textContent) || wsState.currentTask || "工作台",
      textbook: "未选择",
      right_slot: window.JzoContextPanel ? window.JzoContextPanel.activeId() : null,
      tabs: window.JzoStage && typeof window.JzoStage.tabs === "function" ? window.JzoStage.tabs() : []
    };
    if (wsState.activePlugin) {
      snapshot.plugin = {
        id: wsState.activePlugin.id,
        name: wsState.activePlugin.name,
        version: wsState.activePlugin.version,
        kind: wsState.activePlugin.kind,
        description: wsState.activePlugin.description,
        capabilities: wsState.activePlugin.capabilities || [] };
      if (wsState.uiPanelControls.length) {
        snapshot.ui = {
          plugin_id: wsState.activePlugin.id,
          values: currentUiValues(),
          controls: compactControls(),
          revisions: snapshotRevisions() }; }
    }
    return snapshot;
  }
  function syncContextSlot() {
    if (window.JzoContextPanel && typeof window.JzoContextPanel.sync === "function") {
      window.JzoContextPanel.sync(wsState.installedPlugins, wsState.activeCanvasPluginId);
    }
    syncRightSlotUiState();
    var rail = typeof getCtxRail === "function" ? getCtxRail() : null;
    if (!rail) return;
    var occupied = !!(window.JzoContextPanel && typeof window.JzoContextPanel.activeId === "function"
      && window.JzoContextPanel.activeId());
    if (occupied) rail.autoOpenCtx();
    else rail.collapseCtxIfAuto();
  }
  function syncRightSlotUiState() {
    var id = window.JzoContextPanel && typeof window.JzoContextPanel.activeId === "function"
      ? window.JzoContextPanel.activeId() : "";
    if (!id || id === wsState.uiState.pluginId) return;
    var claimant = null;
    for (var i = 0; i < wsState.installedPlugins.length; i += 1) {
      if (wsState.installedPlugins[i].id === id) { claimant = wsState.installedPlugins[i]; break; }
    }
    if (!claimant) return;
    var hasSelect = panelControls(claimant).some(function (control) {
      return control.type === "select";
    });
    if (!hasSelect) return;
    syncUiState(claimant);
  }
  window.JzoWorkspace = {
    stateSnapshot: stateSnapshot,
    applyAiParams: applyAiParams,
    syncContextSlot: syncContextSlot,
    openContextRail: function () {
      var rail = typeof getCtxRail === "function" ? getCtxRail() : null;
      if (rail && typeof rail.openCtx === "function") rail.openCtx();
    },
    refreshPlugins: function () { return loadPlugins({ announce: true }); },
    activeCanvasPlugin: function () { return wsState.activeCanvasPluginId; },
    pluginHasCapability: function (pluginId, capability) {
      var wanted = String(pluginId || "");
      if (!wanted) return false;
      var list = wsState.installedPlugins || [];
      for (var i = 0; i < list.length; i += 1) {
        var plugin = list[i];
        if (plugin && plugin.id === wanted && Array.isArray(plugin.capabilities)
            && plugin.capabilities.indexOf(capability) >= 0) return true; }
      return false;
    }
  };
    return {
      applyAiParams: applyAiParams,
      applyUiParams: applyUiParams,
      compactControls: compactControls,
      currentUiValues: currentUiValues,
      findUiControl: findUiControl,
      initUiState: initUiState,
      panelControls: panelControls,
      resetUiState: resetUiState,
      snapshotRevisions: snapshotRevisions,
      stateSnapshot: stateSnapshot,
      syncContextSlot: syncContextSlot,
      syncRightSlotUiState: syncRightSlotUiState,
      syncUiState: syncUiState,
    };
  }
  global.JzoWsPanel = { create: create };
})(window);
