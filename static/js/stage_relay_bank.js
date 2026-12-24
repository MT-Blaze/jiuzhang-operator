/**
 * stage_relay_bank.js —— stage.js 的「541」小节抽出来的独立模块
 * （PLUGIN_SPEC §2.8.1：底座 JS 单文件不超 1000 行）。
 *
 * 依赖一律由 create(deps) 交进来，模块不认全局、也不碰宿主 DOM。
 */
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

  /** relay() 的「Ingest」分支族：不属本族立刻返回 false，办完返回 true。 */
  function relayIngest(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var pluginId = ctx.pluginId, base = ctx.base, sharedBase = ctx.sharedBase;
    var done = ctx.done, fail = ctx.fail, failWith = ctx.failWith;
    var emitPendingUpdated = ctx.emitPendingUpdated;

    if (method !== "ingest.files") return false;

    if (method === "ingest.files") {
      // 拖入/粘贴进来的文件：插件把字节交给宿主，宿主代发（写令牌不出宿主）。
      var ingestPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (ingestPermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能往中转站塞文件"
        });
        return true;
      }
      var incoming = payload.files;
      if (!Array.isArray(incoming) || !incoming.length) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "缺少待解析的文件数组" });
        return true;
      }
      var prepared = [];
      for (var i = 0; i < incoming.length && prepared.length < 20; i += 1) {
        var entry = plainObject(incoming[i]);
        var fileName = textValue(entry, "name", 120);
        var fileUrl = typeof entry.data_url === "string" ? entry.data_url : "";
        if (!fileName || !fileUrl) continue;
        if (fileUrl.length > 48 * 1024 * 1024) continue;
        // 源文件时间（毫秒）必须透传给底座：文件名没写月份时靠它兜底填月份。
        var fileMtime = Number(entry.file_mtime);
        if (!isFinite(fileMtime) || fileMtime <= 0) fileMtime = 0;
        prepared.push({ name: fileName, data_url: fileUrl,
          file_mtime: fileMtime, meta: plainObject(entry.meta) });
      }
      if (!prepared.length) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "没有可解析的文件" });
        return true;
      }
      var intake = window.JzoIntake;
      if (!intake || typeof intake.ingestEntries !== "function") {
        replyHost(tab, message, false, { code: "HOST_MISSING", message: "宿主没有录入通道" });
        return true;
      }
      var layoutEngine = textValue(payload, "layout_engine", 16) || "auto";
      var recognizeEngine = textValue(payload, "recognize_engine", 16)
        || textValue(payload, "channel", 16) || "auto";
      // 解析池并发档只认 1/2/4/8；缺省或越界回 1（老插件不带这个字段，行为不变）。
      var parseWorkers = Number(payload.parse_workers);
      if ([1, 2, 4, 8].indexOf(parseWorkers) < 0) parseWorkers = 1;
      // 引擎名单单源后端 normalize_engine＋registry 闸口：relay 不再二次白名单，
      // 新值（rapidocr_fast/cloud_vision）与旧别名原样递进去，乱填值由后端归一回 auto。
      intake.ingestEntries(prepared, {
        silent: true,
        layout_engine: layoutEngine,
        recognize_engine: recognizeEngine,
        parse_workers: parseWorkers
      }).then(function (result) {
        emitPendingUpdated("ingest", (result && result.saved_ids) || [], result);
        done(result);
      }, fail);
      return true;
    }

    return false;
  }

  /** relay() 的「Bank」分支族：不属本族立刻返回 false，办完返回 true。 */
  function relayBank(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var base = ctx.base, sharedBase = ctx.sharedBase;
    var done = ctx.done, fail = ctx.fail;
    if (method.indexOf("bank.") !== 0) return false;

    if (method === "bank.engine_meta") {
      // 五张小字典 + 考试类型清单：录题端的下拉框只认 35 表里的真实种子。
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
          message: "插件未声明 questions:write 权限，不能写入题库"
        });
        return true;
      }
      var engineQuestion = payload.question;
      if (!engineQuestion || typeof engineQuestion !== "object" || Array.isArray(engineQuestion)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "缺少待写入的 question 对象" });
        return true;
      }
      withWriteToken("/api/bank/engine/questions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(engineQuestion)
      }).then(function (result) {
        emit("system.question_updated", {
          action: "create",
          id: result && result.id,
          pluginId: tab.plugin.id
        });
        done(result);
      }, fail);
      return true;
    }

    if (method === "bank.update") {
      // 人工审核页的一键修复：与新增同权——必须先声明 questions:write，令牌仍留在宿主侧
      var writePermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (writePermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能修改题库"
        });
        return true;
      }
      var targetId = textValue(payload, "id", 80);
      if (!ID_RE.test(targetId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "待修改的题目 id 不合法" });
        return true;
      }
      var patch = payload.question;
      if (!patch || typeof patch !== "object" || Array.isArray(patch)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "缺少待写入的 question 对象" });
        return true;
      }
      var updateSources = sourceList(payload);
      if (!updateSources.ok) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: updateSources.message });
        return true;
      }
      var updateBody = { question: patch };
      if (updateSources.items !== undefined) updateBody.sources = updateSources.items;
      withWriteToken(
        bankProviderBase() + "/questions/"
          + encodeURIComponent(targetId),
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(updateBody)
        }
      ).then(function (result) {
        emit("system.question_updated", {
          action: "update",
          id: result && result.id,
          pluginId: tab.plugin.id
        });
        done(result);
      }, fail);
      return true;
    }

    if (method === "bank.stats") {
      fetchJson(base + "/stats").then(done, fail);
      return true;
    }

    // 数据看板两条只读通道：全局端点，跟页签自己的库无关，永远读活跃题库
    if (method === "bank.dashboard_stats") {
      fetchJson("/api/bank/dashboard/stats").then(done, fail);
      return true;
    }

    if (method === "bank.dashboard_heatmap") {
      fetchJson("/api/bank/dashboard/heatmap").then(done, fail);
      return true;
    }

    if (method === "bank.dedupe_groups") {
      // 全库查重合并：只读列出重复题分组，合并写口另走写令牌。
      fetchJson("/api/bank/dedupe/groups").then(done, fail);
      return true;
    }

    if (method === "bank.dedupe_merge") {
      var dedupePermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (dedupePermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能合并重复题"
        });
        return true;
      }
      var dedupePrimary = textValue(payload, "primary_id", 80);
      if (!ID_RE.test(dedupePrimary)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "保留项 id 不合法" });
        return true;
      }
      var rawCopies = payload.copy_ids;
      if (!Array.isArray(rawCopies) || !rawCopies.length || rawCopies.length > 20) {
        replyHost(tab, message, false, {
          code: "BAD_REQUEST",
          message: "copy_ids 必须是 1–20 项的题目 id 数组"
        });
        return true;
      }
      var dedupeCopies = [];
      for (var ci = 0; ci < rawCopies.length; ci += 1) {
        var copyId = typeof rawCopies[ci] === "string" ? rawCopies[ci] : "";
        if (!ID_RE.test(copyId) || copyId === dedupePrimary || dedupeCopies.indexOf(copyId) >= 0) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "副本 id 不合法或重复" });
          return true;
        }
        dedupeCopies.push(copyId);
      }
      withWriteToken("/api/bank/dedupe/merge", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ primary_id: dedupePrimary, copy_ids: dedupeCopies })
      }).then(function (result) {
        emit("system.question_updated", {
          action: "update",
          id: dedupePrimary,
          pluginId: tab.plugin.id
        });
        done(result);
      }, fail);
      return true;
    }

    if (method === "bank.paper_catalog") {
      // 组卷筛选面板的级联目录（教材册次/章节/知识点/题型/难度/年级/模块）。
      fetchJson("/api/bank/paper/catalog").then(done, fail);
      return true;
    }

    if (method === "bank.list") {
      var params = new URLSearchParams();
      params.set("grade", filterValue(payload, "grade", 32));
      params.set("difficulty", filterValue(payload, "difficulty", 32));
      params.set("type", filterValue(payload, "type", 32));
      // v18 只读透传：模块与题源五类（题库看板 / 检索命令的筛选按钮用）
      var moduleName = textValue(payload, "module", 64);
      if (moduleName) params.set("module", moduleName);
      var moduleId = intValue(payload, "module_id", 0, 0, 99999);
      if (moduleId) params.set("module_id", String(moduleId));
      var sourceKind = filterValue(payload, "source_kind", 32);
      if (sourceKind) params.set("source_kind", sourceKind);
      params.set("chapter", filterValue(payload, "chapter", 64));
      params.set("textbook", filterValue(payload, "textbook", 64));
      // 知识点即考点：id / code / 名称均可，不再局限于旧 tp_ 节点 id。
      var topic = textValue(payload, "topic", 64);
      if (topic) params.set("topic", topic);
      var search = textValue(payload, "q", 100);
      if (search) params.set("q", search);
      var ruleLines = [];
      if (Array.isArray(payload.rules) && payload.rules.length) {
        if (payload.rules.length > 8) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "关键词条件最多 8 条" });
          return true;
        }
        var RULE_FIELDS = ["all", "stem", "answer", "solution", "source", "tags"];
        for (var ri = 0; ri < payload.rules.length; ri += 1) {
          var rule = plainObject(payload.rules[ri]);
          var rField = textValue(rule, "field", 16) || "all";
          var rOp = textValue(rule, "operator", 16) || "include";
          var rKeyword = textValue(rule, "keyword", 100);
          if (RULE_FIELDS.indexOf(rField) < 0 || (rOp !== "include" && rOp !== "exclude") || !rKeyword) {
            replyHost(tab, message, false, { code: "BAD_REQUEST", message: "关键词条件形状不合法" });
            return true;
          }
          ruleLines.push(rField + "~" + rOp + "~" + rKeyword);
        }
      }
      if (ruleLines.length) params.set("rules", ruleLines.join("\n"));
      params.set("page", String(intValue(payload, "page", 1, 1, 10000)));
      params.set("page_size", String(intValue(payload, "page_size", 20, 1, 100)));
      // 组卷等非 provider 页签的 bank.list 查活跃 provider；provider 页签仍走自己的 base。
      var listBase = (tab && typeof hasCapability === "function"
        && hasCapability(tab, "bank.provider")) ? base : sharedBase;
      fetchJson(listBase + "/questions?" + params.toString()).then(done, fail);
      return true;
    }

    if (method === "bank.search") {
      // 公共题库检索：讲题台这类「没有自己库」的页签按活跃 provider 只读检索。
      // 与 bank.get 共用 sharedBase；不写库、不改变各页签自有库的归属。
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
        return true;
      }
      fetchJson(sharedBase + "/questions/" + encodeURIComponent(questionId)).then(done, fail);
      return true;
    }

    return false;
  }

  /** relay() 的「Basket」分支族：不属本族立刻返回 false，办完返回 true。 */
  function relayBasket(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var done = ctx.done, fail = ctx.fail;

    if (method.indexOf("basket.") !== 0) return false;

    if (method === "basket.list") {
      fetchJson("/api/basket?expand=" + (payload.expand === true ? "true" : "false")).then(done, fail);
      return true;
    }

    if (method === "basket.add") {
      // 入篮：写令牌由宿主代取；题目是否真实存在由后端复核，插件自报 plugin_id 不认。
      var addId = textValue(payload, "question_id", 80) || textValue(payload, "id", 80);
      if (!ID_RE.test(addId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "题目 id 不合法" });
        return true;
      }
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
        return true;
      }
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
