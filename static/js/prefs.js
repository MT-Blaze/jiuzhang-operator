(function () {
  "use strict";
  var LEGACY_ORDER_KEY = "jzo.sidebar.order";
  var MIGRATED_KEY = "jzo.sidebar.migrated";
  function asText(value, limit) {
    var text = String(value == null ? "" : value).replace(/\s+/g, " ").trim();
    return text.slice(0, limit || 64);
  }
  function relTime(iso, now) {
    var text = String(iso || "").trim();
    if (!text) return "";
    var then = Date.parse(text);
    if (isNaN(then)) return "";
    var base = now instanceof Date ? now.getTime() : Number(now) || Date.now();
    var seconds = Math.floor((base - then) / 1000);
    if (seconds < 45) return "刚刚";
    var units = [["年", 31536000], ["月", 2592000], ["周", 604800],
      ["天", 86400], ["小时", 3600], ["分钟", 60]];
    for (var i = 0; i < units.length; i += 1) {
      if (seconds >= units[i][1]) return Math.round(seconds / units[i][1]) + " " + units[i][0] + "前";
    }
    return "刚刚";
  }
  function isPluginKey(key) {
    return typeof key === "string" && key.indexOf("plugin:") === 0;
  }
  function isFolderKey(key) {
    return typeof key === "string" && key.indexOf("folder:") === 0;
  }
  function newFolderKey() {
    return "folder:" + Date.now().toString(36) + Math.floor(Math.random() * 1e4).toString(36);
  }
  function readTree(body) {
    var raw = body && Array.isArray(body.sidebar) ? body.sidebar : [];
    var tree = [];
    raw.forEach(function (item) {
      if (!item || typeof item !== "object") return;
      if (item.kind === "folder" && isFolderKey(item.id)) {
        tree.push({
          kind: "folder",
          id: String(item.id),
          name: asText(item.name, 24) || "未命名文件夹",
          children: (Array.isArray(item.children) ? item.children : []).filter(isPluginKey) });
      } else if (item.kind === "plugin" && isPluginKey(item.id)) {
        tree.push({ kind: "plugin", id: String(item.id) }); }
    });
    return tree;
  }
  function legacyTree() {
    var keys;
    try {
      var parsed = JSON.parse(window.localStorage.getItem(LEGACY_ORDER_KEY) || "[]");
      keys = Array.isArray(parsed) ? parsed.filter(isPluginKey) : [];
    } catch (error) {
      return [];
    }
    if (!keys.length) return [];
    try {
      if (window.localStorage.getItem(MIGRATED_KEY)) return [];
    } catch (error) { /* 读不到迁移标记就再试一次，写树本身是幂等的 */ }
    return keys.map(function (key) { return { kind: "plugin", id: key }; });
  }
  function markLegacyMigrated() {
    try {
      window.localStorage.setItem(MIGRATED_KEY, "1");
    } catch (error) { /* 记不住标记只意味着下次可能再问一次，不影响结果 */ }
  }
  function displayName(plugin) {
    return asText(plugin && plugin.nickname, 40) ||
      asText(plugin && plugin.name, 64) ||
      asText(plugin && plugin.id, 80) || "未命名插件";
  }
  function folderName(tree, folderKey) {
    var rows = tree || [];
    for (var i = 0; i < rows.length; i += 1) {
      if (rows[i].kind === "folder" && rows[i].id === folderKey) return rows[i].name;
    }
    return "";
  }
  function folderKeyOf(tree, pluginKey) {
    var rows = tree || [];
    for (var i = 0; i < rows.length; i += 1) {
      if (rows[i].kind === "folder" && rows[i].children.indexOf(pluginKey) >= 0) return rows[i].id;
    }
    return "";
  }
  function cloneTree(tree) {
    return (tree || []).map(function (item) {
      return {
        kind: item.kind, id: item.id, name: item.name,
        children: (item.children || []).slice() };
    });
  }
  function indexOfKey(rows, key) {
    for (var i = 0; i < rows.length; i += 1) {
      if (rows[i].id === key) return i;
      if (rows[i].kind === "folder" && rows[i].children.indexOf(key) >= 0) return i;
    }
    return -1;
  }
  function extract(rows, key) {
    var at = -1;
    var extracted = null;
    var insideFolder = false;
    rows.forEach(function (item, i) {
      if (item.kind === "plugin" && item.id === key) { at = i; extracted = item; }
      else if (item.kind === "folder") {
        var childAt = item.children.indexOf(key);
        if (childAt >= 0) {
          at = i;
          insideFolder = true;
          extracted = { kind: "plugin", id: key };
          item.children.splice(childAt, 1);
        } else if (item.id === key) {
          at = i;
          extracted = item; } }
    });
    if (at < 0) return { rows: rows, extracted: null, at: -1, insideFolder: insideFolder };
    if (!insideFolder) rows.splice(at, 1);
    rows.forEach(function (item, i) {
      if (item.kind === "folder" && !item.children.length) rows.splice(i, 1);
    });
    return { rows: rows, extracted: extracted, at: at, insideFolder: insideFolder };
  }
  function moveEntry(tree, key, target) {
    var rows = cloneTree(tree);
    var holder = extract(rows, key);
    if (!holder.extracted) return cloneTree(tree);
    var mode = target && target.mode;
    var anchor = target && target.anchor;
    if (!anchor || mode === "top") {
      rows.unshift(holder.extracted);
      return rows;
    }
    var at = indexOfKey(rows, anchor);
    if (at < 0) { rows.push(holder.extracted); return rows; }
    var anchorRow = rows[at];
    if (holder.extracted.kind === "folder" && mode === "into") mode = "after";
    if (mode === "into" && anchorRow.kind === "folder") {
      anchorRow.children.push(holder.extracted.id);
      return rows;
    }
    if (anchorRow.kind === "folder" && anchorRow.id !== anchor) {
      var childAt = anchorRow.children.indexOf(anchor);
      if (holder.extracted.kind === "plugin") {
        anchorRow.children.splice(mode === "after" ? childAt + 1 : childAt, 0, holder.extracted.id);
      } else {
        rows.splice(mode === "after" ? at + 1 : at, 0, holder.extracted); }
      return rows;
    }
    if (anchorRow.kind === "plugin") {
      var parent = null;
      rows.forEach(function (item) {
        if (item.kind === "folder" && item.children.indexOf(anchor) >= 0) parent = item; });
      if (parent && holder.extracted.kind === "plugin") {
        var index = parent.children.indexOf(anchor);
        parent.children.splice(mode === "after" ? index + 1 : index, 0, holder.extracted.id);
        return rows; }
      var topAt = indexOfKey(rows, anchor);
      rows.splice(mode === "after" ? topAt + 1 : topAt, 0, holder.extracted);
      return rows;
    }
    rows.splice(mode === "after" ? at + 1 : at, 0, holder.extracted);
    return rows;
  }
  function createFolderAt(tree, anchorPluginKey, name) {
    var rows = (tree || []).map(function (item) {
      return { kind: item.kind, id: item.id, name: item.name, children: (item.children || []).slice() };
    });
    var folder = {
      kind: "folder", id: newFolderKey(),
      name: asText(name, 24) || "未命名文件夹",
      children: []
    };
    var at = -1;
    rows.forEach(function (item, i) {
      if (item.kind === "plugin" && item.id === anchorPluginKey) at = i;
      else if (item.kind === "folder") {
        var childAt = item.children.indexOf(anchorPluginKey);
        if (childAt >= 0) {
          item.children.splice(childAt, 1);
          folder.children.push(anchorPluginKey);
          at = i; } }
    });
    if (at < 0) {
      folder.children.push(anchorPluginKey);
      rows.push(folder);
      return rows;
    }
    if (!folder.children.length) folder.children.push(anchorPluginKey);
    rows.splice(at, 0, folder);
    return rows;
  }
  function ungroupPlugin(tree, pluginKey) {
    var rows = (tree || []).map(function (item) {
      return { kind: item.kind, id: item.id, name: item.name, children: (item.children || []).slice() };
    });
    var homeAt = -1;
    rows.forEach(function (item, i) {
      if (item.kind !== "folder") return;
      var at = item.children.indexOf(pluginKey);
      if (at >= 0) {
        item.children.splice(at, 1);
        homeAt = i; }
    });
    if (homeAt < 0) return rows;
    var home = rows[homeAt];
    if (!home.children.length) rows.splice(homeAt, 1);
    rows.splice(homeAt + 1, 0, { kind: "plugin", id: pluginKey });
    return rows;
  }
  function dissolveFolder(tree, folderKey) {
    var rows = [];
    (tree || []).forEach(function (item) {
      if (item.kind === "folder" && item.id === folderKey) {
        item.children.forEach(function (child) { rows.push({ kind: "plugin", id: child }); });
        return; }
      rows.push({ kind: item.kind, id: item.id, name: item.name, children: (item.children || []).slice() });
    });
    return rows;
  }
  function renameFolder(tree, folderKey, name) {
    return (tree || []).map(function (item) {
      if (item.kind !== "folder" || item.id !== folderKey) return item;
      return {
        kind: "folder", id: item.id,
        name: asText(name, 24) || item.name,
        children: (item.children || []).slice() };
    });
  }
  window.JzoPrefs = {
    relTime: relTime,
    displayName: displayName,
    isFolderKey: isFolderKey,
    readTree: readTree,
    legacyTree: legacyTree,
    markLegacyMigrated: markLegacyMigrated,
    folderName: folderName,
    folderKeyOf: folderKeyOf,
    moveEntry: moveEntry,
    createFolderAt: createFolderAt,
    ungroupPlugin: ungroupPlugin,
    dissolveFolder: dissolveFolder,
    renameFolder: renameFolder
  };
})();
