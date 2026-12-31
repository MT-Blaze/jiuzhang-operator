(function (global) {
  "use strict";
  function number(value, fallback) {
    var n = Number(value);
    return isFinite(n) ? n : fallback;
  }
  function sanitizeBoard(board) {
    if (!board || typeof board !== "object") return null;
    return {
      left: number(board.left, 0),
      top: number(board.top, 0),
      width: Math.max(0, number(board.width, 0)),
      height: Math.max(0, number(board.height, 0))
    };
  }
  function rectPath(rect) {
    var x = Math.round(rect.left);
    var y = Math.round(rect.top);
    var w = Math.round(rect.width);
    var h = Math.round(rect.height);
    return "M " + x + " " + y + " H " + (x + w) + " V " + (y + h) + " H " + x + " Z";
  }
  function create(deps) {
    var replyHost = deps && typeof deps.replyHost === "function" ? deps.replyHost : null;
    var notify = deps && typeof deps.notify === "function" ? deps.notify : null;
    var BOARD_PAD = 64;
    function stageRect(tab) {
      var panel = tab && tab.panel;
      var host = panel && panel.parentElement;
      var node = (host && typeof host.getBoundingClientRect === "function") ? host : panel;
      if (!node || typeof node.getBoundingClientRect !== "function") return null;
      var rect = node.getBoundingClientRect();
      return {
        left: rect.left, top: rect.top,
        width: rect.width, height: rect.height };
    }
    function clipPathOf(tab) {
      var portal = tab && tab.portal;
      if (!portal) return "";
      if (portal.full) return "none";
      var parts = [];
      var stage = stageRect(tab);
      if (stage && stage.width > 0 && stage.height > 0) parts.push(rectPath(stage));
      var board = portal.board;
      if (board && board.width > 0 && board.height > 0) {
        var pad = Number.isFinite(portal.pad) ? portal.pad : BOARD_PAD;
        parts.push(rectPath({
          left: board.left - pad,
          top: board.top - pad,
          width: board.width + pad * 2,
          height: board.height + pad * 2 })); }
      return parts.length ? 'path("' + parts.join(" ") + '")' : "none";
    }
    function paint(tab) {
      if (!tab || !tab.panel) return;
      var on = Boolean(tab.portal);
      tab.panel.classList.toggle("ws-plugin-portal", on);
      tab.panel.style.clipPath = on ? clipPathOf(tab) : "";
    }
    function refresh(tab) {
      if (!tab || !tab.portal) return;
      paint(tab);
      if (notify) {
        notify(tab, "stage.portal.stage", {
          stage: stageRect(tab),
          viewport: { width: window.innerWidth, height: window.innerHeight } }); }
    }
    function watchStage(tab) {
      if (!window.ResizeObserver || !tab || !tab.panel || tab.portalObserver) return;
      var host = tab.panel.parentElement;
      if (!host) return;
      var observer = new window.ResizeObserver(function () {
        if (!tab.portal) {
          observer.disconnect();
          if (tab.portalObserver === observer) tab.portalObserver = null;
          return; }
        refresh(tab); });
      observer.observe(host);
      tab.portalObserver = observer;
    }
    function unwatchStage(tab) {
      if (tab && tab.portalObserver) {
        try { tab.portalObserver.disconnect(); } catch (error) { /* 已经断开 */ }
        tab.portalObserver = null; }
    }
    function clear(tab) {
      if (!tab) return;
      var had = Boolean(tab.portal);
      tab.portal = null;
      unwatchStage(tab);
      paint(tab);
      if (had && notify) notify(tab, "stage.portal.off", {});
    }
    function handle(tab, message, payload) {
      if (payload.on === true && payload.preflight === true) {
        if (replyHost) {
          replyHost(tab, message, true, {
            on: true,
            preflight: true,
            stage: stageRect(tab),
            viewport: { width: window.innerWidth, height: window.innerHeight } }); }
        return; }
      if (payload.on !== true) {
        clear(tab);
        var off = stageRect(tab);
        if (replyHost) replyHost(tab, message, true, { on: false, stage: off });
        return; }
      var portal = tab.portal;
      if (!portal) portal = tab.portal = { full: false, board: null, pad: BOARD_PAD };
      portal.full = payload.full === true;
      if (payload.pad != null) {
        var rawPad = Number(payload.pad);
        portal.pad = Number.isFinite(rawPad) ? Math.max(0, Math.min(BOARD_PAD, rawPad)) : BOARD_PAD; }
      var board = sanitizeBoard(payload.board);
      if (board) portal.board = board;
      paint(tab);
      watchStage(tab);
      if (replyHost) {
        replyHost(tab, message, true, {
          on: true,
          stage: stageRect(tab),
          viewport: { width: window.innerWidth, height: window.innerHeight } }); }
    }
    return {
      clear: clear,
      clipPath: clipPathOf,
      handle: handle,
      refresh: refresh,
      stageRect: stageRect
    };
  }
  global.JzoStagePortal = { create: create };
})(window);
