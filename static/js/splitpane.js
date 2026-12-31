(function () {
  "use strict";
  var STORAGE_KEY = "jzo.workspace.layout.v1";
  var KEY_STEP = 8;
  var KEY_STEP_FAST = 32;
  var PANES = {
    side: {
      variable: "--sidebar-size",
      resizer: "side",
      axis: "x",
      sign: 1,
      min: 180,
      max: 480,
      fallback: 240,
      hiddenAttr: "data-side",
      label: "左栏宽度"
    },
    context: {
      variable: "--context-size",
      resizer: "context",
      axis: "x",
      sign: -1,
      min: 220,
      max: 520,
      fallback: 300,
      hiddenAttr: "data-ctx",
      label: "右栏宽度"
    },
    dock: {
      variable: "--dock-size",
      resizer: "dock",
      axis: "y",
      sign: -1,
      min: 96,
      max: 640,
      fallback: 190,
      hiddenAttr: "data-dock",
      label: "底栏高度"
    }
  };
  var page = document.querySelector(".ws-page");
  if (!page) return;
  var bus = window.JzoBus;
  var drag = null;
  var frameQueued = false;
  var pendingValue = 0;
  var pendingPane = null;
  function emit(topic, payload) {
    if (bus && typeof bus.emit === "function") bus.emit(topic, payload, { source: "splitpane" });
  }
  function isNumber(value) {
    return typeof value === "number" && isFinite(value);
  }
  function clamp(pane, value) {
    var max = pane.max;
    if (pane === PANES.dock) {
      var available = page.clientHeight - 240;
      if (available > pane.min) max = Math.min(pane.max, available);
    }
    return Math.round(Math.min(Math.max(value, pane.min), max));
  }
  function readSize(pane) {
    var raw = window.getComputedStyle(page).getPropertyValue(pane.variable);
    var value = parseFloat(raw);
    return isNumber(value) && value > 0 ? value : pane.fallback;
  }
  function writeSize(paneKey, value, options) {
    var pane = PANES[paneKey];
    if (!pane) return;
    var size = clamp(pane, value);
    page.style.setProperty(pane.variable, size + "px");
    syncAria(paneKey, size);
    if (options && options.persist) save();
    return size;
  }
  function syncAria(paneKey, size) {
    var pane = PANES[paneKey];
    var handle = document.querySelector('.ws-resizer[data-resize="' + pane.resizer + '"]');
    if (!handle) return;
    handle.setAttribute("aria-valuenow", String(Math.round(size)));
    handle.setAttribute("aria-valuemin", String(pane.min));
    handle.setAttribute("aria-valuemax", String(pane.max));
    handle.setAttribute("aria-valuetext", pane.label + " " + Math.round(size) + " 像素");
  }
  function currentSizes() {
    return {
      side: Math.round(readSize(PANES.side)),
      context: Math.round(readSize(PANES.context)),
      dock: Math.round(readSize(PANES.dock))
    };
  }
  function save() {
    try {
      var sizes = currentSizes();
      sizes.savedAt = new Date().toISOString();
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(sizes));
    } catch (error) {
    }
  }
  function load() {
    try {
      var raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return null;
      var data = JSON.parse(raw);
      if (!data || typeof data !== "object") return null;
      var sizes = {};
      Object.keys(PANES).forEach(function (key) {
        var value = parseFloat(data[key]);
        if (isNumber(value) && value > 0) sizes[key] = clamp(PANES[key], value); });
      return Object.keys(sizes).length ? sizes : null;
    } catch (error) {
      return null;
    }
  }
  function restore() {
    var sizes = load();
    if (!sizes) return false;
    Object.keys(sizes).forEach(function (key) {
      writeSize(key, sizes[key], {});
    });
    emit("layout.changed", { by: "restore", sizes: currentSizes() });
    return true;
  }
  function beginDrag(paneKey, event) {
    var pane = PANES[paneKey];
    if (!pane) return;
    if (page.getAttribute(pane.hiddenAttr) === "hidden") return;
    drag = {
      pane: paneKey,
      axis: pane.axis,
      sign: pane.sign,
      start: pane.axis === "x" ? event.clientX : event.clientY,
      size: readSize(pane)
    };
    pendingPane = paneKey;
    pendingValue = drag.size;
    page.setAttribute("data-resizing", paneKey);
    document.documentElement.classList.add("ws-dragging");
    if (pane.axis === "y") document.documentElement.classList.add("ws-drag-y");
    window.addEventListener("mousemove", onDragMove, true);
    window.addEventListener("mouseup", endDrag, true);
    window.addEventListener("blur", cancelDrag, true);
    event.preventDefault();
  }
  function onDragMove(event) {
    if (!drag) return;
    var current = drag.axis === "x" ? event.clientX : event.clientY;
    pendingValue = clamp(PANES[drag.pane], drag.size + (current - drag.start) * drag.sign);
    if (frameQueued) return;
    frameQueued = true;
    window.requestAnimationFrame(flushFrame);
  }
  function flushFrame() {
    frameQueued = false;
    if (!drag || !pendingPane) return;
    page.style.setProperty(PANES[pendingPane].variable, pendingValue + "px");
  }
  function endDrag() {
    if (!drag) return;
    var paneKey = drag.pane;
    drag = null;
    window.removeEventListener("mousemove", onDragMove, true);
    window.removeEventListener("mouseup", endDrag, true);
    window.removeEventListener("blur", cancelDrag, true);
    page.removeAttribute("data-resizing");
    document.documentElement.classList.remove("ws-dragging");
    document.documentElement.classList.remove("ws-drag-y");
    var size = writeSize(paneKey, pendingValue, { persist: true });
    pendingPane = null;
    emit("layout.changed", { by: "drag", pane: paneKey, value: size, sizes: currentSizes() });
  }
  function cancelDrag() {
    if (!drag) return;
    endDrag();
  }
  function onHandleKey(paneKey, event) {
    var pane = PANES[paneKey];
    if (!pane) return;
    var key = event.key;
    var horizontal = pane.axis === "x";
    var delta = 0;
    if (key === (horizontal ? "ArrowRight" : "ArrowDown")) delta = 1;
    else if (key === (horizontal ? "ArrowLeft" : "ArrowUp")) delta = -1;
    else if (key === "Home" || key === "Enter") {
      event.preventDefault();
      writeSize(paneKey, pane.fallback, { persist: true });
      emit("layout.changed", { by: "key", pane: paneKey, value: pane.fallback, sizes: currentSizes() });
      return;
    } else {
      return;
    }
    event.preventDefault();
    var step = event.shiftKey ? KEY_STEP_FAST : KEY_STEP;
    var next = writeSize(paneKey, readSize(pane) + delta * step * pane.sign, { persist: true });
    emit("layout.changed", { by: "key", pane: paneKey, value: next, sizes: currentSizes() });
  }
  function bindHandles() {
    var handles = document.querySelectorAll(".ws-resizer[data-resize]");
    for (var i = 0; i < handles.length; i += 1) {
      (function (handle) {
        var paneKey = handle.getAttribute("data-resize");
        handle.addEventListener("mousedown", function (event) {
          if (event.button !== 0) return;
          beginDrag(paneKey, event); });
        handle.addEventListener("keydown", function (event) {
          onHandleKey(paneKey, event); });
        handle.addEventListener("dblclick", function () {
          writeSize(paneKey, PANES[paneKey].fallback, { persist: true });
          emit("layout.changed", { by: "dblclick", pane: paneKey, sizes: currentSizes() });
          emit("region.dock", { text: PANES[paneKey].label + "已恢复默认。" }); });
        syncAria(paneKey, readSize(PANES[paneKey]));
      })(handles[i]);
    }
  }
  window.addEventListener("resize", function () {
    Object.keys(PANES).forEach(function (key) {
      var size = readSize(PANES[key]);
      var bounded = clamp(PANES[key], size);
      if (bounded !== Math.round(size)) writeSize(key, bounded, { persist: true });
    });
  });
  bindHandles();
  restore();
  window.JzoSplitPane = {
    sizes: currentSizes,
    set: function (paneKey, value) { return writeSize(paneKey, value, { persist: true }); }
  };
})();
