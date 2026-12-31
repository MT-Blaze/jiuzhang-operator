(function (global) {
  "use strict";
  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }
  function create(ctx) {
    var ui = global.JzoReactive.reactive({
      status: "等待宿主激活……",
      rows: [],          // [{key, text, html}]——列表唯一事实来源
      cardHtml: ""       // question.render 最近一次交出去的卡片（演示用）
    });
    function renderStatus() {
      if (!ctx.statusEl) return;
      ctx.statusEl.textContent = ui.status;
    }
    function renderRows() {
      if (!ctx.listEl) return;
      ctx.listEl.textContent = "";
      ui.rows.forEach(function (row) {
        var card = document.createElement("div");
        card.className = "item";
        if (row.html) card.innerHTML = escapeHtml(row.text ? row.text + " " : "") + row.html;
        else card.textContent = row.text;
        ctx.listEl.appendChild(card);
      });
    }
    global.JzoReactive.watch(function () {
      renderStatus();
      renderRows();
    });
    return {
      ui: ui,
      escapeHtml: escapeHtml
    };
  }
  global.JzoTemplateUi = { create: create };
})(window);
