(function (global) {
  "use strict";
  function create(deps) {
  var DRAFT_NS = "jzo.draft.";
  var DRAFT_KEY_RE = /^[A-Za-z0-9_.:-]{1,80}$/;
  var DRAFT_MAX_CHARS = 200000;
  var DRAFT_TTL_MS = 14 * 24 * 60 * 60 * 1000;   // 两周没来取的草稿算陈旧，随写随清
  var DRAFT_BOX_MAX = 60;                        // 每箱最多 60 槽，超了丢最旧的
  var DRAFT_WS_RE = /^[A-Za-z0-9_-]{1,40}$/;
  var DRAFT_BOXED_HEAD_RE = /^(default|ws_[A-Za-z0-9_-]{4,})\./;
  var draftWorkspace = "";                       // 当前工作区 id；没拿到之前一槽都不碰
  var draftBoxReady = null;
  function draftPrefix(workspaceId) {
    return DRAFT_NS + workspaceId + ".";
  }
  function draftSlot(pluginId, key) {
    return draftPrefix(draftWorkspace) + pluginId + "." + key;
  }
  function draftBoxUnknown() {
    return { ok: false, reason: "工作区身份未就绪，草稿箱未开放" };
  }
  function draftEachSlot(workspaceId, visit) {
    var prefix = draftPrefix(workspaceId);
    var slots = [];
    for (var i = 0; i < window.localStorage.length; i += 1) {
      var slot = window.localStorage.key(i);
      if (slot && slot.indexOf(prefix) === 0) slots.push(slot);
    }
    slots.forEach(visit);
    return slots.length;
  }
  function draftUnwrap(text) {
    var parsed = JSON.parse(text);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)
      && typeof parsed.saved_at === "number" && "value" in parsed) return parsed;
    return { saved_at: 0, value: parsed };
  }
  function sweepDraftBox() {
    if (!draftWorkspace) return 0;
    var now = Date.now();
    var alive = [];
    var removed = 0;
    draftEachSlot(draftWorkspace, function (slot) {
      var stamp = 0;
      try {
        var text = window.localStorage.getItem(slot);
        if (!text) return;
        stamp = draftUnwrap(text).saved_at;
      } catch (error) {
        window.localStorage.removeItem(slot);
        removed += 1;
        return; }
      if (stamp && now - stamp > DRAFT_TTL_MS) {
        window.localStorage.removeItem(slot);
        removed += 1;
        return; }
      alive.push({ slot: slot, saved_at: stamp });
    });
    if (alive.length <= DRAFT_BOX_MAX) return removed;
    alive.sort(function (a, b) { return a.saved_at - b.saved_at; });
    var drop = alive.length - DRAFT_BOX_MAX;
    for (var i = 0; i < drop; i += 1) {
      window.localStorage.removeItem(alive[i].slot);
      removed += 1;
    }
    return removed;
  }
  function migrateLegacyDrafts(workspaceId) {
    var target = draftPrefix(workspaceId);
    var slots = [];
    for (var i = 0; i < window.localStorage.length; i += 1) {
      var slot = window.localStorage.key(i);
      if (!slot || slot.indexOf(DRAFT_NS) !== 0 || slot.indexOf(target) === 0) continue;
      if (DRAFT_BOXED_HEAD_RE.test(slot.slice(DRAFT_NS.length))) continue;
      if (slot.slice(DRAFT_NS.length).indexOf(".") < 0) continue;
      slots.push(slot);
    }
    slots.forEach(function (slot) {
      var next = target + slot.slice(DRAFT_NS.length);
      var text = window.localStorage.getItem(slot);
      if (text && !window.localStorage.getItem(next)) window.localStorage.setItem(next, text);
      window.localStorage.removeItem(slot);
    });
    return slots.length;
  }
  function resolveDraftBox() {
    if (draftBoxReady) return draftBoxReady;
    draftBoxReady = fetch("/api/settings", { cache: "no-store" })
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (data) {
        var id = data && typeof data.workspace_id === "string" ? data.workspace_id : "";
        if (!DRAFT_WS_RE.test(id)) return "";
        draftWorkspace = id;
        try {
          migrateLegacyDrafts(id);
          sweepDraftBox();
        } catch (error) { }
        return id; })
      .catch(function () { return ""; });
    return draftBoxReady;
  }
  resolveDraftBox();   // 页签挂载前先把箱子落到哪个区问清楚，插件第一次 draft.load 就不用等
  function saveDraft(pluginId, key, value) {
    if (!DRAFT_KEY_RE.test(key)) return { ok: false, reason: "草稿键不合法" };
    if (!draftWorkspace) return draftBoxUnknown();
    var slot = draftSlot(pluginId, key);
    try {
      if (value === null || value === undefined) {
        window.localStorage.removeItem(slot);
        return { ok: true, cleared: true }; }
      var envelope = { saved_at: Date.now(), value: value };
      var text = JSON.stringify(envelope);
      if (text.length > DRAFT_MAX_CHARS) return { ok: false, reason: "草稿过大，未保存" };
      window.localStorage.setItem(slot, text);
      sweepDraftBox();
      return { ok: true, saved_at: envelope.saved_at };
    } catch (error) {
      return { ok: false, reason: String(error && error.name || "存储失败") };
    }
  }
  function loadDraft(pluginId, key) {
    if (!DRAFT_KEY_RE.test(key)) return { ok: false, reason: "草稿键不合法" };
    if (!draftWorkspace) return draftBoxUnknown();
    try {
      var text = window.localStorage.getItem(draftSlot(pluginId, key));
      return { ok: true, value: text ? draftUnwrap(text).value : null };
    } catch (error) {
      return { ok: false, reason: String(error && error.name || "读取失败") };
    }
  }
    return {
      DRAFT_BOXED_HEAD_RE: DRAFT_BOXED_HEAD_RE,
      DRAFT_BOX_MAX: DRAFT_BOX_MAX,
      DRAFT_KEY_RE: DRAFT_KEY_RE,
      DRAFT_MAX_CHARS: DRAFT_MAX_CHARS,
      DRAFT_NS: DRAFT_NS,
      DRAFT_TTL_MS: DRAFT_TTL_MS,
      DRAFT_WS_RE: DRAFT_WS_RE,
      draftBoxReady: draftBoxReady,
      draftBoxUnknown: draftBoxUnknown,
      draftEachSlot: draftEachSlot,
      draftPrefix: draftPrefix,
      draftSlot: draftSlot,
      draftUnwrap: draftUnwrap,
      draftWorkspace: draftWorkspace,
      loadDraft: loadDraft,
      migrateLegacyDrafts: migrateLegacyDrafts,
      resolveDraftBox: resolveDraftBox,
      saveDraft: saveDraft,
      sweepDraftBox: sweepDraftBox,
    };
  }
  global.JzoStageDraft = { create: create };
})(window);
