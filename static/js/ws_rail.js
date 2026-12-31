(function (global) {
  "use strict";
  function create(deps) {
    var dockToggle = deps.dockToggle;
  var wsPage = document.querySelector(".ws-page");
  // 跨断点时必须重算：窄屏收起的抽屉拖宽到桌面会留下「轨道已收起、属性仍写 open」
  var mqMobile = window.matchMedia("(max-width: 768px)");
  var openSidebarBtn = document.getElementById("wsOpenSidebar");
  var openCtxBtn = document.getElementById("wsOpenCtx");
  function sideOpen() {
    return !!wsPage && wsPage.getAttribute("data-side") === "open";
  }
  function paintRailButton(btn, open, name) {
    if (!btn) return;
    var action = open ? "隐藏" : "显示";
    btn.setAttribute("aria-expanded", String(open));
    btn.setAttribute("aria-label", action + name);
    btn.setAttribute("data-tip", action + name);
  }
  function setSide(open) {
    if (!wsPage) return;
    wsPage.setAttribute("data-side", open ? "open" : "hidden");
    paintRailButton(openSidebarBtn, open, "侧边栏");
  }
  function ctxOpen() {
    return !!wsPage && wsPage.getAttribute("data-ctx") === "open";
  }
  function immersiveOn() {
    return !!wsPage && wsPage.getAttribute("data-immersive") === "on";
  }
  function toggleRail() {
    if (!wsPage) return;
    if (immersiveOn()) {
      var shown = wsPage.getAttribute("data-immersive-rail") === "on";
      if (shown) wsPage.removeAttribute("data-immersive-rail");
      else wsPage.setAttribute("data-immersive-rail", "on");
      return;
    }
    setSide(!sideOpen());
  }
  function setCtx(open) {
    if (!wsPage) return;
    wsPage.setAttribute("data-ctx", open ? "open" : "hidden");
    paintRailButton(openCtxBtn, open, "辅助栏");
  }
  var ctxUserWantsOpen = false;  // 老师手动拨过的偏好
  var ctxTouched = false;        // 手动拨过没有
  var ctxAutoOpened = false;     // 当前这次展开是不是插件自动拉的
  var CTX_WANT_KEY = "jzo.ws.ctx.want";
  function readCtxWant() {
    try {
      return window.localStorage.getItem(CTX_WANT_KEY);
    } catch (e) {
      return null;  // 隐私模式/存储被禁：静默退回内存偏好
    }
  }
  function writeCtxWant(open) {
    try {
      window.localStorage.setItem(CTX_WANT_KEY, open ? "1" : "0");
    } catch (e) { /* 存储不可用就只记内存，绝不抛错 */ }
  }
  var savedCtxWant = readCtxWant();
  if (savedCtxWant === "1" || savedCtxWant === "0") {
    ctxTouched = true;
    ctxUserWantsOpen = savedCtxWant === "1";
  }
  function autoOpenCtx() {
    if (!wsPage || ctxOpen() || mqMobile.matches) return;
    if (ctxTouched && !ctxUserWantsOpen) return;
    ctxAutoOpened = true;
    setCtx(true);
  }
  /**
   * 进入审核台的一次性展开：老师手动收过后不再被常规自动逻辑弹开，
   * 但真的点进某批审核时辅助栏要跟着出来；不写老师的手动偏好。
   */
  function revealCtxForReview() {
    if (!wsPage || ctxOpen() || mqMobile.matches) return;
    ctxAutoOpened = true;
    setCtx(true);
  }
  function collapseCtxIfAuto() {
    if (!wsPage || !ctxOpen() || !ctxAutoOpened) return;
    ctxAutoOpened = false;
    setCtx(false);
  }
  function dockOpen() {
    return !!wsPage && wsPage.getAttribute("data-dock") === "open";
  }
  function setDock(open) {
    if (!wsPage) return;
    wsPage.setAttribute("data-dock", open ? "open" : "hidden");
    if (dockToggle) {
      dockToggle.setAttribute("aria-expanded", String(open));
      dockToggle.textContent = open ? "折叠" : "展开";
    }
  }
  if (openSidebarBtn) {
    openSidebarBtn.addEventListener("click", function () {
      toggleRail();
    });
  }
  function manualCtx(open) {
    ctxTouched = true;
    ctxUserWantsOpen = open;
    ctxAutoOpened = false;
    writeCtxWant(open);
    setCtx(open);
  }
  if (openCtxBtn) {
    openCtxBtn.addEventListener("click", function () {
      manualCtx(!ctxOpen());
    });
  }
  if (dockToggle) {
    dockToggle.addEventListener("click", function () {
      setDock(!dockOpen());
    });
  }
  setSide(!mqMobile.matches);
  setCtx(false);
  setDock(!mqMobile.matches);
  function onBreakpoint(matched) {
    setSide(!matched);
    setDock(!matched);
    setCtx(!matched && ctxTouched && ctxUserWantsOpen);
    if (matched) ctxAutoOpened = false;
  }
  if (typeof mqMobile.addEventListener === "function") {
    mqMobile.addEventListener("change", function (e) { onBreakpoint(e.matches); });
  } else if (typeof mqMobile.addListener === "function") {
    mqMobile.addListener(function (e) { onBreakpoint(e.matches); });
  }
    return {
      autoOpenCtx: autoOpenCtx,
      collapseCtxIfAuto: collapseCtxIfAuto,
      revealCtxForReview: revealCtxForReview,
      ctxOpen: ctxOpen,
      dockOpen: dockOpen,
      immersiveOn: immersiveOn,
      mqMobile: mqMobile,
      onBreakpoint: onBreakpoint,
      openCtxBtn: openCtxBtn,
      openCtx: function () { manualCtx(true); },
      openSidebarBtn: openSidebarBtn,
      setCtx: setCtx,
      setDock: setDock,
      setSide: setSide,
      sideOpen: sideOpen,
      toggleRail: toggleRail,
      wsPage: wsPage,
    };
  }
  global.JzoWsRail = { create: create };
})(window);
