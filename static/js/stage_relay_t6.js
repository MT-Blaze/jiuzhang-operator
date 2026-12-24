/**
 * stage_relay_t6.js —— 本地 MinerU 卸载转发＋整批打回（org.jiuzhang.editor）。
 *
 * 本地 VLM（千问/书生/面壁）与 RapidOCR/YOLO 模型已整体下架，相关安装/状态/卸载口子
 * 一并移除；这里只留本地 MinerU 的卸载写口与 pending.return_batch。
 * 写口一律宿主代持一次性令牌；插件只递 sanitized 形状。
 */
(function (global) {
  "use strict";

  function create(deps) {
    var replyHost = deps.replyHost;
    var textValue = deps.textValue;
    var withWriteToken = deps.withWriteToken;

    /** relay() 的「T6」分支族：本地 MinerU 卸载＋整批打回写口。 */
    function relayT6(ctx) {
      var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
      var done = ctx.done, fail = ctx.fail;

      if (method === "models.uninstall_mineru") {
        // 写口：卸载先停服再删 engines/mineru/ 目录（老师点击＋确认发起），要写令牌＋questions:write。
        var uninstallPerms = (tab.plugin && tab.plugin.permissions) || [];
        if (uninstallPerms.indexOf("questions:write") < 0) {
          replyHost(tab, message, false, { code: "FORBIDDEN",
            message: "插件未声明 questions:write 权限，不能卸载本地引擎" });
          return true;
        }
        withWriteToken("/api/models/mineru/uninstall", { method: "POST",
          headers: { "Content-Type": "application/json" }, body: "{}" }).then(done, fail);
        return true;
      }

      if (method === "pending.return_batch") {
        // 写口：整批打回收集框（源文件＋元数据原样），未入库随批作废、已入库留库。
        var returnPerms = (tab.plugin && tab.plugin.permissions) || [];
        if (returnPerms.indexOf("questions:write") < 0) {
          replyHost(tab, message, false, { code: "FORBIDDEN",
            message: "插件未声明 questions:write 权限，不能整批打回重新识别" });
          return true;
        }
        var returnBody = { batch_id: textValue(payload || {}, "batch_id", 40) };
        withWriteToken("/api/pending/return_batch", { method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(returnBody), timeout: 120000 }).then(done, fail);
        return true;
      }

      return false;
    }

    return { relayT6: relayT6 };
  }

  global.JzoStageRelayT6 = { create: create };
})(window);
