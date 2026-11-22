/**
 * 字典导航 Host API：目录与面板地址都来自插件清单贡献（contributes.dict_panels），
 * 底座只做通用导航——不认识任何分类名，也不内置任何插件 id 或页面路径。
 *
 * 开页仍只收合法分类键与表名；插件拿不到任意 URL，也碰不到字典页的 DOM。
 */
(function (global) {
  "use strict";

  function create(deps) {
    var dictView = deps.dictView;
    var canvasTab = deps.canvasTab;
    var fetchJson = deps.fetchJson;
    var replyHost = deps.replyHost;
    var textValue = deps.textValue;

    var GLOBALS_KEY = "jzo.dictConsole.globals.v1";
    var globalsMeta = null;
    var catalogCall = null;
    var catalog = [];

    /** 清单地址只认单斜杠开头的同源站内路径，挡外部域、反斜杠与控制字符。 */
    function sitePath(value) {
      if (typeof value !== "string" || value.charAt(0) !== "/") return "";
      if (value.slice(0, 2) === "//") return "";
      if (value.indexOf("\\") !== -1) return "";
      for (var i = 0; i < value.length; i += 1) {
        var code = value.charCodeAt(i);
        if (code < 32 || code === 127) return "";
      }
      try {
        var parsed = new URL(value, window.location.origin);
        if (parsed.origin !== window.location.origin) return "";
        return value;
      } catch (error) {
        return "";
      }
    }

    /** 面板三条地址全部过同源守卫；任一给了却非法就整条丢弃，不请求、不 iframe。 */
    function safePanel(panel) {
      if (!panel) return null;
      var catalogUrl = sitePath(panel.catalog_url);
      var pageUrl = sitePath(panel.page_url);
      if (!catalogUrl || !pageUrl) return null;
      var copy = {
        key: panel.key,
        title: panel.title,
        capability: panel.capability,
        catalog_url: catalogUrl,
        page_url: pageUrl
      };
      for (var i = 0; i < 2; i += 1) {
        var key = i ? "versions_url" : "globals_url";
        if (panel[key] == null) continue;
        var safe = sitePath(panel[key]);
        if (!safe) return null;
        copy[key] = safe;
      }
      return copy;
    }

    function panelOf(category) {
      return category && category.__panel ? category.__panel : null;
    }

    function firstGlobalsPanel() {
      for (var i = 0; i < catalog.length; i += 1) {
        var panel = panelOf(catalog[i]);
        if (panel && sitePath(panel.globals_url)) return panel;
      }
      return null;
    }

    function subsOf(category) {
      if (!category) return [];
      if (category.subs && category.subs.length) return category.subs;
      return (category.items || []).map(function (item) {
        return { key: item.table, label: item.name, table: item.table };
      });
    }

    function itemOf(category, table) {
      var items = (category && category.items) || [];
      for (var i = 0; i < items.length; i += 1) {
        if (items[i].table === table) return items[i];
      }
      return null;
    }

    function subOf(category, table) {
      if (!category || !table) return null;
      var subs = subsOf(category);
      var i;
      for (i = 0; i < subs.length; i += 1) {
        if (subs[i].table === table) return subs[i];
      }
      var item = itemOf(category, table);
      if (!item || !item.sub) return null;
      for (i = 0; i < subs.length; i += 1) {
        if (subs[i].key === item.sub) return subs[i];
      }
      return null;
    }

    /** 聚合插件贡献：每个分类带着自己所属面板的页面地址与可选设置通道。 */
    function loadCatalog() {
      if (catalogCall) return catalogCall;
      catalogCall = fetchJson("/api/plugins").then(function (data) {
        var panels = [];
        ((data && data.plugins) || []).forEach(function (plugin) {
          if (!plugin || plugin.enabled === false) return;
          (plugin.dict_panels || []).forEach(function (panel) {
            var safe = safePanel(panel);
            if (safe) panels.push(safe);
          });
        });
        return Promise.all(panels.map(function (panel) {
          return fetchJson(panel.catalog_url).then(function (body) {
            return ((body && body.categories) || []).map(function (category) {
              var copy = {};
              Object.keys(category).forEach(function (key) { copy[key] = category[key]; });
              copy.__panel = panel;
              return copy;
            });
          }, function () { return []; });
        }));
      }).then(function (groups) {
        var merged = [];
        groups.forEach(function (list) { merged = merged.concat(list); });
        catalog = merged;
        return catalog;
      }, function (error) {
        catalogCall = null;
        throw error;
      });
      return catalogCall;
    }

    function catalogue() {
      return catalog.map(function (category) {
        return {
          key: category.key,
          title: category.title,
          desc: category.desc,
          items: (category.items || []).map(function (item) {
            return { table: item.table, name: item.name, desc: item.desc };
          })
        };
      });
    }

    function findCategory(key) {
      for (var i = 0; i < catalog.length; i += 1) {
        if (catalog[i].key === key) return catalog[i];
      }
      return null;
    }

    function open(tab, message, payload) {
      loadCatalog().then(function () {
        var categoryKey = textValue(payload, "category", 40);
        var category = findCategory(categoryKey);
        if (!category) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "未知的字典分类" });
          return;
        }
        var table = textValue(payload, "table", 60);
        var sub = table ? subOf(category, table) : null;
        if (table && !sub) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "未知的字典表" });
          return;
        }
        if (!sub) sub = subsOf(category)[0] || null;
        if (!sub) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "该分类没有可显示的字典表" });
          return;
        }
        // 请求来自右栏辅助栏，那把句柄只有 frame 没有 panel：字典层必须铺进
        // 当前画布页签的面板，回执仍走发请求的那一帧。
        var canvas = canvasTab();
        if (!canvas || !canvas.panel) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "当前没有可承载字典表的画布页签" });
          return;
        }
        var panel = panelOf(category);
        var base = sitePath(panel && panel.page_url);
        if (!base) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "字典面板地址不是站内路径" });
          return;
        }
        var query = "?embedded=1&cat=" + encodeURIComponent(category.key)
          + "&sub=" + encodeURIComponent(sub.key || "");
        var saved = readGlobals();
        ["stage", "subject_id", "version_id"].forEach(function (key) {
          if (saved[key]) query += "&" + key + "=" + encodeURIComponent(saved[key]);
        });
        var result = dictView.toggle(canvas, {
          key: "dict:" + sub.key,
          title: sub.label,
          token: category.key + "|" + (table || sub.key),
          cat: category.key,
          sub: sub.key,
          src: base + query
        });
        replyHost(tab, message, true, {
          key: result.key, title: result.title, active: result.active,
          category: category.key, table: table
        });
      }, function (error) {
        replyHost(tab, message, false, {
          code: "HOST_" + ((error && error.status) || 0),
          message: "读取字典目录失败：" + ((error && error.message) || "未知原因"),
          retryable: true
        });
      });
    }

    // ---------- 全局设置通道（看板右栏插件不碰 localStorage，由宿主代存代取） ----------
    function emptyGlobals() {
      return { stage: "", subject_id: "", version_id: "" };
    }

    function readGlobals() {
      try {
        var saved = window.localStorage.getItem(GLOBALS_KEY);
        var parsed = saved ? JSON.parse(saved) : null;
        if (!parsed || typeof parsed !== "object") return emptyGlobals();
        return {
          stage: String(parsed.stage || ""),
          subject_id: parsed.subject_id == null ? "" : String(parsed.subject_id),
          version_id: parsed.version_id == null ? "" : String(parsed.version_id)
        };
      } catch (error) {
        return emptyGlobals();
      }
    }

    function writeGlobals(globals) {
      try {
        window.localStorage.setItem(GLOBALS_KEY, JSON.stringify(globals));
        return true;
      } catch (error) {
        return false;
      }
    }

    /** 学段 / 学科来自活跃字典面板声明的设置口；教材版本按学段与学科单独拉。 */
    function loadGlobalsMeta() {
      if (globalsMeta) return Promise.resolve(globalsMeta);
      return loadCatalog().then(function () {
        var panel = firstGlobalsPanel();
        if (!panel) throw new Error("没有声明字典全局设置的插件");
        var url = sitePath(panel.globals_url);
        if (!url) throw new Error("字典全局设置地址不是站内路径");
        return fetchJson(url);
      }).then(function (meta) {
        meta = meta || {};
        var stages = [];
        (meta.grades || []).forEach(function (grade) {
          if (grade && grade.stage && stages.indexOf(grade.stage) === -1) stages.push(grade.stage);
        });
        globalsMeta = {
          stages: stages,
          subjects: (meta.subjects || []).map(function (item) {
            return { id: item.id, name: item.name };
          })
        };
        return globalsMeta;
      });
    }

    function mapVersion(item) {
      return {
        id: item.id, name: item.name, subject_id: item.subject_id,
        stages: Array.isArray(item.stages) ? item.stages : []
      };
    }

    function loadVersionList(stage, subjectId) {
      return loadCatalog().then(function () {
        var panel = firstGlobalsPanel();
        if (!panel || !panel.versions_url) throw new Error("没有声明教材版本设置的插件");
        var base = sitePath(panel.versions_url);
        if (!base) throw new Error("教材版本地址不是站内路径");
        var query = [];
        if (stage) query.push("stage=" + encodeURIComponent(stage));
        if (subjectId) query.push("subject_id=" + encodeURIComponent(subjectId));
        var url = base;
        if (query.length) url += (base.indexOf("?") === -1 ? "?" : "&") + query.join("&");
        return fetchJson(url);
      }).then(function (body) {
        return ((body || {}).items || []).map(mapVersion);
      });
    }

    function optionsFailed(tab, message, error, prefix) {
      replyHost(tab, message, false, {
        code: "HOST_" + ((error && error.status) || 0),
        message: prefix + ((error && error.message) || "未知原因"),
        retryable: true
      });
    }

    function globalsGet(tab, message, payload) {
      var stage = textValue(payload, "stage", 20);
      var subjectId = Number(textValue(payload, "subject_id", 20)) || 0;
      Promise.all([
        loadGlobalsMeta(),
        loadVersionList(stage, subjectId)
      ]).then(function (results) {
        var meta = results[0];
        replyHost(tab, message, true, {
          current: readGlobals(),
          stages: meta.stages,
          subjects: meta.subjects,
          versions: results[1]
        });
      }, function (error) {
        optionsFailed(tab, message, error, "读取全局设置失败：");
      });
      return true;
    }

    function globalsSave(tab, message, payload) {
      var stage = textValue(payload, "stage", 20);
      var subjectText = textValue(payload, "subject_id", 20);
      var versionText = textValue(payload, "version_id", 20);
      var subjectId = Number(subjectText) || 0;
      var versionId = Number(versionText) || 0;
      Promise.all([
        loadGlobalsMeta(),
        loadVersionList(stage, subjectId)
      ]).then(function (results) {
        var meta = results[0];
        var versions = results[1];
        if (stage && meta.stages.indexOf(stage) === -1) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "未知的学段" });
          return;
        }
        var subject = meta.subjects.filter(function (item) {
          return Number(item.id) === subjectId;
        })[0];
        if (subjectId && !subject) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "未知的学科" });
          return;
        }
        // 版本清单已按学段 + 学科收口，不在清单里就是跨学段串味，直接拒绝。
        var version = versions.filter(function (item) {
          return Number(item.id) === versionId;
        })[0];
        if (versionId && !version) {
          replyHost(tab, message, false, { code: "BAD_REQUEST", message: "教材版本与当前学段 / 学科不匹配" });
          return;
        }
        var saved = {
          stage: stage,
          subject_id: subjectId ? String(subjectId) : "",
          version_id: versionId ? String(versionId) : ""
        };
        if (!writeGlobals(saved)) {
          replyHost(tab, message, false, {
            code: "STORAGE_FAILED",
            message: "本机存储不可用，全局设置未能保存"
          });
          return;
        }
        var canvas = canvasTab();
        if (canvas) dictView.applyGlobals(canvas, saved);
        replyHost(tab, message, true, { saved: true, current: saved });
      }, function (error) {
        optionsFailed(tab, message, error, "保存全局设置失败：");
      });
      return true;
    }

    /** @returns {boolean} true 表示本方法已处理并已回执。 */
    function handle(tab, message, method, payload) {
      if (method === "dict.catalog") {
        loadCatalog().then(function () {
          replyHost(tab, message, true, { categories: catalogue() });
        }, function (error) {
          replyHost(tab, message, false, {
            code: "HOST_" + ((error && error.status) || 0),
            message: "读取字典目录失败：" + ((error && error.message) || "未知原因"),
            retryable: true
          });
        });
        return true;
      }
      if (method === "dict.open") {
        open(tab, message, payload);
        return true;
      }
      if (method === "dict.globals_get") {
        return globalsGet(tab, message, payload);
      }
      if (method === "dict.globals_save") {
        return globalsSave(tab, message, payload);
      }
      return false;
    }

    return { handle: handle };
  }

  global.JzoStageDict = { create: create };
})(window);
