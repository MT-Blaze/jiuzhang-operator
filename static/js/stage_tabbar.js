(function (global) {
  "use strict";
  function create(deps) {
    var TAB_GROUP_MIN = deps.TAB_GROUP_MIN;
    var TAB_OVERFLOW = deps.TAB_OVERFLOW;
    var UNGROUPED_KEY = deps.UNGROUPED_KEY;
    var dock = deps.dock;
    var liveFrames = deps.liveFrames;
    var notify = deps.notify;
    var orderPluginTabs = deps.orderPluginTabs;
    var stageState = deps.stageState;
    var tabsEl = deps.tabsEl;
  function groupKeyOf(tab) {
    var folder = String((tab.plugin && tab.plugin.folder_id) || "");
    return folder || UNGROUPED_KEY;
  }
  function groupTitle(key) {
    if (key === UNGROUPED_KEY) return "未分组";
    for (var i = 0; i < stageState.groupTree.length; i += 1) {
      var node = stageState.groupTree[i];
      if (node && node.kind === "folder" && node.id === key) {
        return String(node.name || "未命名文件夹"); }
    }
    return "分组";
  }
  function setSidebarTree(tree) {
    stageState.groupTree = Array.isArray(tree) ? tree : [];
    Object.keys(stageState.holders).forEach(function (key) {
      var label = stageState.holders[key].btn.querySelector(".ws-tab-label");
      if (label) label.textContent = groupTitle(key);
    });
    orderPluginTabs();
  }
  function groupHolder(key) {
    var holder = stageState.holders[key];
    if (holder) return holder;
    var chip = document.createElement("div");
    chip.className = "ws-tab-group";
    chip.setAttribute("data-group", key);
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ws-tab ws-tab-group-chip";
    btn.setAttribute("aria-expanded", "false");
    var label = document.createElement("span");
    label.className = "ws-tab-label";
    label.textContent = groupTitle(key);
    var count = document.createElement("span");
    count.className = "ws-tab-count";
    count.setAttribute("aria-hidden", "true");
    var caret = document.createElement("span");
    caret.className = "ws-tab-caret";
    caret.setAttribute("aria-hidden", "true");
    caret.textContent = "\u25be";
    btn.appendChild(label);
    btn.appendChild(count);
    btn.appendChild(caret);
    var list = document.createElement("div");
    list.className = "ws-tab-group-list";
    list.setAttribute("role", "group");
    list.setAttribute("data-group", key);
    list.hidden = true;
    btn.addEventListener("click", function () { toggleGroup(key); });
    chip.appendChild(btn);
    chip.appendChild(list);
    holder = { chip: chip, btn: btn, list: list, count: count, label: label };
    stageState.holders[key] = holder;
    return holder;
  }
  function collapse(key) {
    var holder = stageState.holders[key];
    if (!holder) return;
    holder.list.hidden = true;
    holder.btn.setAttribute("aria-expanded", "false");
    holder.btn.setAttribute("aria-haspopup", "false");
    if (stageState.expandedKey === key) stageState.expandedKey = "";
  }
  function toggleGroup(key) {
    var holder = stageState.holders[key];
    if (!holder) return;
    if (stageState.expandedKey === key) {
      collapse(key);
      return;
    }
    Object.keys(stageState.holders).forEach(function (other) { collapse(other); });
    stageState.expandedKey = key;
    placeGroupList(holder);
    holder.list.hidden = false;
    holder.btn.setAttribute("aria-expanded", "true");
    holder.btn.setAttribute("aria-haspopup", "true");
    var first = holder.list.querySelector(".ws-tab");
    if (first && typeof first.focus === "function") first.focus();
  }
  function placeGroupList(holder) {
    var rect = holder.btn.getBoundingClientRect();
    var width = Math.max(180, Math.min(280, rect.width + 60));
    var left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
    holder.list.style.left = Math.round(left) + "px";
    holder.list.style.top = Math.round(rect.bottom + 4) + "px";
    holder.list.style.width = Math.round(width) + "px";
    holder.list.style.maxHeight = Math.max(120, window.innerHeight - rect.bottom - 16) + "px";
  }
  // 摊开的下拉是「临时态」：点别处就收，不许一直盖着页签栏
  document.addEventListener("click", function (event) {
    if (!stageState.expandedKey) return;
    var holder = stageState.holders[stageState.expandedKey];
    if (holder && event.target && holder.chip.contains(event.target)) return;
    collapse(stageState.expandedKey);
  });
  /** 从下拉里点开一页就收摊：菜单一直盖着页签栏，后面的页签一个都点不到。 */
  function dismissGroup(tab) {
    var parent = tab && tab.button ? tab.button.parentNode : null;
    if (!parent || !parent.classList || !parent.classList.contains("ws-tab-group-list")) return;
    collapse(parent.getAttribute("data-group") || "");
  }
  function slideTabs(step) {
    if (!tabsEl) return;
    var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (typeof tabsEl.scrollBy === "function") {
      tabsEl.scrollBy({ left: step * 140, behavior: reduce ? "auto" : "smooth" });
    } else {
      tabsEl.scrollLeft += step * 140;
    }
  }
  function ensureScrollButtons() {
    if (stageState.scrollBtns || !tabsEl || !tabsEl.parentNode) return;
    var wrap = tabsEl.parentNode;
    function make(dir, text, aria) {
      var button = document.createElement("button");
      button.type = "button";
      button.className = "ws-tab-scroll-btn";
      button.textContent = text;
      button.setAttribute("aria-label", aria);
      button.addEventListener("click", function () { slideTabs(dir); });
      return button;
    }
    var left = make(-1, "\u2039", "页签栏向左滚");
    var right = make(1, "\u203a", "页签栏向右滚");
    wrap.insertBefore(left, tabsEl);
    wrap.appendChild(right);
    tabsEl.addEventListener("wheel", function (event) {
      if (!stageState.scrollBtns || stageState.scrollBtns.right.hidden) return;
      var delta = Math.abs(event.deltaY) > Math.abs(event.deltaX) ? event.deltaY : event.deltaX;
      if (!delta) return;
      event.preventDefault();
      tabsEl.scrollLeft += delta;
    }, { passive: false });
    tabsEl.addEventListener("scroll", function () { paintOverflowBar(); });
    window.addEventListener("resize", function () { paintOverflowBar(); });
    stageState.scrollBtns = { left: left, right: right };
  }
  function paintOverflowBar(many) {
    var page = document.querySelector(".ws-page");
    if (!page || !tabsEl) return;
    var isMany = typeof many === "boolean"
      ? many
      : stageState.tabs.filter(function (tab) { return tab.kind === "plugin"; }).length > TAB_OVERFLOW;
    if (isMany) page.classList.add("ws-tabs-many");
    else page.classList.remove("ws-tabs-many");
    ensureScrollButtons();
    if (!stageState.scrollBtns) return;
    var needs = isMany && tabsEl.scrollWidth > tabsEl.clientWidth + 1;
    stageState.scrollBtns.left.hidden = !needs;
    stageState.scrollBtns.right.hidden = !needs;
  }
  function renderTabBar(orderedPluginTabs, many) {
    if (!tabsEl) return;
    var buckets = [];
    var byKey = {};
    orderedPluginTabs.forEach(function (tab) {
      if (!tab.button) return;
      var key = many ? groupKeyOf(tab) : "";
      if (!byKey[key]) {
        byKey[key] = { key: key, members: [] };
        buckets.push(byKey[key]); }
      byKey[key].members.push(tab);
    });
    stageState.tabs.forEach(function (tab) {
      if (tab.kind === "plugin" || !tab.button) return;
      if (tab.button.parentNode !== tabsEl) tabsEl.appendChild(tab.button);
    });
    var alive = {};
    buckets.forEach(function (bucket) {
      if (!many || bucket.members.length < TAB_GROUP_MIN) {
        bucket.members.forEach(function (tab) {
          if (tab.button.parentNode !== tabsEl) tabsEl.appendChild(tab.button);
          tab.button.classList.remove("ws-tab-in-group"); });
        return; }
      var holder = groupHolder(bucket.key);
      alive[bucket.key] = true;
      holder.count.textContent = String(bucket.members.length);
      if (holder.chip.parentNode !== tabsEl) tabsEl.appendChild(holder.chip);
      bucket.members.forEach(function (tab) {
        if (tab.button.parentNode !== holder.list) holder.list.appendChild(tab.button);
        tab.button.classList.add("ws-tab-in-group"); });
    });
    Object.keys(stageState.holders).forEach(function (key) {
      if (alive[key]) return;
      var holder = stageState.holders[key];
      if (holder.chip.parentNode) holder.chip.parentNode.removeChild(holder.chip);
      delete stageState.holders[key];
    });
    Object.keys(stageState.holders).forEach(function (key) {
      if (key !== stageState.expandedKey) collapse(key);
    });
    paintGroupStates();
  }
  function paintGroupStates() {
    Object.keys(stageState.holders).forEach(function (key) {
      var holder = stageState.holders[key];
      var members = stageState.tabs.filter(function (tab) {
        return tab.kind === "plugin" && groupKeyOf(tab) === key; });
      var current = members.filter(function (tab) { return tab.key === stageState.activeKey; })[0];
      holder.btn.classList.toggle("is-active", Boolean(current));
      holder.btn.title = current
        ? "组：" + groupTitle(key) + "（当前页：" + current.title + "）"
        : "组：" + groupTitle(key);
    });
  }
  function toggleImmersive(key) {
    if (stageState.immersiveKey === key) {
      setImmersive(false, "");
      return;
    }
    setImmersive(true, key);
    dock("沉浸全屏：左栏已收起、浏览器地址栏退场；右栏与输出日志照旧。"
      + "再双击该页签或按 Esc 退出。", "stage.immersive");
  }
  function setImmersive(on, key) {
    stageState.immersiveKey = on ? key : "";
    var page = document.querySelector(".ws-page");
    if (page) {
      page.removeAttribute("data-immersive-rail");
      if (on) page.setAttribute("data-immersive", "on");
      else page.removeAttribute("data-immersive");
    }
    var root = document.documentElement;
    if (on && !document.fullscreenElement && typeof root.requestFullscreen === "function") {
      try {
        var asking = root.requestFullscreen();
        if (asking && typeof asking.catch === "function") asking.catch(function () {});
      } catch (error) { }
    } else if (!on && document.fullscreenElement && typeof document.exitFullscreen === "function") {
      try {
        var leaving = document.exitFullscreen();
        if (leaving && typeof leaving.catch === "function") leaving.catch(function () {});
      } catch (error) { }
    }
  }
  function exitImmersive(via) {
    if (!stageState.immersiveKey) return;
    setImmersive(false, "");
    dock("已退出沉浸全屏（" + via + "）。", "stage.immersive");
  }
  document.addEventListener("fullscreenchange", function () {
    if (document.fullscreenElement) return;
    exitImmersive("Esc");
  });
  document.addEventListener("keydown", function (event) {
    if (!stageState.immersiveKey || event.key !== "Escape" || event.ctrlKey
      || event.metaKey || event.altKey || event.shiftKey) return;
    if (document.querySelector(".ws-dialog-backdrop")) return;   // 弹窗还要用 Esc 关掉，别抢
    exitImmersive("Esc");
  });
  function weightOf(tab) {
    var stage = tab.plugin && tab.plugin.stage;
    return stage && stage.weight === "light" ? "light" : "heavy";
  }
  function heavyLiveFrames() {
    return liveFrames().filter(function (tab) { return weightOf(tab) === "heavy"; });
  }
  function applySleepPolicy() {
    stageState.tabs.forEach(function (tab) {
      if (tab.kind !== "plugin" || tab.state !== "live" || weightOf(tab) !== "light") return;
      var background = tab.key !== stageState.activeKey;
      if (background && !tab.suspended) {
        tab.suspended = true;
        notify(tab, "plugin.suspend", { reason: "background" });
      } else if (!background && tab.suspended) {
        tab.suspended = false;
        notify(tab, "plugin.resume", { reason: "foreground" }); }
    });
  }
  function pushParams(tab) {
    var snapshot = window.JzoUiState && typeof window.JzoUiState.snapshot === "function"
      ? window.JzoUiState.snapshot()
      : null;
    if (snapshot) notify(tab, "ui.params.changed", snapshot);
  }
  function hydrateConsole(key) {
    if (key !== "console") return;
    var frame = document.getElementById("wsConsoleFrame");
    if (frame && (!frame.getAttribute("src") || frame.getAttribute("src") === "about:blank")) {
      frame.setAttribute("src", "/settings?embedded=1");
    }
  }
    return {
      applySleepPolicy: applySleepPolicy,
      collapse: collapse,
      dismissGroup: dismissGroup,
      ensureScrollButtons: ensureScrollButtons,
      exitImmersive: exitImmersive,
      groupHolder: groupHolder,
      groupKeyOf: groupKeyOf,
      groupTitle: groupTitle,
      heavyLiveFrames: heavyLiveFrames,
      hydrateConsole: hydrateConsole,
      paintGroupStates: paintGroupStates,
      paintOverflowBar: paintOverflowBar,
      placeGroupList: placeGroupList,
      pushParams: pushParams,
      renderTabBar: renderTabBar,
      setImmersive: setImmersive,
      setSidebarTree: setSidebarTree,
      slideTabs: slideTabs,
      toggleGroup: toggleGroup,
      toggleImmersive: toggleImmersive,
      weightOf: weightOf,
    };
  }
  global.JzoStageTabbar = { create: create };
})(window);
