(function (global) {
  "use strict";
  function create(deps) {
    var ID_RE = deps.ID_RE;
    var EXAM_POINT_ID_RE = deps.EXAM_POINT_ID_RE;
    var bankProviderBase = deps.bankProviderBase;
    var emit = deps.emit;
    var fetchJson = deps.fetchJson;
    var filterValue = deps.filterValue;
    var intValue = deps.intValue;
    var noteBasketChange = deps.noteBasketChange;
    var plainObject = deps.plainObject;
    var replyHost = deps.replyHost;
    var sourceList = deps.sourceList;
    var textValue = deps.textValue;
    var withWriteToken = deps.withWriteToken;
  function relayIngest(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var pluginId = ctx.pluginId, base = ctx.base, sharedBase = ctx.sharedBase;
    var done = ctx.done, fail = ctx.fail, failWith = ctx.failWith;
    var emitPendingUpdated = ctx.emitPendingUpdated;
    if (method !== "ingest.files") return false;
    if (method === "ingest.files") {
      var ingestPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (ingestPermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能往中转站塞文件" });
        return true; }
      var incoming = payload.files;
      if (!Array.isArray(incoming) || !incoming.length) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "缺少待解析的文件数组" });
        return true; }
      var prepared = [];
      var oversized = [];
      for (var i = 0; i < incoming.length; i += 1) {
        var entry = plainObject(incoming[i]);
        var fileName = textValue(entry, "name", 120);
        var fileUrl = typeof entry.data_url === "string" ? entry.data_url : "";
        if (!fileName || !fileUrl) continue;
        if (fileUrl.length > 48 * 1024 * 1024) {
          oversized.push(fileName);
          continue; }
        var fileMtime = Number(entry.file_mtime);
        if (!isFinite(fileMtime) || fileMtime <= 0) fileMtime = 0;
        prepared.push({ name: fileName, data_url: fileUrl,
          file_mtime: fileMtime, meta: plainObject(entry.meta) }); }
      if (!prepared.length) {
        var noFileMessage = oversized.length
          ? "文件超过 48 MB 上限，没有可解析的文件：" + oversized.slice(0, 5).join("、")
            + (oversized.length > 5 ? " 等 " + oversized.length + " 个" : "")
          : "没有可解析的文件";
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: noFileMessage });
        return true; }
      var oversizedNote = "";
      if (oversized.length) {
        oversizedNote = "以下文件超过 48 MB 上限，没收：" + oversized.slice(0, 5).join("、")
          + (oversized.length > 5 ? " 等 " + oversized.length + " 个" : "");
      }
      var intake = window.JzoIntake;
      if (!intake || typeof intake.ingestEntries !== "function") {
        replyHost(tab, message, false, { code: "HOST_MISSING", message: "宿主没有录入通道" });
        return true; }
      var layoutEngine = textValue(payload, "layout_engine", 16) || "auto";
      var recognizeEngine = textValue(payload, "recognize_engine", 16)
        || textValue(payload, "channel", 16) || "auto";
      var parseWorkers = Number(payload.parse_workers);
      if ([1, 2, 4, 8].indexOf(parseWorkers) < 0) parseWorkers = 1;
      intake.ingestEntries(prepared, {
        silent: true,
        layout_engine: layoutEngine,
        recognize_engine: recognizeEngine,
        parse_workers: parseWorkers
      }).then(function (result) {
        if (oversizedNote && result && typeof result === "object") {
          result.warnings = (Array.isArray(result.warnings) ? result.warnings : [])
            .concat([oversizedNote]);
        }
        emitPendingUpdated("ingest", (result && result.saved_ids) || [], result);
        done(result);
      }, fail);
      return true;
    }
    return false;
  }
  function relayBank(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var base = ctx.base, sharedBase = ctx.sharedBase;
    var done = ctx.done, fail = ctx.fail;
    if (method.indexOf("bank.") !== 0) return false;
    if (method === "bank.engine_meta") {
      fetchJson("/api/bank/engine/meta").then(done, fail);
      return true;
    }
    if (method === "bank.engine_knowledge") {
      var engineParams = new URLSearchParams();
      var engineQuery = textValue(payload, "q", 100);
      if (engineQuery) engineParams.set("q", engineQuery);
      engineParams.set("limit", String(intValue(payload, "limit", 20, 1, 200)));
      engineParams.set("offset", String(intValue(payload, "offset", 0, 0, 1000000)));
      var engineSubject = intValue(payload, "subject_id", 0, 0, 9999);
      if (engineSubject) engineParams.set("subject_id", String(engineSubject));
      fetchJson("/api/bank/engine/knowledge-points?" + engineParams.toString()).then(done, fail);
      return true;
    }
    if (method === "bank.engine_create") {
      var enginePermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (enginePermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能写入题库" });
        return true; }
      var engineQuestion = payload.question;
      if (!engineQuestion || typeof engineQuestion !== "object" || Array.isArray(engineQuestion)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "缺少待写入的 question 对象" });
        return true; }
      withWriteToken("/api/bank/engine/questions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(engineQuestion)
      }).then(function (result) {
        emit("system.question_updated", {
          action: "create",
          id: result && result.id,
          pluginId: tab.plugin.id });
        done(result);
      }, fail);
      return true;
    }
    if (method === "bank.update") {
      var writePermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (writePermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能修改题库" });
        return true; }
      var targetId = textValue(payload, "id", 80);
      if (!ID_RE.test(targetId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "待修改的题目 id 不合法" });
        return true; }
      var patch = payload.question;
      if (!patch || typeof patch !== "object" || Array.isArray(patch)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "缺少待写入的 question 对象" });
        return true; }
      var updateSources = sourceList(payload);
      if (!updateSources.ok) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: updateSources.message });
        return true; }
      var updateBody = { question: patch };
      if (updateSources.items !== undefined) updateBody.sources = updateSources.items;
      withWriteToken(
        bankProviderBase() + "/questions/"
          + encodeURIComponent(targetId),
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(updateBody) }
      ).then(function (result) {
        emit("system.question_updated", {
          action: "update",
          id: result && result.id,
          pluginId: tab.plugin.id });
        done(result);
      }, fail);
      return true;
    }
    if (method === "bank.stats") {
      fetchJson(base + "/stats").then(done, fail);
      return true;
    }
    if (method === "bank.dashboard_stats") {
      fetchJson("/api/bank/dashboard/stats").then(done, fail);
      return true;
    }
    if (method === "bank.dashboard_heatmap") {
      fetchJson("/api/bank/dashboard/heatmap").then(done, fail);
      return true;
    }
    if (method === "bank.dedupe_groups") {
      fetchJson("/api/bank/dedupe/groups").then(done, fail);
      return true;
    }
    if (method === "bank.dedupe_merge") {
      var dedupePermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (dedupePermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能合并重复题" });
        return true; }
      var dedupePrimary = textValue(payload, "primary_id", 80);
      if (!ID_RE.test(dedupePrimary)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "保留项 id 不合法" });
        return true; }
      var rawCopies = payload.copy_ids;
      if (!Array.isArray(rawCopies) || !rawCopies.length || rawCopies.length > 20) {
        replyHost(tab, message, false, {
          code: "BAD_REQUEST",
          message: "copy_ids 必须是 1–20 项的题目 id 数组" });
        return true; }
      var dedupeCopies = [];
      for (var ci = 0; ci < rawCopies.length; ci += 1) {
        var copyId = typeof rawCopies[ci] === "string" ? rawCopies[ci] : "";
        if (!ID_RE.test(copyId) || copyId === dedupePrimary || dedupeCopies.indexOf(copyId) >= 0) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "副本 id 不合法或重复" });
          return true; }
        dedupeCopies.push(copyId); }
      withWriteToken("/api/bank/dedupe/merge", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ primary_id: dedupePrimary, copy_ids: dedupeCopies })
      }).then(function (result) {
        emit("system.question_updated", {
          action: "update",
          id: dedupePrimary,
          pluginId: tab.plugin.id });
        done(result);
      }, fail);
      return true;
    }
    if (method === "bank.paper_catalog") {
      fetchJson("/api/bank/paper/catalog").then(done, fail);
      return true;
    }
    if (method === "bank.list") {
      var params = new URLSearchParams();
      params.set("grade", filterValue(payload, "grade", 32));
      params.set("difficulty", filterValue(payload, "difficulty", 32));
      params.set("type", filterValue(payload, "type", 32));
      var moduleName = textValue(payload, "module", 64);
      if (moduleName) params.set("module", moduleName);
      var moduleId = intValue(payload, "module_id", 0, 0, 99999);
      if (moduleId) params.set("module_id", String(moduleId));
      var sourceKind = filterValue(payload, "source_kind", 32);
      if (sourceKind) params.set("source_kind", sourceKind);
      params.set("chapter", filterValue(payload, "chapter", 64));
      params.set("textbook", filterValue(payload, "textbook", 64));
      var topic = textValue(payload, "topic", 64);
      if (topic) params.set("topic", topic);
      var search = textValue(payload, "q", 100);
      if (search) params.set("q", search);
      var ruleLines = [];
      if (Array.isArray(payload.rules) && payload.rules.length) {
        if (payload.rules.length > 8) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "关键词条件最多 8 条" });
          return true; }
        var RULE_FIELDS = ["all", "stem", "answer", "solution", "source", "tags"];
        for (var ri = 0; ri < payload.rules.length; ri += 1) {
          var rule = plainObject(payload.rules[ri]);
          var rField = textValue(rule, "field", 16) || "all";
          var rOp = textValue(rule, "operator", 16) || "include";
          var rKeyword = textValue(rule, "keyword", 100);
          if (RULE_FIELDS.indexOf(rField) < 0 || (rOp !== "include" && rOp !== "exclude") || !rKeyword) {
            replyHost(tab, message, false, { code: "BAD_REQUEST", message: "关键词条件形状不合法" });
            return true; }
          ruleLines.push(rField + "~" + rOp + "~" + rKeyword); } }
      if (ruleLines.length) params.set("rules", ruleLines.join("\n"));
      params.set("page", String(intValue(payload, "page", 1, 1, 10000)));
      params.set("page_size", String(intValue(payload, "page_size", 20, 1, 100)));
      var listBase = (tab && typeof hasCapability === "function"
        && hasCapability(tab, "bank.provider")) ? base : sharedBase;
      fetchJson(listBase + "/questions?" + params.toString()).then(done, fail);
      return true;
    }
    if (method === "bank.search") {
      var searchParams = new URLSearchParams();
      searchParams.set("grade", filterValue(payload, "grade", 32));
      searchParams.set("difficulty", filterValue(payload, "difficulty", 32));
      searchParams.set("type", filterValue(payload, "type", 32));
      var searchModule = textValue(payload, "module", 64);
      if (searchModule) searchParams.set("module", searchModule);
      var searchChapter = filterValue(payload, "chapter", 64);
      if (searchChapter) searchParams.set("chapter", searchChapter);
      var searchTextbook = filterValue(payload, "textbook", 64);
      if (searchTextbook) searchParams.set("textbook", searchTextbook);
      var searchQuery = textValue(payload, "q", 100);
      if (searchQuery) searchParams.set("q", searchQuery);
      searchParams.set("page", String(intValue(payload, "page", 1, 1, 10000)));
      searchParams.set("page_size", String(intValue(payload, "page_size", 20, 1, 100)));
      fetchJson(sharedBase + "/questions?" + searchParams.toString()).then(done, fail);
      return true;
    }
    if (method === "bank.get") {
      var questionId = textValue(payload, "id", 80);
      if (!ID_RE.test(questionId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "题目 id 不合法" });
        return true; }
      fetchJson(sharedBase + "/questions/" + encodeURIComponent(questionId)).then(done, fail);
      return true;
    }
    return false;
  }
  function relayBasket(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var done = ctx.done, fail = ctx.fail;
    if (method.indexOf("basket.") !== 0) return false;
    if (method === "basket.list") {
      fetchJson("/api/basket?expand=" + (payload.expand === true ? "true" : "false")).then(done, fail);
      return true;
    }
    if (method === "basket.add") {
      var addId = textValue(payload, "question_id", 80) || textValue(payload, "id", 80);
      if (!ID_RE.test(addId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "题目 id 不合法" });
        return true; }
      withWriteToken("/api/basket", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question_id: addId, plugin_id: tab.plugin.id })
      }).then(function (result) {
        done(result);
        noteBasketChange(tab, "add", result, 1);
      }, fail);
      return true;
    }
    if (method === "basket.remove") {
      var removeId = textValue(payload, "question_id", 80) || textValue(payload, "id", 80);
      if (!ID_RE.test(removeId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "题目 id 不合法" });
        return true; }
      withWriteToken("/api/basket/" + encodeURIComponent(removeId), { method: "DELETE" })
        .then(function (result) {
          done(result);
          noteBasketChange(tab, "remove", result, 1);
        }, fail);
      return true;
    }
    if (method === "basket.clear") {
      withWriteToken("/api/basket", { method: "DELETE" }).then(function (result) {
        done(result);
        noteBasketChange(tab, "clear", result, 0);
      }, fail);
      return true;
    }
    return false;
  }
    return {
      relayBank: relayBank,
      relayBasket: relayBasket,
      relayIngest: relayIngest,
    };
  }
  global.JzoStageRelayBank = { create: create };
})(window);
