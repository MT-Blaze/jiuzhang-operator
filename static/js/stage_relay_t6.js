(function (global) {
  "use strict";
  function create(deps) {
    var replyHost = deps.replyHost;
    var textValue = deps.textValue;
    var withWriteToken = deps.withWriteToken;
    function relayT6(ctx) {
      var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
      var done = ctx.done, fail = ctx.fail;
      if (method === "models.uninstall_mineru") {
        var uninstallPerms = (tab.plugin && tab.plugin.permissions) || [];
        if (uninstallPerms.indexOf("questions:write") < 0) {
          replyHost(tab, message, false, { code: "FORBIDDEN",
            message: "插件未声明 questions:write 权限，不能卸载本地引擎" });
          return true; }
        withWriteToken("/api/models/mineru/uninstall", { method: "POST",
          headers: { "Content-Type": "application/json" }, body: "{}" }).then(done, fail);
        return true; }
      if (method === "pending.return_batch") {
        var returnPerms = (tab.plugin && tab.plugin.permissions) || [];
        if (returnPerms.indexOf("questions:write") < 0) {
          replyHost(tab, message, false, { code: "FORBIDDEN",
            message: "插件未声明 questions:write 权限，不能整批打回重新识别" });
          return true; }
        var returnBody = { batch_id: textValue(payload || {}, "batch_id", 40) };
        withWriteToken("/api/pending/return_batch", { method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(returnBody), timeout: 120000 }).then(done, fail);
        return true; }
      return false;
    }
    return { relayT6: relayT6 };
  }
  global.JzoStageRelayT6 = { create: create };
})(window);
