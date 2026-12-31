(function () {
  "use strict";
  var btn = document.getElementById("wsPowerBtn");
  if (!btn) return;
  var stopping = false;
  function fetchToken() {
    return fetch("/api/settings", { cache: "no-store" })
      .then(function (response) {
        if (!response.ok) {
          throw new Error("读取写令牌失败（HTTP " + response.status + "）"); }
        return response.json(); })
      .then(function (data) {
        var token = data && data.local_token ? String(data.local_token) : "";
        if (!token) {
          throw new Error("本机未生成就绪令牌：GET /api/settings 返回里没有 local_token。"); }
        return token; });
  }
  function reasonOf(response, text) {
    try {
      var data = JSON.parse(text);
      if (data && data.detail) return String(data.detail);
    } catch (error) {
    }
    return text ? String(text).slice(0, 300) : "HTTP " + response.status;
  }
  function showStopped() {
    stopping = true;
    window.JzoPowerStopped = true;
    btn.disabled = true;
    btn.removeAttribute("aria-busy");
    var overlay = document.createElement("div");
    overlay.className = "ws-power-overlay";
    overlay.setAttribute("role", "alert");
    overlay.setAttribute("aria-live", "assertive");
    var card = document.createElement("div");
    card.className = "ws-power-card";
    card.tabIndex = -1;
    var title = document.createElement("p");
    title.className = "ws-power-title";
    title.textContent = "九章算子已停止";
    var hint = document.createElement("p");
    hint.className = "ws-power-hint";
    hint.textContent = "请关闭本页，下次双击 start.bat 重新启动。";
    card.appendChild(title);
    card.appendChild(hint);
    overlay.appendChild(card);
    document.body.appendChild(overlay);
    card.focus();
  }
  function showFailure(reason) {
    stopping = false;
    btn.disabled = false;
    btn.removeAttribute("aria-busy");
    var message = "服务仍在运行。" + (reason ? "原因：" + reason : "");
    if (window.JzoDialogs && typeof window.JzoDialogs.confirm === "function") {
      window.JzoDialogs.confirm({
        title: "停止服务失败",
        message: message,
        confirmText: "重试",
        cancelText: "关闭",
        anchor: btn,
        onAccept: stopAll });
      return;
    }
    window.alert("停止服务失败，" + message);
  }
  function stopAll() {
    if (stopping) return;
    stopping = true;
    btn.disabled = true;
    btn.setAttribute("aria-busy", "true");
    fetchToken()
      .then(function (token) {
        return fetch("/api/host/shutdown", {
          method: "POST",
          headers: { "X-JZO-Token": token },
          cache: "no-store"
        }).catch(function () {
          var lost = new Error("连接已断开");
          lost.connectionLost = true;
          throw lost; }); })
      .then(function (response) {
        if (!response.ok) {
          return response.text().then(function (text) {
            throw new Error(reasonOf(response, text)); }); }
        return response.json().catch(function () { return {}; }).then(function (data) {
          if (data && data.scheduled === false) {
            throw new Error("当前环境禁用了停机（JZO_SHUTDOWN_DISABLED），服务仍在运行。"); }
          showStopped(); }); })
      .catch(function (error) {
        if (error && error.connectionLost) {
          showStopped();
          return; }
        showFailure(error && error.message ? error.message : String(error)); });
  }
  btn.addEventListener("click", function () {
    if (stopping || window.JzoPowerStopped) return;
    if (!window.JzoDialogs || typeof window.JzoDialogs.confirm !== "function") {
      window.alert("缺少确认对话框，已取消停止服务。");
      return;
    }
    window.JzoDialogs.confirm({
      title: "退出九章（停止服务）",
      message: "正在进行的切题/识别会中断，停止后需双击 start.bat 重新启动。确定现在停止全部服务吗？",
      confirmText: "停止服务",
      cancelText: "取消",
      anchor: btn,
      onAccept: stopAll
    });
  });
})();
