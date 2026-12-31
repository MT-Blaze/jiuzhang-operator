(function (global) {
  "use strict";
  function create(deps) {
    var dock = deps.dock;
    var bizDock = deps.bizDock || dock;
    var frames = [];
    if (typeof window.addEventListener === "function") {
      window.addEventListener("message", function (event) {
        if (event.origin !== window.location.origin) return;
        var data = event.data;
        if (!data || data.jzo !== "dict.ops") return;
        var known = frames.some(function (view) {
          return view.frame && view.frame.isConnected && view.frame.contentWindow === event.source; });
        if (!known) return;
        bizDock(String(data.text || ""), String(data.topic || "dict.api"), String(data.level || "")); });
    }
    function viewOf(tab) {
      var view = tab.dictView;
      if (!view) return null;
      if (view.layer.parentNode === tab.panel) return view;
      tab.dictView = null;
      return null;
    }
    function build(tab, target) {
      var layer = document.createElement("div");
      layer.className = "ws-dict-inplace";
      layer.hidden = true;
      var frame = document.createElement("iframe");
      frame.className = "ws-dict-inplace-frame";
      frame.setAttribute("title", target.title);
      frame.setAttribute("loading", "lazy");
      frame.src = target.src;
      layer.appendChild(frame);
      tab.panel.appendChild(layer);
      var view = { layer: layer, frame: frame, token: "", cat: "", sub: "" };
      tab.dictView = view;
      frames.push(view);
      return view;
    }
    function route(view, target) {
      if (view.cat === target.cat && view.sub === target.sub) return;
      view.cat = target.cat;
      view.sub = target.sub;
      view.frame.setAttribute("title", target.title);
      var win = view.frame.contentWindow;
      var api = win && win.DcEmbedded;
      if (api && typeof api.go === "function") {
        api.go(target.cat, target.sub);
        return; }
      view.frame.src = target.src;
    }
    function paint(tab, view, on) {
      view.layer.hidden = !on;
      if (tab.frame) tab.frame.hidden = on;
    }
    function toggle(tab, target) {
      var view = viewOf(tab);
      if (view && !view.layer.hidden && view.token === target.token) {
        paint(tab, view, false);
        dock("已收起「" + target.title + "」，画布回到数据看板。", "stage.dict.closed");
        return { active: false, key: target.key, title: target.title }; }
      if (!view) view = build(tab, target);
      else route(view, target);
      view.token = target.token;
      paint(tab, view, true);
      dock("已在画布原地打开「" + target.title + "」，再点一次该标签即返回看板。", "stage.dict.opened");
      return { active: true, key: target.key, title: target.title };
    }
    function applyGlobals(tab, globals) {
      var view = viewOf(tab);
      if (!view) return false;
      var frame = view.frame;
      var api = frame.contentWindow && frame.contentWindow.DcGlobals;
      if (api && typeof api.apply === "function") {
        api.apply(globals);
        return true; }
      frame.addEventListener("load", function once() {
        frame.removeEventListener("load", once);
        var next = frame.contentWindow && frame.contentWindow.DcGlobals;
        if (next && typeof next.apply === "function") next.apply(globals); });
      return true;
    }
    return { toggle: toggle, applyGlobals: applyGlobals };
  }
  global.JzoStageDictView = { create: create };
})(window);
