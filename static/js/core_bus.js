(function (global) {
  "use strict";
  var PUBLISH_ALLOW = [
    "region.dock", "region.left", "region.right", "stage.selection",
    "system.open_editor", "system.return_from_editor", "system.editor_close",
    "editor.collect_files",
    "editor.canvas_state",
    "editor.dup_review",
    "editor.clean_review",
    "editor.clean_review_state",
    "editor.pool_review",
    "editor.batch_review",
    "editor.dup_compare",
    "editor.settings",
    "paper.config_changed"
  ];
  function create(ctx) {
    var bus = ctx && ctx.bus;
    function emit(topic, payload) {
      if (bus && typeof bus.emit === "function") bus.emit(topic, payload, { source: "stage" });
    }
    function dock(text, topic, level) {
      var payload = { text: text, topic: topic || "" };
      if (level) payload.level = level;
      emit("region.dock", payload);
    }
    function denies(topic) {
      return PUBLISH_ALLOW.indexOf(topic) < 0;
    }
    return { allow: PUBLISH_ALLOW, emit: emit, dock: dock, denies: denies };
  }
  global.JzoCoreBus = { PUBLISH_ALLOW: PUBLISH_ALLOW, create: create };
})(window);
