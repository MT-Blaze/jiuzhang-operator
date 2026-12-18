/**
 * stage_relay_io.js —— stage.js 的「524」小节抽出来的独立模块
 * （PLUGIN_SPEC §2.8.1：底座 JS 单文件不超 1000 行）。
 *
 * 依赖一律由 create(deps) 交进来，模块不认全局、也不碰宿主 DOM。
 */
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

  // 重题池的四个动作（军令 #32 · 第五步）：与底座 pending_pool.ACTIONS 逐字同集合。
  // 【覆盖】【放弃】已退役，这里不给它们留通道。
  var POOL_ACTIONS = ["merge_metadata", "add_solution", "keep_separate", "delete"];
  var POOL_TIERS = ["strict", "standard", "loose"];

  // 批次公共元数据的字典主键（与录题端 ui_meta_fields.js 的 metaIds() 同集合）：漏一枚，
  // 面板选中的字典行就在宿主这一层丢掉。学校主键是 sch_ 串，不合规的号当「没选」。
  var META_ID_KEYS = ["region_id", "exam_level_id", "exam_type_id", "subject_id", "grade_id", "exam_org_id"];
  var SCHOOL_ID_RE = /^sch_[A-Za-z0-9_-]{4,40}$/;

  /** 档位只作读侧过滤：认不得的值一律当「没传」，绝不猜一个档。 */
  function poolTierValue(raw) {
    var tier = String(raw == null ? "" : raw);
    return POOL_TIERS.indexOf(tier) >= 0 ? "?tier=" + tier : "";
  }

  /** 题型 / 难度冲突的二选一只收 main / incoming；别的值一律丢掉，不进请求体。 */
  function poolResolutions(raw) {
    if (!raw || typeof raw !== "object") return null;
    var out = {};
    ["type", "difficulty"].forEach(function (field) {
      var value = String(raw[field] == null ? "" : raw[field]);
      if (value === "main" || value === "incoming") out[field] = value;
    });
    return Object.keys(out).length ? out : null;
  }


  /** relay() 的「Text」分支族：不属本族立刻返回 false，办完返回 true。 */
  function relayText(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var pluginId = ctx.pluginId, base = ctx.base, sharedBase = ctx.sharedBase;
    var done = ctx.done, fail = ctx.fail, failWith = ctx.failWith;
    var emitPendingUpdated = ctx.emitPendingUpdated;

    if (method.indexOf("text.") !== 0 && method.indexOf("asset.") !== 0) return false;

    if (method === "text.clean_latex") {
      // 纯文本规则清洗：宿主只做长度与回包校验。超长直接拒，绝不先截断再回填——
      // 半截文本回到老师表单，比清洗失败更糟。
      var dirtyText = typeof payload.text === "string" ? payload.text : "";
      if (!dirtyText.trim()) { failWith("BAD_REQUEST", "text 不能为空"); return true; }
      if (dirtyText.length > CLEAN_TEXT_MAX) {
        failWith("BAD_REQUEST", "文本过长（上限 " + CLEAN_TEXT_MAX + " 字）");
        return true;
      }
      fetchJson("/api/agent/clean_latex", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        // mode 只有两个合法值：contract（默认，#21 口径）与 exam_source（录题源码，
        // 不碰环境骨架）。规则表在底座（latex_style_dict），插件侧一律不自己再写一份。
        body: JSON.stringify({
          text: dirtyText,
          mode: payload.mode === "exam_source" ? "exam_source" : "contract"
        })
      }).then(function (response) {
        var data = plainObject(response && response.data);
        if (typeof data.text !== "string") {
          failWith("HOST_BAD_PAYLOAD", "清洗结果缺少 text 字段");
          return;
        }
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
              content: textValue(entry, "content", 2000)
            };
          }).filter(function (item) { return item.content; })
        });
      }, fail);
      return true;
    }

    if (method === "asset.upload") {
      // 框选切图只交 data URL，落盘位置与文件名全由底座决定；插件仍然看不到令牌。
      var assetPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (assetPermissions.indexOf("assets:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 assets:write 权限，不能上传配图"
        });
        return true;
      }
      var dataUrl = typeof payload.data_url === "string" ? payload.data_url : "";
      if (!dataUrl) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "缺少待上传的 data_url" });
        return true;
      }
      if (dataUrl.length > 12 * 1024 * 1024) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "图片过大（解码后上限 8 MiB）" });
        return true;
      }
      withWriteToken("/api/assets", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ data_url: dataUrl })
      }).then(done, fail);
      return true;
    }

    if (method === "asset.blacklist") {
      // 图片黑名单只收底座托管配图；按文件字节的 sha256 拦，改名/换批次也绕不过去。
      var blacklistPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (blacklistPermissions.indexOf("assets:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 assets:write 权限，不能维护图片黑名单"
        });
        return true;
      }
      var blacklistUri = textValue(payload, "uri", 200);
      if (!/^\/static\/(pending|uploads|pool)\/[A-Za-z0-9._-]+\.(png|jpg|jpeg|webp)$/.test(blacklistUri)) {
        replyHost(tab, message, false, {
          code: "BAD_REQUEST",
          message: "只许把底座托管的配图加入黑名单"
        });
        return true;
      }
      withWriteToken("/api/assets/blacklist", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          uri: blacklistUri,
          note: textValue(payload, "note", 200)
        })
      }).then(done, fail);
      return true;
    }

    if (method === "asset.read") {
      // 读托管配图：只认底座自己发出去的地址，别的路径一律不读。
      var assetReadPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (assetReadPermissions.indexOf("assets:read") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 assets:read 权限，不能读取托管配图"
        });
        return true;
      }
      var assetUri = textValue(payload, "uri", 200);
      if (!/^\/static\/(pending|uploads|icons|assets)\/[A-Za-z0-9._-]+\.(png|jpg|jpeg|webp|svg)$/.test(assetUri)) {
        replyHost(tab, message, false, {
          code: "BAD_REQUEST",
          message: "只许读底座托管的配图地址"
        });
        return true;
      }
      fetchBinary(assetUri).then(function (binary) {
        done({ data_url: binary.dataUrl, mime: binary.mime, bytes: binary.bytes });
      }, fail);
      return true;
    }

    return false;
  }

  /** 校验「要剔除的中转站编号数组」：不是数组、超上限或有一项不合规都回 null。 */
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


  /** relay() 的「Pending」分支族：不属本族立刻返回 false，办完返回 true。 */
  function relayPending(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var pluginId = ctx.pluginId, base = ctx.base, sharedBase = ctx.sharedBase;
    var done = ctx.done, fail = ctx.fail, failWith = ctx.failWith;
    var emitPendingUpdated = ctx.emitPendingUpdated;

    if (method.indexOf("pending.") !== 0) return false;

    if (method === "pending.batch_list" || method === "pending.list"
        || method === "pending.duplicate" || method === "pending.batch_duplicates") {
      // 读中转站：批次卡片与批次里的待审题目。开放给任何声明了 questions:read 的插件。
      var readPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (readPermissions.indexOf("questions:read") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:read 权限，不能读取中转站"
        });
        return true;
      }
      if (method === "pending.batch_list") {
        fetchJson("/api/pending/batches").then(done, fail);
        return true;
      }
      if (method === "pending.duplicate") {
        // 入库前的后台查重：只读，回两侧完整文档，插件自己做左右渲染对比。
        var dupPendingId = textValue(payload, "pending_id", 80);
        if (!/^p_[A-Za-z0-9_-]{8,64}$/.test(dupPendingId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "中转站编号不合法" });
          return true;
        }
        fetchJson("/api/pending/items/" + encodeURIComponent(dupPendingId) + "/duplicate")
          .then(done, fail);
        return true;
      }
      var pendingBatchId = textValue(payload, "batch_id", 40);
      if (!/^B-\d{3,}$/.test(pendingBatchId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
        return true;
      }
      if (method === "pending.batch_duplicates") {
        // 一键剔除前的清单：只读，回 batch / bank 两组重复与默认勾选集，插件据此弹窗。
        fetchJson("/api/pending/batches/" + encodeURIComponent(pendingBatchId) + "/duplicates")
          .then(done, fail);
        return true;
      }
      fetchJson("/api/pending/batches/" + encodeURIComponent(pendingBatchId) + "/questions")
        .then(done, fail);
      return true;
    }

    if (method === "pending.save_draft" || method === "pending.approve"
        || method === "pending.approve_all" || method === "pending.approve_all_status"
        || method === "pending.delete" || method === "pending.delete_batch"
        || method === "pending.purge_duplicates" || method === "pending.set_pages"
        || method === "pending.exam_force") {
      // 写中转站与写主库同权：必须先声明 questions:write，令牌仍留在宿主侧。
      var pendingPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (pendingPermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能改动中转站"
        });
        return true;
      }
      var jsonHeaders = { "Content-Type": "application/json" };
      if (method === "pending.purge_duplicates") {
        // 一键剔除：勾选集升序提交，expected_drop_ids 是同一集合的回显，只做载荷自洽校验；
        // 真正的护栏在服务端（按本次主库快照逐条判重 + 保留者保护 + 剔空硬闸）。
        var purgeBatchId = textValue(payload, "batch_id", 40);
        if (!/^B-\d{3,}$/.test(purgeBatchId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
          return true;
        }
        var purgeDrops = pendingIdList(payload.drop_ids);
        var purgeExpected = pendingIdList(payload.expected_drop_ids);
        if (purgeDrops === null || purgeExpected === null) {
          replyHost(tab, message, false, {
            code: "BAD_REQUEST",
            message: "drop_ids / expected_drop_ids 必须是中转站编号数组（最多 500 项）"
          });
          return true;
        }
        withWriteToken("/api/pending/batches/" + encodeURIComponent(purgeBatchId)
          + "/purge-duplicates", {
          method: "POST",
          headers: jsonHeaders,
          body: JSON.stringify({
            drop_ids: purgeDrops,
            expected_drop_ids: purgeExpected,
            allow_empty: payload.allow_empty === true
          })
        }).then(function (result) {
          var gone = (result && Array.isArray(result.deleted)) ? result.deleted : purgeDrops;
          emitPendingUpdated("delete", gone, result);
          done(result);
        }, fail);
        return true;
      }
      if (method === "pending.exam_force") {
        // 试卷级内容查重拦截后的显式放行：老师确认这套卷子仍要录入。
        var forceExamBatchId = textValue(payload, "batch_id", 40);
        if (!/^B-\d{3,}$/.test(forceExamBatchId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
          return true;
        }
        withWriteToken("/api/pending/batches/" + encodeURIComponent(forceExamBatchId)
          + "/exam-force", {
          method: "POST",
          headers: jsonHeaders,
          body: JSON.stringify({})
        }).then(function (result) {
          emitPendingUpdated("exam_force", [], result);
          done(result);
        }, fail);
        return true;
      }
      if (method === "pending.approve_all_status") {
        var jobBatchId = textValue(payload, "batch_id", 40);
        if (!/^B-\d{3,}$/.test(jobBatchId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
          return true;
        }
        fetchJson("/api/pending/batches/" + encodeURIComponent(jobBatchId)
          + "/approve-all/status").then(done, fail);
        return true;
      }
      if (method === "pending.approve_all") {
        // 整批后台入库：一次调用起后端线程，立刻回进度快照；前端随即退出审核面，
        // 不逐题触发 system.pending_updated，画布不再「存一刀闪一下」，也不撞限流。
        var allBatchId = textValue(payload, "batch_id", 40);
        if (!/^B-\d{3,}$/.test(allBatchId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
          return true;
        }
        withWriteToken("/api/pending/batches/" + encodeURIComponent(allBatchId) + "/approve-all", {
          method: "POST",
          headers: jsonHeaders,
          body: JSON.stringify({ engine: payload.engine === true })
        }).then(function (result) {
          done(result);
        }, fail);
        return true;
      }
      if (method === "pending.delete_batch") {
        // 整批删除：待审题、批次行与原卷资产一并清掉，主库不碰。
        var deleteBatchId = textValue(payload, "batch_id", 40);
        if (!/^B-\d{3,}$/.test(deleteBatchId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
          return true;
        }
        withWriteToken("/api/pending/batches/" + encodeURIComponent(deleteBatchId), {
          method: "DELETE",
          headers: jsonHeaders,
          body: JSON.stringify({})
        }).then(function (result) {
          emitPendingUpdated("delete_batch", [], result);
          done(result);
        }, fail);
        return true;
      }
      if (method === "pending.set_pages") {
        // 老师拖绿框微调后的坐标回写：只动页图清单，题目与审校状态一概不碰。
        var pageBatchId = textValue(payload, "batch_id", 40);
        if (!/^B-\d{3,}$/.test(pageBatchId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
          return true;
        }
        var pageList = payload.page_images;
        if (!Array.isArray(pageList) || !pageList.length || pageList.length > 40) {
          replyHost(tab, message, false, {
            code: "BAD_REQUEST",
            message: "page_images 必须是 1–40 项的数组"
          });
          return true;
        }
        withWriteToken("/api/pending/batches/" + encodeURIComponent(pageBatchId) + "/pages", {
          method: "POST",
          headers: jsonHeaders,
          body: JSON.stringify({ page_images: pageList })
        }).then(done, fail);
        return true;
      }
      if (method === "pending.save_draft") {
        var draftQuestions = payload.questions;
        if (!Array.isArray(draftQuestions) || !draftQuestions.length) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "缺少待暂存的题目数组" });
          return true;
        }
        if (draftQuestions.length > 500) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "一次最多暂存 500 道题" });
          return true;
        }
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
        return true;
      }
      var pendingId = textValue(payload, "pending_id", 80);
      if (!/^p_[A-Za-z0-9_-]{8,64}$/.test(pendingId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "中转站编号不合法" });
        return true;
      }
      if (method === "pending.delete") {
        withWriteToken("/api/pending/items/" + encodeURIComponent(pendingId) + "/delete", {
          method: "POST",
          headers: jsonHeaders,
          body: JSON.stringify({})
        }).then(function (result) {
          emitPendingUpdated("delete", [pendingId], result);
          done(result);
        }, fail);
        return true;
      }
      // 存入主库：命中回 409；覆盖/合并写 action，「放弃」不发；engine=true 转落 v2 引擎。
      var dupAction = textValue(payload, "action", 40);
      if (dupAction && dupAction !== "overwrite" && dupAction !== "merge_solution") {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "不认识的入库动作" });
        return true;
      }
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
          pluginId: tab.plugin.id
        });
        done(result);
      }, fail);
      return true;
    }

    if (method === "pending.pool_list" || method === "pending.pool_get") {
      // 重题池只读（军令 #32 · 第五步）：列表与单条都是「渲染对比」的原料。
      var poolReadPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (poolReadPermissions.indexOf("questions:read") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:read 权限，不能读取重题池"
        });
        return true;
      }
      var poolTier = poolTierValue(payload.tier);
      if (method === "pending.pool_list") {
        // 分页只读参数：limit 夹到 200（与底座 pending_pool.MAX_POOL_PAGE 同值），
        // offset 只认非负；不传就照老口径取全量，老前端一个字都不用改。
        var poolLimit = intValue(payload, "limit", 0, 1, 200);
        var poolOffset = intValue(payload, "offset", 0, 0, 1000000);
        var poolQuery = poolTier ? [poolTier.slice(1)] : [];
        if (poolLimit > 0) poolQuery.push("limit=" + poolLimit);
        if (poolOffset > 0) poolQuery.push("offset=" + poolOffset);
        var poolPath = "/api/pending/pool" + (poolQuery.length ? "?" + poolQuery.join("&") : "");
        fetchJson(poolPath).then(done, fail);
        return true;
      }
      var poolGetId = textValue(payload, "pool_id", 80);
      if (!/^pool_[A-Za-z0-9_-]{8,64}$/.test(poolGetId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "重题池编号不合法" });
        return true;
      }
      fetchJson("/api/pending/pool/" + encodeURIComponent(poolGetId) + poolTier).then(done, fail);
      return true;
    }

    if (method === "pending.pool_save") {
      // 源码回写：老师在新题源码区的编辑先静默存回池内文档，裁决再用最新值。
      // 只收题面四件；越权字段由底座 400 拒绝，宿主这里先挡明显不合规的载荷。
      var poolSavePermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (poolSavePermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能回写重题池源码"
        });
        return true;
      }
      var poolSaveId = textValue(payload, "pool_id", 80);
      if (!/^pool_[A-Za-z0-9_-]{8,64}$/.test(poolSaveId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "重题池编号不合法" });
        return true;
      }
      var poolSavePatch = plainObject(payload.patch);
      if (!poolSavePatch || !Object.keys(poolSavePatch).length) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "没有要保存的源码字段" });
        return true;
      }
      var poolSaveBody = JSON.stringify({ patch: poolSavePatch });
      if (poolSaveBody.length > 240000) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "源码内容过长" });
        return true;
      }
      withWriteToken("/api/pending/pool/" + encodeURIComponent(poolSaveId) + "/doc", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: poolSaveBody
      }).then(done, fail);
      return true;
    }

    if (method === "pending.pool_act") {
      // 池内四个动作（合并元数据 / 新增解析 / 不重复 / 删除）都写主库或写裁决记录：
      // 与入库同权、同走一次性写令牌；动作名必须在白名单里，底座不做「猜一个最像的」。
      var poolActPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (poolActPermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能裁决重题池"
        });
        return true;
      }
      var poolActId = textValue(payload, "pool_id", 80);
      var poolAction = textValue(payload, "action", 40);
      if (!/^pool_[A-Za-z0-9_-]{8,64}$/.test(poolActId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "重题池编号不合法" });
        return true;
      }
      if (POOL_ACTIONS.indexOf(poolAction) < 0) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "不认识的池内动作" });
        return true;
      }
      var poolActBody = { action: poolAction };
      var poolActResolutions = poolResolutions(payload.resolutions);
      if (poolActResolutions) poolActBody.resolutions = poolActResolutions;
      withWriteToken("/api/pending/pool/" + encodeURIComponent(poolActId) + "/act", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(poolActBody)
      }).then(function (result) {
        // 并元数据 / 新增解析 / 不重复都会动主库，各端要跟着回流；删除只动池子。
        if (result && result.written) {
          emit("system.question_updated", {
            action: poolAction === "keep_separate" ? "create" : "update",
            id: (result && (result.created_id || result.main_id)) || "",
            pluginId: tab.plugin.id
          });
        }
        done(result);
      }, fail);
      return true;
    }

    if (method === "pending.set_meta" || method === "pending.meta_history") {
      // 批次公共元数据：改一次，这一批所有题（含已入库的）立刻跟着改。
      var metaPermissions = (tab.plugin && tab.plugin.permissions) || [];
      var metaNeed = method === "pending.set_meta" ? "questions:write" : "questions:read";
      if (metaPermissions.indexOf(metaNeed) < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 " + metaNeed + " 权限，不能改批次公共元数据"
        });
        return true;
      }
      if (method === "pending.meta_history") {
        fetchJson("/api/pending/meta/history").then(done, fail);
        return true;
      }
      var metaBatchId = textValue(payload, "batch_id", 40);
      if (!/^B-\d{3,}$/.test(metaBatchId)) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "批次编号不合法" });
        return true;
      }
      var rawYear = payload.year;
      var metaYear = null;
      if (rawYear !== undefined && rawYear !== null && rawYear !== "") {
        var parsedYear = Number(rawYear);
        if (Number.isFinite(parsedYear)) metaYear = Math.floor(parsedYear);
      }
      var rawMonth = payload.month;
      var metaMonth = null;
      if (rawMonth !== undefined && rawMonth !== null && rawMonth !== "") {
        var parsedMonth = Number(rawMonth);
        if (Number.isFinite(parsedMonth)) metaMonth = Math.floor(parsedMonth);
      }
      var rawRound = payload.mock_round;
      var metaRound = null;
      if (rawRound !== undefined && rawRound !== null && rawRound !== "") {
        var parsedRound = Number(rawRound);
        if (Number.isFinite(parsedRound)) metaRound = Math.floor(parsedRound);
      }
      // 机构与明细学校已下线（2026-12-05）：考试主体只认字典 ID（school_id / school_ids），
      // 校名一个字节都不转手；老插件仍送 schools 校名时这里直接丢弃，不再帮忙建档换 ID。
      var metaSchoolIds = [];
      if (Array.isArray(payload.school_ids)) {
        payload.school_ids.slice(0, 24).forEach(function (item) {
          var schoolId = textValue({ v: item }, "v", 40);
          if (SCHOOL_ID_RE.test(schoolId)
              && metaSchoolIds.indexOf(schoolId) < 0) {
            metaSchoolIds.push(schoolId);
          }
        });
      }
      // 面板实际会发的公共字段一律放行：层级与字典主键曾经漏在这张白名单里。
      // 漏 exam_level 的后果：层级在宿主这一层被丢掉 → 底座回执里没有它 →
      // 面板值被回写成空 → 保存被「考试层级必填」拦下，真机等于用不了。
      var metaBody = {
        year: metaYear,
        region: textValue(payload, "region", 60),
        grade: textValue(payload, "grade", 20),
        body: textValue(payload, "body", 60),
        // 考试层级：7 条字典行之一，落题目 extensions，这里是它唯一的入口。
        exam_level: textValue(payload, "exam_level", 32),
        exam_type: textValue(payload, "exam_type", 60),
        month: metaMonth,
        mock_round: metaRound,
        semester: textValue(payload, "semester", 8),
        subject: textValue(payload, "subject", 40),
        school_ids: metaSchoolIds,
        // 顶部卷名可手改：display_name 是正式名，source_name 兼容批次卡片那一列。
        display_name: textValue(payload, "display_name", 120),
        source_name: textValue(payload, "source_name", 120)
      };
      // 字典整数主键：带哪枚转哪枚；没带就不送，后端按 PATCH 语义保留上一版。
      META_ID_KEYS.forEach(function (key) {
        if (!Object.prototype.hasOwnProperty.call(payload, key)) return;
        var idText = String(payload[key] == null ? "" : payload[key]).trim();
        var idNumber = Number(idText);
        // 空串＝老师清空这一格；脏值不送（后端 meta_id() 见脏值会 400，还顺手清掉旧值）。
        if (!idText) metaBody[key] = "";
        else if (Number.isFinite(idNumber) && idNumber > 0 && Math.floor(idNumber) === idNumber) {
          metaBody[key] = idNumber;
        }
      });
      // 学校主键是 sch_ 串（不在整数表里）：空串＝老师把学校摘掉了。
      if (Object.prototype.hasOwnProperty.call(payload, "school_id")) {
        var metaSchoolKey = textValue(payload, "school_id", 40);
        metaBody.school_id = SCHOOL_ID_RE.test(metaSchoolKey) ? metaSchoolKey : "";
      }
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

  /** relay() 的「Meta」分支族：不属本族立刻返回 false，办完返回 true。 */
  function relayMeta(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var pluginId = ctx.pluginId, base = ctx.base, sharedBase = ctx.sharedBase;
    var done = ctx.done, fail = ctx.fail, failWith = ctx.failWith;
    var emitPendingUpdated = ctx.emitPendingUpdated;

    if (method.indexOf("meta.") !== 0) return false;

    if (method === "meta.schools" || method === "meta.region_picks") {
      // 字典读：学校、参考地区频次。任何有 questions:read 的插件都能查。
      var dictPerms = (tab.plugin && tab.plugin.permissions) || [];
      if (dictPerms.indexOf("questions:read") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:read 权限，不能读数据字典"
        });
        return true;
      }
      if (method === "meta.region_picks") {
        // 地区频次：一次回稀疏表，前端按 region.id 取次数排序。
        fetchJson("/api/meta/regions/picks").then(done, fail);
        return true;
      }
      var dictQuery = textValue(payload, "q", 60);
      var dictLimit = intValue(payload, "limit", 30, 1, 50);
      fetchJson("/api/meta/schools?limit=" + dictLimit
        + (dictQuery ? "&q=" + encodeURIComponent(dictQuery) : "")).then(done, fail);
      return true;
    }

    if (method === "meta.school_create" || method === "meta.school_update"
        || method === "meta.school_suggest"
        || method === "meta.school_pick" || method === "meta.region_pick") {
      // 字典写：建档、修改、AI 补全、记一次使用频次。令牌照旧只在宿主手里。
      var dictWrites = (tab.plugin && tab.plugin.permissions) || [];
      if (dictWrites.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能改数据字典"
        });
        return true;
      }
      var dictHeaders = { "Content-Type": "application/json" };
      if (method === "meta.school_update") {
        // 按学校编号改全称 / 简称：编号不合法就地拒发，不改学校 ID 与任何题库外键。
        var updateId = textValue(payload, "id", 40);
        if (!SCHOOL_ID_RE.test(updateId)) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "学校编号不合法" });
          return true;
        }
        var updateFull = textValue(payload, "full_name", 120);
        if (!updateFull) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "学校全称不能为空" });
          return true;
        }
        withWriteToken("/api/meta/schools/update", {
          method: "POST",
          headers: dictHeaders,
          body: JSON.stringify({
            id: updateId,
            full_name: updateFull,
            short_name: textValue(payload, "short_name", 60),
            region: textValue(payload, "region", 60)
          })
        }).then(done, fail);
        return true;
      }
      if (method === "meta.school_pick") {
        // 选中回执：只累加次数与时间，不建档、不改学校行。
        // 编号不合法的回执就地回「未记录」，不往底座送一次注定被拒的写请求。
        var pickCode = textValue(payload, "code", 40);
        if (!SCHOOL_ID_RE.test(pickCode)) {
          done({ code: pickCode, recorded: false, pick_count: 0 });
          return true;
        }
        withWriteToken("/api/meta/schools/pick", {
          method: "POST",
          headers: dictHeaders,
          body: JSON.stringify({ code: pickCode })
        }).then(done, fail);
        return true;
      }
      if (method === "meta.region_pick") {
        // 地区选中回执：只累加次数与时间，不改区划字典。
        // 编号不合法的回执就地回「未记录」，不往底座送一次注定被拒的写请求。
        var regionPickId = intValue(payload, "region_id", 0, 1, 1000000);
        if (!regionPickId) {
          done({ region_id: 0, recorded: false, pick_count: 0 });
          return true;
        }
        withWriteToken("/api/meta/regions/pick", {
          method: "POST",
          headers: dictHeaders,
          body: JSON.stringify({ region_id: regionPickId })
        }).then(done, fail);
        return true;
      }
      if (method === "meta.school_suggest") {
        var suggestName = textValue(payload, "short_name", 60);
        if (!suggestName) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "先填一个简称，才能让 AI 补全" });
          return true;
        }
        withWriteToken("/api/meta/schools/suggest", {
          method: "POST",
          headers: dictHeaders,
          timeout: AGENT_TIMEOUT_MS,
          body: JSON.stringify({
            short_name: suggestName,
            region: textValue(payload, "region", 60)
          })
        }).then(done, fail);
        return true;
      }
      var schoolFull = textValue(payload, "full_name", 120);
      if (!schoolFull) {
        replyHost(tab, message, false, { code: "BAD_REQUEST", message: "学校全称不能为空" });
        return true;
      }
      withWriteToken("/api/meta/schools", {
        method: "POST",
        headers: dictHeaders,
        body: JSON.stringify({
          full_name: schoolFull,
          short_name: textValue(payload, "short_name", 60),
          // 地区文本一并带上：底座 upsert_school 用「省核心名+市核心名」反查 region_id；
          // 少这一行，新建学校在引擎里就永远没有地区。
          region: textValue(payload, "region", 60)
        })
      }).then(done, fail);
      return true;
    }

    return false;
  }

  /** relay() 的「Layout」分支族：本地 YOLO 模型仓库。 */
  function relayLayout(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var done = ctx.done, fail = ctx.fail;

    if (method.indexOf("layout.") !== 0) return false;

    if (method === "layout.model_status") {
      // 只读：模型是否落地、本机有没有显卡加速、下载进度。不出网、不碰库。
      fetchJson("/api/layout/models/status").then(done, fail);
      return true;
    }

    if (method === "layout.model_download") {
      // 出网口子：老师点【下载】才走到这里；地址只由底座配置决定。
      var layoutPermissions = (tab.plugin && tab.plugin.permissions) || [];
      if (layoutPermissions.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, {
          code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能下载本地模型"
        });
        return true;
      }
      var modelKind = textValue(payload, "kind", 16);
      if (modelKind !== "full" && modelKind !== "quantized") {
        replyHost(tab, message, false, {
          code: "BAD_REQUEST",
          message: "模型编号只认 full / quantized"
        });
        return true;
      }
      withWriteToken("/api/layout/models/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: modelKind })
      }).then(done, fail);
      return true;
    }

    return false;
  }

  /** relay() 的「Models」分支族：注册表只读＋MinerU 一键装＋配置勾选代笔。 */
  function relayModels(ctx) {
    var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
    var done = ctx.done, fail = ctx.fail;

    if (method.indexOf("models.") !== 0) return false;

    if (method === "models.registry_status") {
      // 只读：目录×三态＋硬件快照＋档位表＋默认选择。不出网、不碰库。
      fetchJson("/api/models/registry?probe=" + ((payload && payload.probe === 0) ? "0" : "1")).then(done, fail);
      return true;
    }

    if (method === "models.mineru_status") {
      // 只读：安装进度（state/step/人话），配置页轮询用。
      fetchJson("/api/models/mineru/status").then(done, fail);
      return true;
    }

    if (method === "models.mineru_install" || method === "models.prefs_save") {
      // 写口：安装会出网（老师点击才发起），勾选代笔进请求插件自身目录；都要写令牌。
      var modelPerms = (tab.plugin && tab.plugin.permissions) || [];
      if (modelPerms.indexOf("questions:write") < 0) {
        replyHost(tab, message, false, { code: "FORBIDDEN",
          message: "插件未声明 questions:write 权限，不能改模型配置" });
        return true;
      }
      if (method === "models.prefs_save") {
        // 没目录就没有勾选语义：只许声明了 models.catalog 的插件代笔（后端同样校验）。
        var modelCaps = (tab.plugin && tab.plugin.capabilities) || [];
        if (modelCaps.indexOf("models.catalog") < 0) {
          replyHost(tab, message, false, { code: "FORBIDDEN", message: "插件未声明 models.catalog 能力，没有模型目录就没有勾选语义" });
          return true;
        }
      }
      if (method === "models.mineru_install") {
        withWriteToken("/api/models/mineru/install", { method: "POST",
          headers: { "Content-Type": "application/json" }, body: "{}" }).then(done, fail);
        return true;
      }
      var body = {};
      if (payload && Array.isArray(payload.disabled)) {
        var disabled = [];
        payload.disabled.forEach(function (item) {
          var id = String(item == null ? "" : item);
          if (id && id.length <= 80 && disabled.indexOf(id) < 0 && disabled.length < 64) disabled.push(id);
        });
        body.disabled = disabled;
      }
      ["default_layout", "default_recognize", "auto_image_seat", "auto_formula_seat"].forEach(function (key) {
        if (payload && payload[key] !== undefined) body[key] = textValue(payload, key, 80);
      });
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
      relayLayout: relayLayout,
      relayMeta: relayMeta,
      relayModels: relayModels,
      relayPending: relayPending,
      relayText: relayText,
    };
  }

  global.JzoStageRelayIo = { create: create };
})(window);
