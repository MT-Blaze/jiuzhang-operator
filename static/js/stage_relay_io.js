(function (global) {
  "use strict";
  function create(deps) {
    var AGENT_TIMEOUT_MS = deps.AGENT_TIMEOUT_MS;
    var CLEAN_TEXT_MAX = deps.CLEAN_TEXT_MAX;
    var emit = deps.emit;
    var fetchBinary = deps.fetchBinary;
    var fetchJson = deps.fetchJson;
    var intValue = deps.intValue;
    var plainObject = deps.plainObject;
    var replyHost = deps.replyHost;
    var textValue = deps.textValue;
    var withWriteToken = deps.withWriteToken;
  var POOL_ACTIONS = ["merge_metadata", "add_solution", "keep_separate", "delete"];
  var POOL_TIERS = ["strict", "standard", "loose"];
  var META_ID_KEYS = ["region_id", "exam_level_id", "exam_type_id", "grade_id", "exam_org_id"];
  var META_CLEARABLE_FIELDS = ["year", "region", "grade", "body", "exam_type", "exam_level", "month", "mock_round", "semester"];
  var SCHOOL_ID_RE = /^sch_[A-Za-z0-9_-]{4,40}$/;
  function poolTierValue(raw) {
    var tier = String(raw == null ? "" : raw);
    return POOL_TIERS.indexOf(tier) >= 0 ? "?tier=" + tier : "";
  }
  function poolResolutions(raw) {
    if (!raw || typeof raw !== "object") return null;
    var out = {};
    ["type", "difficulty"].forEach(function (field) {
      var value = String(raw[field] == null ? "" : raw[field]);
      if (value === "main" || value === "incoming") out[field] = value;
    });
    return Object.keys(out).length ? out : null;
  }
  function relayText(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var pluginId = ctx.pluginId, base = ctx.base, sharedBase = ctx.sharedBase;
    var done = ctx.done, fail = ctx.fail, failWith = ctx.failWith;
    var emitPendingUpdated = ctx.emitPendingUpdated;
    if (method.indexOf("text.") !== 0 && method.indexOf("asset.") !== 0) return false;
    if (method === "text.clean_latex") {
      var dirtyText = typeof payload.text === "string" ? payload.text : "";
      if (!dirtyText.trim()) { failWith("BAD_REQUEST", "text 不能为空"); return true; }
      if (dirtyText.length > CLEAN_TEXT_MAX) {
        failWith("BAD_REQUEST", "文本过长（上限 " + CLEAN_TEXT_MAX + " 字）");
        return true; }
      fetchJson("/api/agent/clean_latex", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: dirtyText,
          mode: payload.mode === "exam_source" ? "exam_source" : "contract" })
      }).then(function (response) {
        var data = plainObject(response && response.data);
        if (typeof data.text !== "string") {
          failWith("HOST_BAD_PAYLOAD", "清洗结果缺少 text 字段");
          return; }
        done({
          ok: true,
          text: data.text,
          changed: Boolean(data.changed),
          rules: Array.isArray(data.rules) ? data.rules.slice(0, 12).map(function (rule) {
            return String(rule).slice(0, 20);
          }) : [],
          options: (Array.isArray(data.options) ? data.options : []).slice(0, 8).map(function (item, index) {
            var entry = plainObject(item);
            return {
              key: textValue(entry, "key", 2) || String.fromCharCode(65 + index),
              content: textValue(entry, "content", 2000) };
          }).filter(function (item) { return item.content; }) });
      }, fail);
      return true;
    }
    if (method === "asset.upload") {
      var assetPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (assetPermissions.indexOf("assets:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 assets:write 权限，不能上传配图" });
        return true; }
      var dataUrl = typeof payload.data_url === "string" ? payload.data_url : "";
      if (!dataUrl) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "缺少待上传的 data_url" });
        return true; }
      if (dataUrl.length > 12 * 1024 * 1024) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "图片过大（解码后上限 8 MiB）" });
        return true; }
      withWriteToken("/api/assets", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ data_url: dataUrl })
      }).then(done, fail);
      return true;
    }
    if (method === "asset.blacklist") {
      var blacklistPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (blacklistPermissions.indexOf("assets:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 assets:write 权限，不能维护图片黑名单" });
        return true; }
      var blacklistUri = textValue(payload, "uri", 200);
      if (!/^\/static\/(pending|uploads|pool)\/[A-Za-z0-9._-]+\.(png|jpg|jpeg|webp)$/.test(blacklistUri)) {
        replyHost(tab, message, false, {
          code: "BAD_REQUEST",
          message: "只许把底座托管的配图加入黑名单" });
        return true; }
      withWriteToken("/api/assets/blacklist", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          uri: blacklistUri,
          note: textValue(payload, "note", 200) })
      }).then(done, fail);
      return true;
    }
    if (method === "asset.read") {
      var assetReadPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (assetReadPermissions.indexOf("assets:read") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 assets:read 权限，不能读取托管配图" });
        return true; }
      var assetUri = textValue(payload, "uri", 200);
      if (!/^\/static\/(pending|uploads|icons|assets)\/[A-Za-z0-9._-]+\.(png|jpg|jpeg|webp|svg)$/.test(assetUri)) {
        replyHost(tab, message, false, {
          code: "BAD_REQUEST",
          message: "只许读底座托管的配图地址" });
        return true; }
      fetchBinary(assetUri).then(function (binary) {
        done({ data_url: binary.dataUrl, mime: binary.mime, bytes: binary.bytes });
      }, fail);
      return true;
    }
    return false;
  }
  function pendingIdList(raw) {
    if (!Array.isArray(raw) || raw.length > 500) return null;
    var ids = [];
    for (var index = 0; index < raw.length; index += 1) {
      var value = typeof raw[index] === "string" ? raw[index] : "";
      if (!/^p_[A-Za-z0-9_-]{8,64}$/.test(value)) return null;
      ids.push(value);
    }
    return ids;
  }
  function relayPending(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var pluginId = ctx.pluginId, base = ctx.base, sharedBase = ctx.sharedBase;
    var done = ctx.done, fail = ctx.fail, failWith = ctx.failWith;
    var emitPendingUpdated = ctx.emitPendingUpdated;
    if (method.indexOf("pending.") !== 0) return false;
    if (method === "pending.batch_list" || method === "pending.batch_progress"
        || method === "pending.list"
        || method === "pending.duplicate" || method === "pending.batch_duplicates") {
      var readPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (readPermissions.indexOf("questions:read") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:read 权限，不能读取中转站" });
        return true; }
      if (method === "pending.batch_list") {
        var listBatchId = textValue(payload, "batch_id", 40);
        var listQuery = [];
        if (listBatchId) {
          if (!/^B-\d{3,}$/.test(listBatchId)) {
            replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
            return true; }
          listQuery.push("batch_id=" + encodeURIComponent(listBatchId));
          listQuery.push("light=" + (payload.full === true ? "0" : "1"));
        } else if (payload.light === true) {
          listQuery.push("light=1");
          if (payload.summary === true) listQuery.push("summary=1"); }
        fetchJson(listQuery.length
          ? "/api/pending/batches?" + listQuery.join("&")
          : "/api/pending/batches").then(done, fail);
        return true; }
      if (method === "pending.batch_progress") {
        var progressRaw = payload.ids;
        var progressIds = [];
        if (progressRaw !== undefined) {
          if (!Array.isArray(progressRaw) || progressRaw.length > 40) {
            replyHost(tab, message, false, { code: "BAD_REQUEST", message: "ids 必须是不超过 40 项的批次号数组" });
            return true; }
          for (var pi = 0; pi < progressRaw.length; pi += 1) {
            var pid = textValue({ v: progressRaw[pi] }, "v", 40);
            if (!/^B-\d{3,}$/.test(pid)) {
              replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
              return true; }
            if (progressIds.indexOf(pid) < 0) progressIds.push(pid); } }
        fetchJson("/api/pending/progress?ids=" + encodeURIComponent(progressIds.join(","))).then(done, fail);
        return true; }
      if (method === "pending.duplicate") {
        var dupPendingId = textValue(payload, "pending_id", 80);
        if (!/^p_[A-Za-z0-9_-]{8,64}$/.test(dupPendingId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "中转站编号不合法" });
          return true; }
        fetchJson("/api/pending/items/" + encodeURIComponent(dupPendingId) + "/duplicate")
          .then(done, fail);
        return true; }
      var pendingBatchId = textValue(payload, "batch_id", 40);
      if (!/^B-\d{3,}$/.test(pendingBatchId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
        return true; }
      if (method === "pending.batch_duplicates") {
        fetchJson("/api/pending/batches/" + encodeURIComponent(pendingBatchId) + "/duplicates")
          .then(done, fail);
        return true; }
      fetchJson("/api/pending/batches/" + encodeURIComponent(pendingBatchId) + "/questions")
        .then(done, fail);
      return true;
    }
    if (method === "pending.save_draft" || method === "pending.approve"
        || method === "pending.approve_all" || method === "pending.approve_all_status"
        || method === "pending.delete" || method === "pending.delete_batch"
        || method === "pending.purge_duplicates" || method === "pending.set_pages") {
      var pendingPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (pendingPermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能改动中转站" });
        return true; }
      var jsonHeaders = { "Content-Type": "application/json" };
      if (method === "pending.purge_duplicates") {
        var purgeBatchId = textValue(payload, "batch_id", 40);
        if (!/^B-\d{3,}$/.test(purgeBatchId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
          return true; }
        var purgeDrops = pendingIdList(payload.drop_ids);
        var purgeExpected = pendingIdList(payload.expected_drop_ids);
        if (purgeDrops === null || purgeExpected === null) {
          replyHost(tab, message, false, {
            code: "BAD_REQUEST",
            message: "drop_ids / expected_drop_ids 必须是中转站编号数组（最多 500 项）" });
          return true; }
        withWriteToken("/api/pending/batches/" + encodeURIComponent(purgeBatchId)
          + "/purge-duplicates", {
          method: "POST",
          headers: jsonHeaders,
          body: JSON.stringify({
            drop_ids: purgeDrops,
            expected_drop_ids: purgeExpected,
            allow_empty: payload.allow_empty === true })
        }).then(function (result) {
          var gone = (result && Array.isArray(result.deleted)) ? result.deleted : purgeDrops;
          emitPendingUpdated("delete", gone, result);
          done(result);
        }, fail);
        return true; }
      if (method === "pending.approve_all_status") {
        var jobBatchId = textValue(payload, "batch_id", 40);
        if (!/^B-\d{3,}$/.test(jobBatchId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
          return true; }
        fetchJson("/api/pending/batches/" + encodeURIComponent(jobBatchId)
          + "/approve-all/status").then(done, fail);
        return true; }
      if (method === "pending.approve_all") {
        var allBatchId = textValue(payload, "batch_id", 40);
        if (!/^B-\d{3,}$/.test(allBatchId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
          return true; }
        withWriteToken("/api/pending/batches/" + encodeURIComponent(allBatchId) + "/approve-all", {
          method: "POST",
          headers: jsonHeaders,
          body: JSON.stringify({ engine: payload.engine === true })
        }).then(function (result) {
          done(result);
        }, fail);
        return true; }
      if (method === "pending.delete_batch") {
        var deleteBatchId = textValue(payload, "batch_id", 40);
        if (!/^B-\d{3,}$/.test(deleteBatchId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
          return true; }
        withWriteToken("/api/pending/batches/" + encodeURIComponent(deleteBatchId), {
          method: "DELETE",
          headers: jsonHeaders,
          body: JSON.stringify({})
        }).then(function (result) {
          emitPendingUpdated("delete_batch", [], result);
          done(result);
        }, fail);
        return true; }
      if (method === "pending.set_pages") {
        var pageBatchId = textValue(payload, "batch_id", 40);
        if (!/^B-\d{3,}$/.test(pageBatchId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
          return true; }
        var pageList = payload.page_images;
        if (!Array.isArray(pageList) || !pageList.length || pageList.length > 40) {
          replyHost(tab, message, false, {
            code: "BAD_REQUEST",
            message: "page_images 必须是 1–40 项的数组" });
          return true; }
        withWriteToken("/api/pending/batches/" + encodeURIComponent(pageBatchId) + "/pages", {
          method: "POST",
          headers: jsonHeaders,
          body: JSON.stringify({ page_images: pageList })
        }).then(done, fail);
        return true; }
      if (method === "pending.save_draft") {
        var draftQuestions = payload.questions;
        if (!Array.isArray(draftQuestions) || !draftQuestions.length) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "缺少待暂存的题目数组" });
          return true; }
        if (draftQuestions.length > 500) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "一次最多暂存 500 道题" });
          return true; }
        var draftBody = { questions: draftQuestions };
        var draftBatch = textValue(payload, "batch_id", 40);
        if (draftBatch) draftBody.batch_id = draftBatch;
        var draftBackup = textValue(payload, "source_backup", 240);
        if (draftBackup) draftBody.source_backup = draftBackup;
        var draftOrigin = textValue(payload, "origin", 60);
        if (draftOrigin) draftBody.origin = draftOrigin;
        if (textValue(payload, "position", 20) === "top") draftBody.position = "top";
        withWriteToken("/api/pending/batches", {
          method: "POST",
          headers: jsonHeaders,
          body: JSON.stringify(draftBody)
        }).then(function (result) {
          emitPendingUpdated("save_draft", (result && result.saved_ids) || [], result);
          done(result);
        }, fail);
        return true; }
      var pendingId = textValue(payload, "pending_id", 80);
      if (!/^p_[A-Za-z0-9_-]{8,64}$/.test(pendingId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "中转站编号不合法" });
        return true; }
      if (method === "pending.delete") {
        withWriteToken("/api/pending/items/" + encodeURIComponent(pendingId) + "/delete", {
          method: "POST",
          headers: jsonHeaders,
          body: JSON.stringify({})
        }).then(function (result) {
          emitPendingUpdated("delete", [pendingId], result);
          done(result);
        }, fail);
        return true; }
      var dupAction = textValue(payload, "action", 40);
      if (dupAction && dupAction !== "overwrite" && dupAction !== "merge_solution") {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "不认识的入库动作" });
        return true; }
      var approveBody = { force: payload.force === true, action: dupAction, engine: payload.engine === true,
        question: payload.question && typeof payload.question === "object" ? payload.question : null };
      withWriteToken("/api/pending/items/" + encodeURIComponent(pendingId) + "/approve", {
        method: "POST",
        headers: jsonHeaders,
        body: JSON.stringify(approveBody)
      }).then(function (result) {
        emitPendingUpdated("approve", [pendingId], result);
        emit("system.question_updated", {
          action: "create",
          id: result && result.question_id,
          pluginId: tab.plugin.id });
        done(result);
      }, fail);
      return true;
    }
    if (method === "pending.pool_list" || method === "pending.pool_get") {
      var poolReadPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (poolReadPermissions.indexOf("questions:read") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:read 权限，不能读取重题池" });
        return true; }
      var poolTier = poolTierValue(payload.tier);
      if (method === "pending.pool_list") {
        var poolLimit = intValue(payload, "limit", 0, 1, 200);
        var poolOffset = intValue(payload, "offset", 0, 0, 1000000);
        var poolQuery = poolTier ? [poolTier.slice(1)] : [];
        if (poolLimit > 0) poolQuery.push("limit=" + poolLimit);
        if (poolOffset > 0) poolQuery.push("offset=" + poolOffset);
        var poolPath = "/api/pending/pool" + (poolQuery.length ? "?" + poolQuery.join("&") : "");
        fetchJson(poolPath).then(done, fail);
        return true; }
      var poolGetId = textValue(payload, "pool_id", 80);
      if (!/^pool_[A-Za-z0-9_-]{8,64}$/.test(poolGetId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "重题池编号不合法" });
        return true; }
      fetchJson("/api/pending/pool/" + encodeURIComponent(poolGetId) + poolTier).then(done, fail);
      return true;
    }
    if (method === "pending.pool_save") {
      var poolSavePermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (poolSavePermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能回写重题池源码" });
        return true; }
      var poolSaveId = textValue(payload, "pool_id", 80);
      if (!/^pool_[A-Za-z0-9_-]{8,64}$/.test(poolSaveId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "重题池编号不合法" });
        return true; }
      var poolSavePatch = plainObject(payload.patch);
      if (!poolSavePatch || !Object.keys(poolSavePatch).length) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "没有要保存的源码字段" });
        return true; }
      var poolSaveBody = JSON.stringify({ patch: poolSavePatch });
      if (poolSaveBody.length > 240000) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "源码内容过长" });
        return true; }
      withWriteToken("/api/pending/pool/" + encodeURIComponent(poolSaveId) + "/doc", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: poolSaveBody
      }).then(done, fail);
      return true;
    }
    if (method === "pending.pool_act") {
      var poolActPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (poolActPermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能裁决重题池" });
        return true; }
      var poolActId = textValue(payload, "pool_id", 80);
      var poolAction = textValue(payload, "action", 40);
      if (!/^pool_[A-Za-z0-9_-]{8,64}$/.test(poolActId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "重题池编号不合法" });
        return true; }
      if (POOL_ACTIONS.indexOf(poolAction) < 0) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "不认识的池内动作" });
        return true; }
      var poolActBody = { action: poolAction };
      var poolActResolutions = poolResolutions(payload.resolutions);
      if (poolActResolutions) poolActBody.resolutions = poolActResolutions;
      withWriteToken("/api/pending/pool/" + encodeURIComponent(poolActId) + "/act", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(poolActBody)
      }).then(function (result) {
        if (result && result.written) {
          emit("system.question_updated", {
            action: poolAction === "keep_separate" ? "create" : "update",
            id: (result && (result.created_id || result.main_id)) || "",
            pluginId: tab.plugin.id }); }
        done(result);
      }, fail);
      return true;
    }
    if (method === "pending.workspace_globals") {
      var globalsPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (globalsPermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能记录工作区全局设置" });
        return true; }
      var globalsBody = { stage: textValue(payload, "stage", 32) };
      ["subject_id", "version_id"].forEach(function (key) {
        var rawId = payload[key];
        if (rawId === undefined || rawId === null || rawId === "") return;
        var parsedId = Number(rawId);
        if (Number.isFinite(parsedId) && parsedId > 0 && Math.floor(parsedId) === parsedId) {
          globalsBody[key] = parsedId; } });
      withWriteToken("/api/pending/workspace-globals", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(globalsBody)
      }).then(done, fail);
      return true;
    }
    if (method === "pending.set_meta" || method === "pending.meta_history") {
      var metaPermissions = (tab.plugin && tab.plugin.permissions) || [];
      var metaNeed = method === "pending.set_meta" ? "questions:write" : "questions:read";
      if (metaPermissions.indexOf(metaNeed) < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 " + metaNeed + " 权限，不能改批次公共元数据" });
        return true; }
      if (method === "pending.meta_history") {
        fetchJson("/api/pending/meta/history").then(done, fail);
        return true; }
      var metaBatchId = textValue(payload, "batch_id", 40);
      if (!/^B-\d{3,}$/.test(metaBatchId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
        return true; }
      var rawYear = payload.year;
      var metaYear = null;
      if (rawYear !== undefined && rawYear !== null && rawYear !== "") {
        var parsedYear = Number(rawYear);
        if (Number.isFinite(parsedYear)) metaYear = Math.floor(parsedYear); }
      var rawMonth = payload.month;
      var metaMonth = null;
      if (rawMonth !== undefined && rawMonth !== null && rawMonth !== "") {
        var parsedMonth = Number(rawMonth);
        if (Number.isFinite(parsedMonth)) metaMonth = Math.floor(parsedMonth); }
      var rawRound = payload.mock_round;
      var metaRound = null;
      if (rawRound !== undefined && rawRound !== null && rawRound !== "") {
        var parsedRound = Number(rawRound);
        if (Number.isFinite(parsedRound)) metaRound = Math.floor(parsedRound); }
      var metaClearedFields = [];
      if (Array.isArray(payload.cleared_fields)) {
        payload.cleared_fields.slice(0, 16).forEach(function (item) {
          var clearName = textValue({ v: item }, "v", 32);
          if (META_CLEARABLE_FIELDS.indexOf(clearName) >= 0
              && metaClearedFields.indexOf(clearName) < 0) {
            metaClearedFields.push(clearName); } }); }
      var metaSchoolIds = [];
      if (Array.isArray(payload.school_ids)) {
        payload.school_ids.slice(0, 24).forEach(function (item) {
          var schoolId = textValue({ v: item }, "v", 40);
          if (SCHOOL_ID_RE.test(schoolId)
              && metaSchoolIds.indexOf(schoolId) < 0) {
            metaSchoolIds.push(schoolId); } }); }
      var metaBody = {
        year: metaYear,
        region: textValue(payload, "region", 60),
        grade: textValue(payload, "grade", 20),
        body: textValue(payload, "body", 60),
        exam_level: textValue(payload, "exam_level", 32),
        exam_type: textValue(payload, "exam_type", 60),
        month: metaMonth,
        mock_round: metaRound,
        semester: textValue(payload, "semester", 8),
        school_ids: metaSchoolIds,
        display_name: textValue(payload, "display_name", 120),
        source_name: textValue(payload, "source_name", 120),
        cleared_fields: metaClearedFields,
        name_only: payload.name_only === true };
      META_ID_KEYS.forEach(function (key) {
        if (!Object.prototype.hasOwnProperty.call(payload, key)) return;
        var idText = String(payload[key] == null ? "" : payload[key]).trim();
        var idNumber = Number(idText);
        if (!idText) metaBody[key] = "";
        else if (Number.isFinite(idNumber) && idNumber > 0 && Math.floor(idNumber) === idNumber) {
          metaBody[key] = idNumber; } });
      if (Object.prototype.hasOwnProperty.call(payload, "school_id")) {
        var metaSchoolKey = textValue(payload, "school_id", 40);
        metaBody.school_id = SCHOOL_ID_RE.test(metaSchoolKey) ? metaSchoolKey : ""; }
      withWriteToken("/api/pending/batches/" + encodeURIComponent(metaBatchId) + "/meta", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(metaBody)
      }).then(function (result) {
        emitPendingUpdated("meta", [], result);
        done(result);
      }, fail);
      return true;
    }
    return false;
  }
  function relayMeta(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var pluginId = ctx.pluginId, base = ctx.base, sharedBase = ctx.sharedBase;
    var done = ctx.done, fail = ctx.fail, failWith = ctx.failWith;
    var emitPendingUpdated = ctx.emitPendingUpdated;
    if (method.indexOf("meta.") !== 0) return false;
    if (method === "meta.schools" || method === "meta.region_picks") {
      var dictPerms = (tab.plugin && tab.plugin.permissions) || [];
      if (dictPerms.indexOf("questions:read") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:read 权限，不能读数据字典" });
        return true; }
      if (method === "meta.region_picks") {
        fetchJson("/api/meta/regions/picks").then(done, fail);
        return true; }
      var dictQuery = textValue(payload, "q", 60);
      var dictLimit = intValue(payload, "limit", 30, 1, 50);
      fetchJson("/api/meta/schools?limit=" + dictLimit
        + (dictQuery ? "&q=" + encodeURIComponent(dictQuery) : "")).then(done, fail);
      return true;
    }
    if (method === "meta.school_create" || method === "meta.school_update"
        || method === "meta.school_suggest"
        || method === "meta.school_pick" || method === "meta.region_pick") {
      var dictWrites = (tab.plugin && tab.plugin.permissions) || [];
      if (dictWrites.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能改数据字典" });
        return true; }
      var dictHeaders = { "Content-Type": "application/json" };
      if (method === "meta.school_update") {
        var updateId = textValue(payload, "id", 40);
        if (!SCHOOL_ID_RE.test(updateId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "学校编号不合法" });
          return true; }
        var updateFull = textValue(payload, "full_name", 120);
        if (!updateFull) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "学校全称不能为空" });
          return true; }
        withWriteToken("/api/meta/schools/update", {
          method: "POST",
          headers: dictHeaders,
          body: JSON.stringify({
            id: updateId,
            full_name: updateFull,
            short_name: textValue(payload, "short_name", 60),
            region: textValue(payload, "region", 60) })
        }).then(done, fail);
        return true; }
      if (method === "meta.school_pick") {
        var pickCode = textValue(payload, "code", 40);
        if (!SCHOOL_ID_RE.test(pickCode)) {
          done({ code: pickCode, recorded: false, pick_count: 0 });
          return true; }
        withWriteToken("/api/meta/schools/pick", {
          method: "POST",
          headers: dictHeaders,
          body: JSON.stringify({ code: pickCode })
        }).then(done, fail);
        return true; }
      if (method === "meta.region_pick") {
        var regionPickId = intValue(payload, "region_id", 0, 1, 1000000);
        if (!regionPickId) {
          done({ region_id: 0, recorded: false, pick_count: 0 });
          return true; }
        withWriteToken("/api/meta/regions/pick", {
          method: "POST",
          headers: dictHeaders,
          body: JSON.stringify({ region_id: regionPickId })
        }).then(done, fail);
        return true; }
      if (method === "meta.school_suggest") {
        var suggestName = textValue(payload, "short_name", 60);
        if (!suggestName) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "先填一个简称，才能让 AI 补全" });
          return true; }
        withWriteToken("/api/meta/schools/suggest", {
          method: "POST",
          headers: dictHeaders,
          timeout: AGENT_TIMEOUT_MS,
          body: JSON.stringify({
            short_name: suggestName,
            region: textValue(payload, "region", 60) })
        }).then(done, fail);
        return true; }
      var schoolFull = textValue(payload, "full_name", 120);
      if (!schoolFull) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "学校全称不能为空" });
        return true; }
      withWriteToken("/api/meta/schools", {
        method: "POST",
        headers: dictHeaders,
        body: JSON.stringify({
          full_name: schoolFull,
          short_name: textValue(payload, "short_name", 60),
          region: textValue(payload, "region", 60) })
      }).then(done, fail);
      return true;
    }
    return false;
  }
  function relayModels(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var done = ctx.done, fail = ctx.fail;
    if (method.indexOf("models.") !== 0) return false;
    if (method === "models.registry_status") {
      fetchJson("/api/models/registry?probe=" + ((payload && payload.probe === 0) ? "0" : "1")).then(done, fail);
      return true;
    }
    if (method === "models.mineru_status") {
      fetchJson("/api/models/mineru/status").then(done, fail);
      return true;
    }
    if (method === "models.mineru_install" || method === "models.prefs_save") {
      var modelPerms = (tab.plugin && tab.plugin.permissions) || [];
      if (modelPerms.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, { code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能改模型配置" });
        return true; }
      if (method === "models.prefs_save") {
        var modelCaps = (tab.plugin && tab.plugin.capabilities) || [];
        if (modelCaps.indexOf("models.catalog") < 0) {
          replyHost(tab, message, false, { code: "FORBIDDEN", message: "插件未声明 models.catalog 能力，没有模型目录就没有勾选语义" });
          return true; } }
      if (method === "models.mineru_install") {
        withWriteToken("/api/models/mineru/install", { method: "POST",
          headers: { "Content-Type": "application/json" }, body: "{}" }).then(done, fail);
        return true; }
      var body = {};
      if (payload && Array.isArray(payload.disabled)) {
        var disabled = [];
        payload.disabled.forEach(function (item) {
          var id = String(item == null ? "" : item);
          if (id && id.length <= 80 && disabled.indexOf(id) < 0 && disabled.length < 64) disabled.push(id); });
        body.disabled = disabled; }
      ["default_layout", "default_recognize", "auto_image_seat", "auto_formula_seat"].forEach(function (key) {
        if (payload && payload[key] !== undefined) body[key] = textValue(payload, key, 80); });
      withWriteToken("/api/models/prefs?plugin_id=" + encodeURIComponent(tab.plugin.id), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      }).then(done, fail);
      return true;
    }
    return false;
  }
    return {
      relayMeta: relayMeta,
      relayModels: relayModels,
      relayPending: relayPending,
      relayText: relayText,
    };
  }
  global.JzoStageRelayIo = { create: create };
})(window);
