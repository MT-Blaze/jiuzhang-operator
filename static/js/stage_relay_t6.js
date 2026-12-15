/* T6 转发家族：本地 VLM 安装/进度＋整批打回。
 *
 * 与 stage_relay_io.js 同一套 create(deps) 口径，独立成文件是为了整块下架：
 * 删本文件＋workspace.html 的 script 行＋stage.js 里 relayT6 两处点名即可，
 * 不留残余。写口一律宿主代持一次性令牌；插件只递 sanitized 形状。
 */
(function (global) {
  "use strict";

  function create(deps) {
    var fetchJson = deps.fetchJson;
    var intValue = deps.intValue;
    var replyHost = deps.replyHost;
    var textValue = deps.textValue;
    var withWriteToken = deps.withWriteToken;

    /** relay() 的「T6」分支族：本地 VLM / OCR 安装只读与点击发起＋整批打回写口。 */
    function relayT6(ctx) {
      var tab = ctx.tab, message = ctx.message, method = ctx.method, payload = ctx.payload;
      var done = ctx.done, fail = ctx.fail;

      if (method === "models.vlm_status") {
        // 只读：engines/vlm 千问座安装进度（state/step/人话），配置页轮询用。
        fetchJson("/api/models/vlm/status").then(done, fail);
        return true;
      }

      if (method === "models.vlm_intern_status") {
        // 只读：本地 VLM·书生座安装进度（安装接线卡座5），配置页轮询用。
        fetchJson("/api/models/vlm_intern/status").then(done, fail);
        return true;
      }

      if (method === "models.vlm_minicpm_status") {
        // 只读：本地 VLM·面壁座安装进度（安装接线卡座6），配置页轮询用。
        fetchJson("/api/models/vlm_minicpm/status").then(done, fail);
        return true;
      }

      if (method === "models.ocr_status") {
        // 只读：RapidOCR·准权重安装进度（2.20.0 卡§6），配置页轮询用。
        fetchJson("/api/models/ocr/status").then(done, fail);
        return true;
      }

      if (method === "models.vlm_install") {
        // 写口：安装会出网（老师点击才发起），要写令牌＋questions:write。
        var installPerms = (tab.plugin && tab.plugin.permissions) || [];
        if (installPerms.indexOf("questions:write") < 0) {
          replyHost(tab, message, false, { code: "FORBIDDEN",
            message: "插件未声明 questions:write 权限，不能发起本地 VLM 安装" });
          return true;
        }
        withWriteToken("/api/models/vlm/install", { method: "POST",
          headers: { "Content-Type": "application/json" }, body: "{}" }).then(done, fail);
        return true;
      }

      if (method === "models.vlm_intern_install") {
        // 写口：书生座 GGUF 下载会出网（老师点击才发起），要写令牌＋questions:write。
        var internPerms = (tab.plugin && tab.plugin.permissions) || [];
        if (internPerms.indexOf("questions:write") < 0) {
          replyHost(tab, message, false, { code: "FORBIDDEN",
            message: "插件未声明 questions:write 权限，不能发起本地 VLM·书生安装" });
          return true;
        }
        withWriteToken("/api/models/vlm_intern/install", { method: "POST",
          headers: { "Content-Type": "application/json" }, body: "{}" }).then(done, fail);
        return true;
      }

      if (method === "models.vlm_minicpm_install") {
        // 写口：面壁座 GGUF 下载会出网（老师点击才发起），要写令牌＋questions:write。
        var minicpmPerms = (tab.plugin && tab.plugin.permissions) || [];
        if (minicpmPerms.indexOf("questions:write") < 0) {
          replyHost(tab, message, false, { code: "FORBIDDEN",
            message: "插件未声明 questions:write 权限，不能发起本地 VLM·面壁安装" });
          return true;
        }
        withWriteToken("/api/models/vlm_minicpm/install", { method: "POST",
          headers: { "Content-Type": "application/json" }, body: "{}" }).then(done, fail);
        return true;
      }

      if (method === "models.ocr_install") {
        // 写口：准档权重下载会出网（老师点击才发起），要写令牌＋questions:write。
        var ocrPerms = (tab.plugin && tab.plugin.permissions) || [];
        if (ocrPerms.indexOf("questions:write") < 0) {
          replyHost(tab, message, false, { code: "FORBIDDEN",
            message: "插件未声明 questions:write 权限，不能发起 RapidOCR 准档安装" });
          return true;
        }
        withWriteToken("/api/models/ocr/install", { method: "POST",
          headers: { "Content-Type": "application/json" }, body: "{}" }).then(done, fail);
        return true;
      }

      if (method === "models.uninstall_vlm" || method === "models.uninstall_mineru" ||
          method === "models.uninstall_ocr" ||
          method === "models.uninstall_vlm_intern" || method === "models.uninstall_vlm_minicpm") {
        // 写口：卸载先停服/丢缓存再删 engines/ 目录（老师点击＋确认发起），要写令牌＋questions:write。
        var uninstallPerms = (tab.plugin && tab.plugin.permissions) || [];
        if (uninstallPerms.indexOf("questions:write") < 0) {
          replyHost(tab, message, false, { code: "FORBIDDEN",
            message: "插件未声明 questions:write 权限，不能卸载本地引擎" });
          return true;
        }
        var uninstallPaths = { "models.uninstall_vlm": "/api/models/vlm/uninstall",
          "models.uninstall_mineru": "/api/models/mineru/uninstall",
          "models.uninstall_ocr": "/api/models/ocr/uninstall",
          "models.uninstall_vlm_intern": "/api/models/vlm_intern/uninstall",
          "models.uninstall_vlm_minicpm": "/api/models/vlm_minicpm/uninstall" };
        withWriteToken(uninstallPaths[method], { method: "POST",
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