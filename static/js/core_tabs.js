(function (global) {
  "use strict";
  function priorityOf(tab) {
    var stage = tab.plugin && tab.plugin.stage;
    var value = stage && typeof stage.priority === "number" ? stage.priority : 0;
    return Math.max(-100, Math.min(100, value));
  }
  function sortPluginTabs(list) {
    return list.slice().sort(function (a, b) {
      var delta = priorityOf(b) - priorityOf(a);
      return delta !== 0 ? delta : a.order - b.order;
    });
  }
  function find(list, key) {
    for (var i = 0; i < list.length; i += 1) {
      if (list[i].key === key) return list[i];
    }
    return null;
  }
  function liveFrames(list) {
    return list.filter(function (tab) { return tab.kind === "plugin" && tab.state === "live"; });
  }
  function touch(tab) {
    tab.lastUsed = Date.now();
  }
  function lruVictim(list, activeKey) {
    var oldest = null;
    list.forEach(function (tab) {
      if (tab.key === activeKey) return;
      if (!oldest || tab.lastUsed < oldest.lastUsed) oldest = tab;
    });
    return oldest;
  }
  global.JzoCoreTabs = {
    priorityOf: priorityOf,
    sortPluginTabs: sortPluginTabs,
    find: find,
    liveFrames: liveFrames,
    touch: touch,
    lruVictim: lruVictim
  };
})(window);
