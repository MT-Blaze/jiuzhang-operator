(function () {
  "use strict";
  var LAST_PLUGIN_KEY = "jzo.workspace.lastPlugin.v1";
  function defaultPluginId(plugins) {
    var list = plugins || [];
    for (var i = 0; i < list.length; i += 1) {
      var plugin = list[i];
      if (plugin && plugin.enabled !== false && plugin.default_view === true) {
        return String(plugin.id || ""); }
    }
    return "";
  }
  function readLast() {
    try {
      return String(window.localStorage.getItem(LAST_PLUGIN_KEY) || "").trim();
    } catch (error) {
      return "";
    }
  }
  function remember(pluginId) {
    var id = String(pluginId || "").trim();
    if (!id) return;
    try {
      window.localStorage.setItem(LAST_PLUGIN_KEY, id);
    } catch (error) {
    }
  }
  function forget() {
    try {
      window.localStorage.removeItem(LAST_PLUGIN_KEY);
    } catch (error) {
    }
  }
  function findEnabled(plugins, pluginId) {
    var list = plugins || [];
    for (var i = 0; i < list.length; i += 1) {
      if (list[i] && list[i].id === pluginId && list[i].enabled !== false) return list[i];
    }
    return null;
  }
  function buttonFor(pluginListEl, pluginId) {
    if (!pluginListEl) return null;
    var buttons = pluginListEl.querySelectorAll(".ws-plugin-item");
    for (var i = 0; i < buttons.length; i += 1) {
      if (buttons[i].getAttribute("data-plugin-id") === pluginId) return buttons[i];
    }
    return null;
  }
  function enter(plugins, pluginId, enterPluginMode, pluginListEl) {
    var plugin = findEnabled(plugins, pluginId);
    if (!plugin) return false;
    enterPluginMode(plugin, buttonFor(pluginListEl, pluginId));
    return true;
  }
  function restore(plugins, enterPluginMode, pluginListEl) {
    var last = readLast();
    return last ? enter(plugins, last, enterPluginMode, pluginListEl) : false;
  }
  window.JzoWsStartup = {
    defaultPluginId: defaultPluginId,
    LAST_PLUGIN_KEY: LAST_PLUGIN_KEY,
    readLast: readLast,
    remember: remember,
    forget: forget,
    enter: enter,
    restore: restore
  };
})();
