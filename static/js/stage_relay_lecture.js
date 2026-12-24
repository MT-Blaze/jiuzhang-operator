/**
 * stage_relay_lecture.js —— 讲题台持久化转发家族（org.jiuzhang.lecture）。
 *
 * 最近会话与手写批注按工作区落在 data/workspaces/<id>/lecture_sessions.toml；
 * 沙箱里的插件不碰 localStorage、不直连后端，经宿主这两个口子读写：
 * - lecture.sessions_load：只读，回 {version, active_key, sessions, annotations}；
 * - lecture.sessions_save：写走一次性写令牌，宿主代取，插件拿不到令牌；
 *   payload 序列化后上限 512 KB，超限当场拒发，不让超大载荷打到后端。
 */
(function (global) {
  "use strict";

  var SAVE_MAX_CHARS = 512 * 1024;

  function create(deps) {
    var fetchJson = deps.fetchJson;
    var withWriteToken = deps.withWriteToken;
    var textValue = deps.textValue;

    /** relay() 的「Lecture」分支族：不属本族立刻返回 false，办完返回 true。 */
    function relayLecture(ctx) {
      var method = ctx.method, payload = ctx.payload;
      var done = ctx.done, fail = ctx.fail, failWith = ctx.failWith;

      if (method.indexOf("lecture.") !== 0) return false;

      if (method === "lecture.sessions_load") {
        fetchJson("/api/lecture-sessions").then(done, fail);
        return true;
      }

      if (method === "lecture.sessions_save") {
        if (!Array.isArray(payload.sessions)) {
          failWith("BAD_REQUEST", "sessions 必须是数组");
          return true;
        }
        if (payload.annotations !== undefined && !Array.isArray(payload.annotations)) {
          failWith("BAD_REQUEST", "annotations 必须是数组");
          return true;
        }
        var body = {
          active_key: textValue(payload, "active_key", 120),
          sessions: payload.sessions,
          annotations: Array.isArray(payload.annotations) ? payload.annotations : []
        };
        var encoded = "";
        try {
          encoded = JSON.stringify(body);
        } catch (error) {
          failWith("BAD_REQUEST", "讲题记录无法序列化");
          return true;
        }
        if (encoded.length > SAVE_MAX_CHARS) {
          failWith("BAD_REQUEST", "讲题记录超过 " + Math.round(SAVE_MAX_CHARS / 1024)
            + " KB 上限，已拒绝保存");
          return true;
        }
        withWriteToken("/api/lecture-sessions", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: encoded
        }).then(done, fail);
        return true;
      }

      return false;
    }

    return { relayLecture: relayLecture };
  }

  global.JzoStageRelayLecture = { create: create };
})(window);
