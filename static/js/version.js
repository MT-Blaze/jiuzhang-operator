(function () {
  "use strict";
  function stampAll(version) {
    if (!version) return;
    var text = "v" + version;
    var nodes = document.querySelectorAll("[data-app-version]");
    for (var i = 0; i < nodes.length; i += 1) {
      if (nodes[i].textContent !== text) nodes[i].textContent = text;
    }
  }
  async function refresh() {
    try {
      var response = await fetch("/healthz", {
        cache: "no-store",
        headers: { Accept: "application/json" } });
      if (!response.ok) return;
      var data = await response.json();
      stampAll(data.version);
    } catch (error) {
    }
  }
  refresh();
  window.setInterval(refresh, 30000);
})();
