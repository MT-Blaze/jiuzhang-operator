(function () {
  "use strict";
  var TOPIC_RE = /^[a-z][a-z0-9_]*(\.[a-z0-9_*]+){1,3}$/;
  var MAX_LISTENERS_PER_TOPIC = 32;
  var registry = new Map();
  var recent = [];
  var RECENT_MAX = 60;
  function normalize(topic) {
    return String(topic == null ? "" : topic).trim().toLowerCase();
  }
  function validTopic(topic) {
    return TOPIC_RE.test(topic);
  }
  function segments(pattern) {
    return pattern.split(".");
  }
  function matches(pattern, topic) {
    if (pattern === topic) return true;
    var p = segments(pattern);
    var t = segments(topic);
    for (var i = 0; i < p.length; i += 1) {
      if (p[i] === "**") return true;
      if (i >= t.length) return false;
      if (p[i] === "*") continue;
      if (p[i] !== t[i]) return false;
    }
    return p.length === t.length;
  }
  function on(pattern, fn) {
    var key = normalize(pattern);
    if (!validTopic(key) || typeof fn !== "function") return function () {};
    var list = registry.get(key);
    if (!list) {
      list = [];
      registry.set(key, list);
    }
    if (list.length >= MAX_LISTENERS_PER_TOPIC) return function () {};
    var entry = { pattern: key, fn: fn };
    list.push(entry);
    return function off() {
      var current = registry.get(key);
      if (!current) return;
      var index = current.indexOf(entry);
      if (index >= 0) current.splice(index, 1);
      if (!current.length) registry.delete(key);
    };
  }
  function emit(topic, payload, meta) {
    var key = normalize(topic);
    if (!validTopic(key)) return 0;
    var event = {
      topic: key,
      payload: payload === undefined ? null : payload,
      source: (meta && meta.source) || "host",
      at: Date.now()
    };
    recent.push(event);
    while (recent.length > RECENT_MAX) recent.shift();
    var delivered = 0;
    registry.forEach(function (list, pattern) {
      if (!matches(pattern, key)) return;
      list.slice().forEach(function (entry) {
        try {
          entry.fn(event);
          delivered += 1;
        } catch (error) {
          if (window.console && console.warn) {
            console.warn("[HostBus] 订阅 " + pattern + " 处理 " + key + " 失败：", error); } } });
    });
    return delivered;
  }
  function history() {
    return recent.slice();
  }
  window.JzoBus = {
    on: on,
    emit: emit,
    matches: matches,
    validTopic: validTopic,
    history: history
  };
})();
