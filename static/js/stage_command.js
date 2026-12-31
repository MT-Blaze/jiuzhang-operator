(function (global) {
  "use strict";
  function create(deps) {
    var PROTOCOL = deps.PROTOCOL;
    var RELAY_TIMEOUT_MS = deps.RELAY_TIMEOUT_MS;
    var activate = deps.activate;
    var dock = deps.dock;
    var fetchJson = deps.fetchJson;
    var findPluginTab = deps.findPluginTab;
    var notify = deps.notify;
    var openPlugin = deps.openPlugin;
    var plainObject = deps.plainObject;
    var request = deps.request;
    var stageState = deps.stageState;
    var textValue = deps.textValue;
  var RELAY_METHODS = [
    "bank.list", "bank.stats", "bank.get", "bank.update",
    "bank.engine_meta", "bank.engine_knowledge", "bank.engine_create",
    "bank.dashboard_stats", "bank.dashboard_heatmap",
    "bank.dedupe_groups", "bank.dedupe_merge",
    "bank.paper_catalog",
    "basket.list", "basket.add", "basket.remove", "basket.clear",
    "asset.upload",
    "asset.blacklist",
    "asset.read",
    "pending.batch_list", "pending.batch_progress", "pending.list", "pending.save_draft",
    "pending.approve", "pending.delete", "pending.delete_batch",
    "pending.approve_all", "pending.approve_all_status",
    "pending.set_pages",
    "pending.duplicate",
    "pending.set_meta", "pending.meta_history", "pending.workspace_globals",
    "pending.batch_duplicates", "pending.purge_duplicates",
    "pending.pool_list", "pending.pool_get", "pending.pool_act", "pending.pool_save",
    "meta.schools", "meta.school_create", "meta.school_update", "meta.school_suggest",
    "meta.school_pick",
    "meta.region_picks", "meta.region_pick",
    "ingest.files",
    "models.registry_status",
    "models.mineru_install", "models.mineru_status", "models.prefs_save", "models.uninstall_mineru", "pending.return_batch",
    "draft.save", "draft.load",
    "paper.config_load", "paper.config_save",
    "paper.records_list", "paper.records_get", "paper.records_save", "paper.records_delete",
    "paper.preview", "paper.export", "paper.pandoc_status",
    "lecture.sessions_load", "lecture.sessions_save",
    "bank.search",
    "text.clean_latex",
    "ui.params.set", "editor.apply_patch",
    "stage.overlay", "stage.portal",
    "dict.catalog", "dict.open", "dict.globals_get", "dict.globals_save",
    "command.list", "command.execute",
    "ai.center", "ai.account_save", "ai.account_delete",
    "ai.assign", "ai.models", "ai.recognize",
    "ai.complete"
  ];
  var AI_ONLY_METHODS = [
    "ui.params.set", "editor.apply_patch",
    "ai.center", "ai.account_save", "ai.account_delete",
    "ai.assign", "ai.models", "ai.recognize", "ai.complete"
  ];
  var AGENT_READ_METHODS = [];
  var AGENT_TIMEOUT_MS = 60000;      // 模型一轮回答可以慢，但不能无限等
  var CLEAN_TEXT_MAX = 20000;        // 与 /api/agent/clean_latex 的入参上限一致
  var bankProviderCall = null;
  function hasCapability(tab, capability) {
    var list = tab.plugin && tab.plugin.capabilities;
    return Array.isArray(list) && list.indexOf(capability) >= 0;
  }
  function bankProviderBase() {
    return "/api/bank/plugins/" + encodeURIComponent(stageState.bankProviderId);
  }
  function loadBankProvider() {
    if (!bankProviderCall) {
      bankProviderCall = fetchJson("/api/bank/provider").then(function (info) {
        var id = info && info.plugin_id;
        if (typeof id === "string" && id) stageState.bankProviderId = id;
        return info;
      }, function () { return null; });
    }
    return bankProviderCall;
  }
  loadBankProvider();   // 启动即取；插件要等用户点击才激活，届时已解析完
  var RELAY_WINDOW_MS = 10000;
  var RELAY_MAX_PER_WINDOW = 80;
  var EXAM_POINT_ID_RE = /^tp_(bo|ch|se|kx)[0-9a-f]{8}$/;
  var COMMAND_ID_RE = /^[a-z0-9][a-z0-9_]*(?:[.-][a-z0-9_]+){2,7}$/;
  var COMMAND_CONTEXT_MAX = 16384;
  var COMMAND_READY_TIMEOUT_MS = 10000;
  var COMMAND_MAX_HOPS = 4;
  var COMMAND_RESULT_MAX = 65536;        // result 序列化后字节上限（64 KB）
  var COMMAND_PENDING_MS = 1000;         // 超过 1 秒未回，先给调用方一条 pending 通知
  var COMMAND_QUEUE_MAX = 8;             // 同一目标同时挂起的命令上限
  var COMMAND_AUTO_TAB_MAX = 5;          // 命令自动打开的画布页签上限
  var commandIndex = Object.create(null);    // 命令 id → 登记条目
  var pluginCatalog = Object.create(null);   // 插件 id → 清单条目（找目标 iframe 用）
  var commandQueues = Object.create(null);   // 目标 key → { tail, depth }（串行队列）
  function setPluginCatalog(plugins) {
    var nextIndex = Object.create(null);
    var nextPlugins = Object.create(null);
    (Array.isArray(plugins) ? plugins : []).forEach(function (plugin) {
      if (!plugin || typeof plugin.id !== "string" || !plugin.id) return;
      nextPlugins[plugin.id] = plugin;
      if (plugin.enabled === false) return;
      (Array.isArray(plugin.commands) ? plugin.commands : []).forEach(function (command) {
        if (!command || typeof command.id !== "string" || nextIndex[command.id]) return;
        nextIndex[command.id] = {
          id: command.id,
          title: typeof command.title === "string" ? command.title : command.id,
          plugin_id: plugin.id,
          plugin_name: plugin.name || plugin.id,
          requires_user: command.requires_user === true,
          description: typeof command.description === "string" ? command.description : "",
          params_schema: plainObject(command.params_schema),
          returns: typeof command.returns === "string" ? command.returns : "" }; });
    });
    commandIndex = nextIndex;
    pluginCatalog = nextPlugins;
  }
  function listCommands() {
    return Object.keys(commandIndex).sort().map(function (id) {
      var item = commandIndex[id];
      return {
        id: item.id,
        title: item.title,
        plugin_id: item.plugin_id,
        plugin_name: item.plugin_name,
        requires_user: item.requires_user === true,
        description: item.description,
        params_schema: item.params_schema,
        returns: item.returns };
    });
  }
  function commandTarget(pluginId) {
    var tab = findPluginTab(pluginId);
    if (tab && tab.state === "live" && tab.frame && tab.ready) return tab;
    for (var i = 0; i < stageState.panels.length; i += 1) {
      if (stageState.panels[i].plugin && stageState.panels[i].plugin.id === pluginId && stageState.panels[i].frame) {
        return stageState.panels[i]; }
    }
    return tab;
  }
  function waitCommandReady(tab, timeoutMs) {
    return new Promise(function (resolve, reject) {
      var started = Date.now();
      function notReady(message) {
        var error = new Error(message);
        error.code = "NOT_READY";
        reject(error); }
      (function tick() {
        if (tab.state === "live" && tab.ready && tab.frame) { resolve(tab); return; }
        if (tab.state === "error") { notReady("目标插件加载失败"); return; }
        if (Date.now() - started > timeoutMs) {
          notReady("目标插件在 " + Math.round(timeoutMs / 1000) + " 秒内没有就绪");
          return; }
        window.setTimeout(tick, 200);
      })();
    });
  }
  function commandError(code, message) {
    var error = new Error(message);
    error.code = code;
    return error;
  }
  function commandResultBytes(value) {
    var text;
    try {
      text = JSON.stringify(value === undefined ? {} : value);
    } catch (error) {
      return -1;
    }
    if (typeof text !== "string") return 0;
    if (typeof TextEncoder === "function") {
      try { return new TextEncoder().encode(text).length; } catch (error) { return text.length; }
    }
    return text.length;
  }
  function queueCommand(target, task) {
    var key = (target.kind || "tab") + ":"
      + (target.key || (target.plugin && target.plugin.id) || "unknown");
    var queue = commandQueues[key];
    if (!queue) {
      queue = { tail: Promise.resolve(), depth: 0 };
      commandQueues[key] = queue;
    }
    if (queue.depth >= COMMAND_QUEUE_MAX) {
      return Promise.reject(commandError("COMMAND_BUSY",
        "目标插件已有 " + COMMAND_QUEUE_MAX + " 条命令在排队，请稍后再试"));
    }
    queue.depth += 1;
    function release() {
      queue.depth -= 1;
      if (queue.depth <= 0 && commandQueues[key] === queue) delete commandQueues[key];
    }
    var result = queue.tail.then(function () { return task(); });
    queue.tail = result.then(release, release);   // 失败也要放行下一条
    return result;
  }
  function commandOpenedTabs() {
    return stageState.tabs.filter(function (tab) { return tab.openedByCommand === true; }).length;
  }
  function confirmCommand(caller, entry, decide) {
    if (!window.JzoDialogs || typeof window.JzoDialogs.confirm !== "function") {
      decide(false);
      return;
    }
    var callerName = (caller.plugin && (caller.plugin.name || caller.plugin.id)) || "调用方插件";
    window.JzoDialogs.confirm({
      title: "允许执行这条命令？",
      message: "「" + callerName + "」请求执行「" + entry.title + "」（" + entry.id + "），由「"
        + entry.plugin_name + "」处理。这条命令会改动数据或外部状态，请确认这是你要做的事。",
      confirmText: "允许执行",
      cancelText: "拒绝",
      anchor: document.activeElement && typeof document.activeElement.focus === "function"
        ? document.activeElement : null,
      onAccept: function () { decide(true); },
      onCancel: function () { decide(false); }
    });
  }
  function executeCommand(caller, payload, done, failWith) {
    var commandId = textValue(payload, "command_id", 120);
    if (!COMMAND_ID_RE.test(commandId)) {
      failWith("BAD_REQUEST", "command_id 缺失或形状不对（小写反向域名、至少三段）");
      return;
    }
    var context = plainObject(payload.context);
    var encoded = "";
    try { encoded = JSON.stringify(context); } catch (error) { encoded = "!"; }
    if (encoded.length > COMMAND_CONTEXT_MAX) {
      failWith("BAD_REQUEST", "context 超过 " + COMMAND_CONTEXT_MAX + " 字符上限");
      return;
    }
    var entry = commandIndex[commandId];
    if (!entry) {
      failWith("COMMAND_NOT_FOUND",
        "能力字典里没有命令「" + commandId + "」：目标插件未安装、已停用或没有声明它");
      return;
    }
    var plugin = pluginCatalog[entry.plugin_id];
    if (!plugin) {
      failWith("COMMAND_TARGET_MISSING",
        "命令「" + commandId + "」登记的插件 " + entry.plugin_id + " 不在当前清单里");
      return;
    }
    var trace = Array.isArray(payload.trace) ? payload.trace.filter(function (item) {
      return typeof item === "string" && item.length > 0 && item.length <= 80;
    }).slice(0, COMMAND_MAX_HOPS) : [];
    if (trace.length >= COMMAND_MAX_HOPS) {
      failWith("COMMAND_LOOP",
        "命令转发已超过 " + COMMAND_MAX_HOPS + " 层，疑似循环调用，已中断");
      return;
    }
    if (entry.requires_user) {
      confirmCommand(caller, entry, function (allowed) {
        if (!allowed) {
          failWith("COMMAND_DENIED", "命令「" + commandId + "」需要用户当场确认，已取消执行");
          return; }
        dispatchCommand(caller, entry, plugin, commandId, context, trace, done, failWith); });
      return;
    }
    dispatchCommand(caller, entry, plugin, commandId, context, trace, done, failWith);
  }
  function dispatchCommand(caller, entry, plugin, commandId, context, trace, done, failWith) {
    if (plugin.headless === true) {
      failWith("COMMAND_HEADLESS",
        "「" + entry.plugin_name + "」是无界面插件，数据命令由底座直接执行，不经 iframe 转发");
      return;
    }
    var handle = commandTarget(plugin.id);
    var ready;
    if (!handle) {
      if (commandOpenedTabs() >= COMMAND_AUTO_TAB_MAX) {
        failWith("COMMAND_LIMIT", "命令自动打开的页签已达 " + COMMAND_AUTO_TAB_MAX
          + " 个上限，请先关掉一些页签再试");
        return; }
      handle = openPlugin(plugin);
      if (!handle) {
        failWith("COMMAND_TARGET_MISSING", "命令「" + commandId + "」的目标插件没有可加载的入口页");
        return; }
      handle.openedByCommand = true;
      dock("命令「" + entry.title + "」需要「" + entry.plugin_name + "」，已为它开一个画布页。",
        "stage.command.open");
      ready = waitCommandReady(handle, COMMAND_READY_TIMEOUT_MS);
    } else if (handle.kind === "panel") {
      ready = Promise.resolve(handle);
    } else if (handle.state === "live" && handle.ready) {
      ready = Promise.resolve(handle);
    } else {
      activate(handle.key);   // 休眠页签：唤醒后再发，避免请求打在空窗口上
      ready = waitCommandReady(handle, COMMAND_READY_TIMEOUT_MS);
    }
    var settled = false;
    var pendingTimer = window.setTimeout(function () {
      if (settled) return;
      notify(caller, "command.pending", {
        command_id: commandId,
        code: "COMMAND_PENDING",
        target_plugin_id: entry.plugin_id,
        message: "命令「" + entry.title + "」仍在「" + entry.plugin_name + "」排队或执行中" });
      dock("命令「" + entry.title + "」超过 1 秒未回，已向调用方发出排队提示。",
        "stage.command.pending");
    }, COMMAND_PENDING_MS);
    function settle() {
      if (settled) return false;
      settled = true;
      window.clearTimeout(pendingTimer);
      return true;
    }
    ready.then(function (target) {
      return queueCommand(target, function () {
        return request(target, "command.execute", {
          command_id: commandId,
          context: context,
          from: (caller.plugin && caller.plugin.id) || "",
          trace: trace.concat([entry.plugin_id]) }); });
    }).then(function (result) {
      if (!settle()) return;
      var bytes = commandResultBytes(result);
      if (bytes < 0) {
        failWith("COMMAND_RESULT_INVALID",
          "命令「" + commandId + "」的返回值无法序列化（可能含循环引用）", false);
        return; }
      if (bytes > COMMAND_RESULT_MAX) {
        failWith("COMMAND_RESULT_TOO_LARGE", "命令「" + commandId + "」的结果序列化后 "
          + bytes + " 字节，超过 " + COMMAND_RESULT_MAX + " 字节上限；请分页或改由宿主 API 拉取",
          false);
        return; }
      done({ command_id: commandId, plugin_id: entry.plugin_id, result: result });
    }, function (error) {
      if (!settle()) return;
      var code = error && error.code;
      var mapped = code === "NOT_READY" ? "COMMAND_NOT_READY"
        : (code === "COMMAND_BUSY" ? "COMMAND_BUSY" : "COMMAND_FAILED");
      failWith(mapped,
        "命令「" + commandId + "」执行失败：" + ((error && error.message) || "未知原因"), false);
    });
  }
  function replyHost(tab, message, ok, value) {
    if (!tab.frame || !tab.frame.contentWindow) return;
    var aiLines = (value && Array.isArray(value.ai_log)) ? value.ai_log : [];
    aiLines.forEach(function (line) {
      if (typeof line === "string" && line) dock(line, "editor.ai", "info");
    });
    var packet = { protocol: PROTOCOL, id: message.id, kind: "response", ok: ok };
    if (ok) {
      packet.result = value === undefined ? {} : value;
    } else {
      packet.error = {
        code: (value && value.code) || "HOST_ERROR",
        message: (value && value.message) || "宿主拒绝了请求",
        retryable: Boolean(value && value.retryable) };
      if (value && value.existing_id) packet.error.existing_id = String(value.existing_id);
      if (value && value.duplicate === true) packet.error.duplicate = true;
      if (value && value.answer_mismatch === true) packet.error.answer_mismatch = true;
      if (value && value.existing_answer) {
        packet.error.existing_answer = String(value.existing_answer); }
      if (value && value.incoming_answer) {
        packet.error.incoming_answer = String(value.incoming_answer); }
      if (value && value.code) packet.error.detail_code = String(value.code);
    }
    try {
      tab.frame.contentWindow.postMessage(packet, "*");
    } catch (error) {
    }
  }
  function relayBudget(tab) {
    var now = Date.now();
    if (!tab.relayWindow || now - tab.relayWindow > RELAY_WINDOW_MS) {
      tab.relayWindow = now;
      tab.relayCount = 0;
    }
    tab.relayCount += 1;
    return tab.relayCount <= RELAY_MAX_PER_WINDOW;
  }
    return {
      AGENT_READ_METHODS: AGENT_READ_METHODS,
      AGENT_TIMEOUT_MS: AGENT_TIMEOUT_MS,
      AI_ONLY_METHODS: AI_ONLY_METHODS,
      CLEAN_TEXT_MAX: CLEAN_TEXT_MAX,
      COMMAND_AUTO_TAB_MAX: COMMAND_AUTO_TAB_MAX,
      COMMAND_CONTEXT_MAX: COMMAND_CONTEXT_MAX,
      COMMAND_ID_RE: COMMAND_ID_RE,
      COMMAND_MAX_HOPS: COMMAND_MAX_HOPS,
      COMMAND_PENDING_MS: COMMAND_PENDING_MS,
      COMMAND_QUEUE_MAX: COMMAND_QUEUE_MAX,
      COMMAND_READY_TIMEOUT_MS: COMMAND_READY_TIMEOUT_MS,
      COMMAND_RESULT_MAX: COMMAND_RESULT_MAX,
      RELAY_MAX_PER_WINDOW: RELAY_MAX_PER_WINDOW,
      RELAY_METHODS: RELAY_METHODS,
      RELAY_WINDOW_MS: RELAY_WINDOW_MS,
      EXAM_POINT_ID_RE: EXAM_POINT_ID_RE,
      bankProviderBase: bankProviderBase,
      bankProviderCall: bankProviderCall,
      commandError: commandError,
      commandIndex: commandIndex,
      commandOpenedTabs: commandOpenedTabs,
      commandQueues: commandQueues,
      commandResultBytes: commandResultBytes,
      commandTarget: commandTarget,
      confirmCommand: confirmCommand,
      dispatchCommand: dispatchCommand,
      executeCommand: executeCommand,
      hasCapability: hasCapability,
      listCommands: listCommands,
      loadBankProvider: loadBankProvider,
      pluginCatalog: pluginCatalog,
      queueCommand: queueCommand,
      relayBudget: relayBudget,
      replyHost: replyHost,
      setPluginCatalog: setPluginCatalog,
      waitCommandReady: waitCommandReady,
    };
  }
  global.JzoStageCommand = { create: create };
})(window);
