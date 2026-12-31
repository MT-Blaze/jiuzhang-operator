(function (global) {
  "use strict";
  var DEFAULT_TIMEOUT_MS = 20000;
  function create(options) {
    var protocol = options.protocol;
    var parentWindow = options.parentWindow || global.parent;
    var timeoutMs = options.timeoutMs || DEFAULT_TIMEOUT_MS;
    var seq = 0;
    var pending = {};
    function newRequestId() {
      seq += 1;
      return "p" + seq + "_" + Date.now().toString(36);
    }
    function post(message) {
      parentWindow.postMessage(message, "*");
    }
    function callHost(method, payload) {
      return new Promise(function (resolve, reject) {
        var requestId = newRequestId();
        pending[requestId] = { resolve: resolve, reject: reject, timer: setTimeout(function () {
          delete pending[requestId];
          reject(new Error("宿主响应超时：" + method));
        }, timeoutMs) };
        post({
          protocol: protocol, id: requestId, kind: "request",
          method: method, payload: payload || {}
        });
      });
    }
    function notifyHost(event, payload) {
      post({ protocol: protocol, kind: "notification", event: event, payload: payload || {} });
    }
    function replyTo(target, requestId, result) {
      if (!target) return;
      post({ protocol: protocol, id: requestId, kind: "response", ok: true, result: result });
    }
    function failTo(target, requestId, code, message) {
      if (!target) return;
      post({
        protocol: protocol, id: requestId, kind: "response", ok: false,
        error: { code: code, message: message, retryable: false }
      });
    }
    function attach(onInbound) {
      global.addEventListener("message", function (event) {
        var message = event.data;
        if (!message || message.protocol !== protocol) return;
        if (message.kind === "response") {
          var task = pending[message.id];
          if (!task) return;
          delete pending[message.id];
          clearTimeout(task.timer);
          if (message.ok) task.resolve(message.result);
          else task.reject(new Error((message.error && message.error.message) || "宿主调用失败"));
          return;
        }
        onInbound({
          kind: message.kind, method: message.method, event: message.event,
          payload: message.payload, source: event.source, id: message.id
        });
      });
    }
    return {
      callHost: callHost,
      notifyHost: notifyHost,
      replyTo: replyTo,
      failTo: failTo,
      attach: attach
    };
  }
  global.JzoTemplateCore = { create: create };
})(window);
