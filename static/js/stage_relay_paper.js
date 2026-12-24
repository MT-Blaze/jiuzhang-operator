/**
 * stage_relay_paper.js —— 组卷排版后端转发家族（paper.*）。
 *
 * 插件后端 /api/paper-gen/* 由底座 backend runtime 挂载；沙箱插件不碰令牌、不直连：
 * - paper.config_load / config_save：工作区组卷配置与「我的模板」（paper_gen_config.toml）；
 * - paper.records_list / get / save / delete：试卷记录（paper_gen_record_<id>.toml）；
 * - paper.preview：XeLaTeX 编译成品预览（返回 preview_id + 页面尺寸，插件用 img 读页面图）；
 * - paper.export：宿主代取写令牌拉二进制并在宿主侧触发下载（插件看不到令牌与 Blob）；
 * - paper.pandoc_status：本机 pandoc 探测。
 * 另把插件的 paper.config_changed 通知在同插件两帧（画布 ↔ 辅助栏）之间经宿主广播。
 */
(function (global) {
  "use strict";

  function create(deps) {
    var broadcast = deps.broadcast;
    var bus = deps.bus;
    var fetchJson = deps.fetchJson;
    var textValue = deps.textValue;
    var withWriteToken = deps.withWriteToken;

    var RECORD_ID_RE = /^pr_[0-9a-f]{12}$/;
    var EXPORT_TARGETS = [
      "student_pdf", "explain_pdf", "inplace_pdf", "answers_pdf", "sheet_pdf",
      "pdf", "tex", "word", "word_answers", "bundle"
    ];
    var JSON_HEADERS = { "Content-Type": "application/json" };
    var writeQueue = Promise.resolve();

    function serialize(task) {
      var intake = global.JzoIntake;
      if (intake && typeof intake.serialize === "function") return intake.serialize(task);
      var next = writeQueue.then(task, task);
      writeQueue = next.then(function () {}, function () {});
      return next;
    }

    function errorFromResponse(status, text, url) {
      var message = "宿主接口失败（" + status + "）";
      var data = null;
      try { data = text ? JSON.parse(text) : null; } catch (error) { data = null; }
      if (data && data.detail) {
        if (typeof data.detail === "string") message = data.detail;
        else if (data.detail.message) message = String(data.detail.message);
      } else if (data && data.message) {
        message = String(data.message);
      } else if (text) {
        message = String(text).slice(0, 240);
      }
      var failure = new Error(message);
      failure.status = status;
      failure.url = url;
      failure.detail = data && data.detail && data.detail.diagnostic
        ? String(data.detail.diagnostic).slice(0, 4000) : "";
      failure.log = data && data.detail && data.detail.log ? String(data.detail.log) : "";
      return failure;
    }

    function rawFetchWithToken(url, options, timeoutMs) {
      return serialize(function () {
        return fetchJson("/api/settings").then(function (data) {
          var token = data && data.local_token;
          if (!token) throw new Error("拿不到本地写操作令牌");
          var settings = Object.assign({ method: "POST" }, options || {});
          settings.headers = Object.assign({}, settings.headers || {}, { "X-JZO-Token": token });
          var controller = typeof AbortController === "function" ? new AbortController() : null;
          var timer = 0;
          if (controller) {
            settings.signal = controller.signal;
            timer = global.setTimeout(function () { controller.abort(); }, timeoutMs || 300000);
          }
          return fetch(url, settings).then(function (response) {
            if (timer) global.clearTimeout(timer);
            if (!response.ok) {
              return response.text().then(function (text) {
                throw errorFromResponse(response.status, text, url);
              });
            }
            return response.blob().then(function (blob) {
              return { blob: blob, headers: response.headers, status: response.status };
            });
          }, function (error) {
            if (timer) global.clearTimeout(timer);
            if (error && error.name === "AbortError") {
              throw new Error("导出超时（" + Math.round((timeoutMs || 300000) / 1000) + " 秒）：" + url);
            }
            throw error;
          });
        });
      });
    }

    function filenameFrom(headers, fallback) {
      var raw = headers && headers.get ? headers.get("X-Export-Filename") : "";
      if (raw) {
        try { return decodeURIComponent(raw); } catch (error) { return raw; }
      }
      return fallback || "paper_export";
    }

    function decodeWarning(headers, name) {
      var raw = headers && headers.get ? headers.get(name) : "";
      if (!raw) return "";
      try { return decodeURIComponent(raw); } catch (error) { return raw; }
    }

    function saveBlob(blob, filename) {
      var doc = global.document;
      if (!doc || typeof URL === "undefined" || typeof URL.createObjectURL !== "function") {
        throw new Error("宿主当前环境不支持文件下载");
      }
      var url = URL.createObjectURL(blob);
      var anchor = doc.createElement("a");
      anchor.href = url;
      anchor.download = String(filename || "paper_export");
      anchor.style.display = "none";
      doc.body.appendChild(anchor);
      anchor.click();
      global.setTimeout(function () {
        try { URL.revokeObjectURL(url); } catch (error) { /* 已释放 */ }
        if (anchor.parentNode) anchor.parentNode.removeChild(anchor);
      }, 4000);
    }

    function relayPaper(ctx) {
      var method = ctx.method, payload = ctx.payload, message = ctx.message;
      var done = ctx.done, fail = ctx.fail, failWith = ctx.failWith;
      if (method.indexOf("paper.") !== 0) return false;

      if (method === "paper.config_load") {
        fetchJson("/api/paper-gen/config").then(done, fail);
        return true;
      }

      if (method === "paper.config_save") {
        withWriteToken("/api/paper-gen/config", {
          method: "PUT",
          headers: JSON_HEADERS,
          body: JSON.stringify(payload || {})
        }).then(done, fail);
        return true;
      }

      if (method === "paper.records_list") {
        fetchJson("/api/paper-gen/records").then(done, fail);
        return true;
      }

      if (method === "paper.records_get") {
        var getId = textValue(payload, "id", 80) || textValue(payload, "record_id", 80);
        if (!RECORD_ID_RE.test(getId)) {
          failWith("BAD_REQUEST", "试卷记录 id 不合法");
          return true;
        }
        fetchJson("/api/paper-gen/records/" + encodeURIComponent(getId)).then(done, fail);
        return true;
      }

      if (method === "paper.records_save") {
        withWriteToken("/api/paper-gen/records", {
          method: "POST",
          headers: JSON_HEADERS,
          body: JSON.stringify(payload || {}),
          timeout: 45000
        }).then(done, fail);
        return true;
      }

      if (method === "paper.records_delete") {
        var deleteId = textValue(payload, "id", 80) || textValue(payload, "record_id", 80);
        if (!RECORD_ID_RE.test(deleteId)) {
          failWith("BAD_REQUEST", "试卷记录 id 不合法");
          return true;
        }
        withWriteToken("/api/paper-gen/records/" + encodeURIComponent(deleteId), {
          method: "DELETE"
        }).then(done, fail);
        return true;
      }

      if (method === "paper.preview") {
        var previewBody = Object.assign({}, payload || {});
        if (typeof previewBody.target !== "string" || !previewBody.target) {
          previewBody.target = "student";
        }
        withWriteToken("/api/paper-gen/preview", {
          method: "POST",
          headers: JSON_HEADERS,
          body: JSON.stringify(previewBody),
          timeout: 180000
        }).then(done, function (error) {
          if (error && error.detail) error.message += "（" + error.detail + "）";
          fail(error);
        });
        return true;
      }

      if (method === "paper.export") {
        var target = textValue(payload, "target", 32);
        if (EXPORT_TARGETS.indexOf(target) < 0) {
          failWith("BAD_REQUEST", "未知导出项：" + target.slice(0, 32));
          return true;
        }
        var body = Object.assign({}, payload || {}, { target: target });
        rawFetchWithToken("/api/paper-gen/export", {
          method: "POST",
          headers: JSON_HEADERS,
          body: JSON.stringify(body)
        }, 300000).then(function (result) {
          var filename = filenameFrom(result.headers, target + ".bin");
          try {
            saveBlob(result.blob, filename);
          } catch (error) {
            fail(error);
            return;
          }
          done({
            ok: true,
            target: target,
            filename: filename,
            bytes: result.blob.size,
            notice: decodeWarning(result.headers, "X-Export-Warning"),
            warnings: decodeWarning(result.headers, "X-Export-Warnings"),
            engine: decodeWarning(result.headers, "X-Export-Engine")
          });
        }, fail);
        return true;
      }

      if (method === "paper.pandoc_status") {
        fetchJson("/api/paper-gen/pandoc/status").then(done, fail);
        return true;
      }

      return false;
    }

    // 画布与右栏辅助面板是两张 iframe：同一插件的参数/模板变更经宿主总线互投。
    if (bus && typeof bus.on === "function" && typeof broadcast === "function") {
      bus.on("paper.config_changed", function (event) {
        var payload = (event && event.payload) || {};
        broadcast("paper.config_changed", payload.raw || payload);
      });
    }

    return { relayPaper: relayPaper };
  }

  global.JzoStageRelayPaper = { create: create };
})(window);
