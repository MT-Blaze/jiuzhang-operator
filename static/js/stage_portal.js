/**
 * stage_portal.js —— 插件顶层 portal 的宿主侧实现（不铺蒙版、不接管整页）。
 *
 * stage.overlay 把整块面板钉成全屏并铺纸色底，等于临时接管整页；本模块只做三件事：
 *   1. 把当前插件面板 fixed 到视口（透明底，不盖底色）；
 *   2. 用 clip-path 只露出「原舞台矩形 ＋ 插件报来的浮层矩形」两块轮廓；
 *   3. 拖动中的整屏捕获阶段临时放开裁切（full:true），松手立即收回联合轮廓。
 * clip-path 之外的区域既不绘制也不吃指针事件，左栏插件栏、右栏辅助栏与底部运行日志
 * 照常可见可用。插件关板或页签休眠/重挂时由舞台调用 clear(tab) 原样收回。
 */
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

  /** 轮廓单矩形子路径：全部顺时针，非零填充下重叠即并集。 */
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
    // 浮层阴影与描边比板体略宽，裁切轮廓外扩一圈免得把阴影切出硬边。
    var BOARD_PAD = 64;

    /** 原舞台在视口里的位置：面板的父级 .ws-canvas-body 还在正常网格里。 */
    function stageRect(tab) {
      var panel = tab && tab.panel;
      var host = panel && panel.parentElement;
      var node = (host && typeof host.getBoundingClientRect === "function") ? host : panel;
      if (!node || typeof node.getBoundingClientRect !== "function") return null;
      var rect = node.getBoundingClientRect();
      return {
        left: rect.left, top: rect.top,
        width: rect.width, height: rect.height
      };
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
        // 插件可自带外扩量（payload.pad）：切题画板用默认 64 保阴影/描边；
        // 原卷蒙版传 0，裁切严格贴纸带外接框，不侵占左右插件栏/辅助栏。
        var pad = Number.isFinite(portal.pad) ? portal.pad : BOARD_PAD;
        parts.push(rectPath({
          left: board.left - pad,
          top: board.top - pad,
          width: board.width + pad * 2,
          height: board.height + pad * 2
        }));
      }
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
      // 舞台矩形变了（沉浸全屏退出/侧栏折叠）：把新矩形推给插件，钉位同步更新，
      // 不能继续钉在旧舞台上。只在 portal 仍开着时发。
      if (notify) {
        notify(tab, "stage.portal.stage", {
          stage: stageRect(tab),
          viewport: { width: window.innerWidth, height: window.innerHeight }
        });
      }
    }

    function watchStage(tab) {
      if (!window.ResizeObserver || !tab || !tab.panel || tab.portalObserver) return;
      var host = tab.panel.parentElement;
      if (!host) return;
      var observer = new window.ResizeObserver(function () {
        if (!tab.portal) {
          observer.disconnect();
          if (tab.portalObserver === observer) tab.portalObserver = null;
          return;
        }
        refresh(tab);
      });
      observer.observe(host);
      tab.portalObserver = observer;
    }

    function unwatchStage(tab) {
      if (tab && tab.portalObserver) {
        try { tab.portalObserver.disconnect(); } catch (error) { /* 已经断开 */ }
        tab.portalObserver = null;
      }
    }

    function clear(tab) {
      if (!tab) return;
      var had = Boolean(tab.portal);
      tab.portal = null;
      unwatchStage(tab);
      paint(tab);
      // 宿主退出 portal 时必须通知插件撤掉自己的根节点定位钉，避免插件帧在
      // on:false 回复丢失/迟到时永久停在旧舞台矩形（画布左侧留白、整块错位）。
      if (had && notify) notify(tab, "stage.portal.off", {});
    }

    function handle(tab, message, payload) {
      // 预检：只回答原舞台与视口矩形，不切面板、不动 clip，插件拿到坐标先装同步媒体钉。
      if (payload.on === true && payload.preflight === true) {
        if (replyHost) {
          replyHost(tab, message, true, {
            on: true,
            preflight: true,
            stage: stageRect(tab),
            viewport: { width: window.innerWidth, height: window.innerHeight }
          });
        }
        return;
      }
      if (payload.on !== true) {
        clear(tab);
        var off = stageRect(tab);
        if (replyHost) replyHost(tab, message, true, { on: false, stage: off });
        return;
      }
      var portal = tab.portal;
      if (!portal) portal = tab.portal = { full: false, board: null, pad: BOARD_PAD };
      portal.full = payload.full === true;
      if (payload.pad != null) {
        var rawPad = Number(payload.pad);
        portal.pad = Number.isFinite(rawPad) ? Math.max(0, Math.min(BOARD_PAD, rawPad)) : BOARD_PAD;
      }
      var board = sanitizeBoard(payload.board);
      if (board) portal.board = board;
      paint(tab);
      watchStage(tab);
      if (replyHost) {
        replyHost(tab, message, true, {
          on: true,
          stage: stageRect(tab),
          viewport: { width: window.innerWidth, height: window.innerHeight }
        });
      }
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
