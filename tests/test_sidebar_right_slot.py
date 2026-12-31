"""右栏辅助面板（sidebar.right）契约：军令 #13 任务 3 + 军令 #15 任务 4。

三件事必须同时成立，右栏才算「插件化」而不是换个地方写死：
1. 清单侧：``slots`` 接受 ``sidebar.right``，未知插槽照旧拒装；
2. 宿主侧：右栏默认折叠；当前画布页签的插件自己声明 ``sidebar.right`` 时才由它入住，
   切走或关掉就收回（只收回自动拉起的那一次，老师手动开的保持原样）；
3. 数据侧：面板 iframe 与画布页签共用同一套 Host API 转发（写令牌不落插件手里）。

运行：``.venv/Scripts/python.exe -m unittest tests.test_sidebar_right_slot``
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

import copy
import re
import tempfile
import unittest
from pathlib import Path

from app.api.plugins import InstalledPlugin
from app.core import toml_io
from app.core.config import plugin_source_root
from app.core.plugins.registry import PluginRejected, validate_plugin
from tests.core_sources import stage_source, workspace_css, workspace_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "static" / "workspace.html").read_text(encoding="utf-8")
CSS = workspace_css()
STAGE_JS = stage_source()
PANEL_JS = (ROOT / "static" / "js" / "context_panel.js").read_text(encoding="utf-8")
RAIL_JS = (ROOT / "static" / "js" / "ws_rail.js").read_text(encoding="utf-8")
WORKSPACE_JS = workspace_source()
EDITOR_DIST = (plugin_source_root() or (ROOT / "plugins")) / "org.jiuzhang.editor" / "dist"
BATCHES_JS = (EDITOR_DIST / "ui_batches.js").read_text(encoding="utf-8")
PLUGIN_JS = (EDITOR_DIST / "plugin.js").read_text(encoding="utf-8")
SPEC = (ROOT / "docs" / "PLUGIN_SPEC.md").read_text(encoding="utf-8")

PLUGIN_ID = "com.example.side-probe"

BASE_MANIFEST = {
    "schema_version": "1.0",
    "id": PLUGIN_ID,
    "name": "右栏契约探针",
    "version": "1.0.0",
    "api_version": "1.0",
    "kind": "renderer",
    "description": "只用于右栏插槽校验的最小插件",
    "license": "AGPL-3.0-only",
    "entry": {"frontend": "dist/index.html"},
    "slots": ["sidebar.right"],
    "capabilities": ["question.render"],
    "permissions": ["questions:read"],
}


def build_plugin_dir(root: Path, manifest: dict) -> Path:
    plugin_dir = root / manifest["id"]
    (plugin_dir / "dist").mkdir(parents=True, exist_ok=True)
    (plugin_dir / "LICENSE").write_text("AGPL-3.0-only (fixture)", encoding="utf-8")
    (plugin_dir / "dist" / "index.html").write_text("<!doctype html><title>p</title>", encoding="utf-8")
    toml_io.write(plugin_dir / "plugin.toml", manifest)
    return plugin_dir


class ManifestSlotTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def validate(self, **overrides) -> dict:
        manifest = copy.deepcopy(BASE_MANIFEST)
        manifest.update(overrides)
        return validate_plugin(build_plugin_dir(self.root, manifest), manifest)

    def test_01_sidebar_right_is_accepted(self) -> None:
        info = self.validate()
        self.assertEqual(info["slots"], ["sidebar.right"])

    def test_02_sidebar_right_needs_no_stage_declaration(self) -> None:
        info = self.validate()
        self.assertIsNone(info["stage"], "右栏面板不该被逼着认领中央舞台")

    def test_03_combined_with_stage_slot_is_allowed(self) -> None:
        info = self.validate(slots=["sidebar.right", "stage.center"])
        self.assertEqual(info["stage"]["mode"], "embed")

    def test_04_typo_slot_is_still_rejected(self) -> None:
        with self.assertRaises(PluginRejected) as caught:
            self.validate(slots=["sidebar.left"])
        self.assertIn("slots", str(caught.exception))

    def test_05_api_model_exposes_slots(self) -> None:
        self.assertIn("slots", InstalledPlugin.model_fields)


class HostSlotTest(unittest.TestCase):
    def test_01_right_sidebar_has_a_dedicated_slot(self) -> None:
        self.assertIn('id="wsContextSlot"', HTML)
        self.assertIn('id="wsContextSlotBody"', HTML)
        self.assertIn('id="wsContextSlotTitle"', HTML)

    def test_02_right_sidebar_starts_collapsed_and_host_copilot_is_gone(self) -> None:
        """2026-11-05：右栏默认折叠，没有插件占用时它就是空的。

        底座自带的 AI 副驾（wsCopilot）必须一起删掉——右栏再留一份宿主私有对话，
        等于给 AI 开一条不经 Host API 的后门。
        """
        self.assertIn("setCtx(false);", RAIL_JS, "右栏启动必须默认收起")
        self.assertNotIn('id="wsCopilot"', HTML, "宿主私有副驾已随对话一起插件化")
        self.assertIn('id="wsContextSlotBadge"', HTML, "主权归属要在标题上看得见")

    def test_03_panel_script_is_loaded_after_stage(self) -> None:
        stage_at = HTML.index("/static/js/stage.js")
        panel_at = HTML.index("/static/js/context_panel.js")
        workspace_at = HTML.index("/static/js/workspace.js")
        self.assertLess(stage_at, panel_at, "面板要复用 stage 的 Host API 转发，必须先于它加载")
        self.assertLess(panel_at, workspace_at, "workspace 刷新清单时要叫得动 JzoContextPanel")

    def test_04_plugin_list_refresh_reruns_the_slot(self) -> None:
        # 主权交替后 sync 多带一个「当前画布页签」参数，插槽才知道该归谁
        self.assertIn("JzoContextPanel.sync(wsState.installedPlugins, wsState.activeCanvasPluginId)",
                      WORKSPACE_JS)
        self.assertIn("stage.tab.activated", WORKSPACE_JS, "页签换主人必须驱动右栏对账")
        self.assertIn("stage.tab.closed", WORKSPACE_JS, "关掉页签后主权要重新对账")

    def test_05_panel_frame_is_sandboxed(self) -> None:
        sandbox = re.search(r'var SANDBOX = "([^"]+)"', PANEL_JS).group(1)
        self.assertEqual(sandbox, "allow-scripts allow-modals")
        self.assertIn('frame.setAttribute("sandbox", SANDBOX)', PANEL_JS)
        self.assertNotIn("allow-same-origin", sandbox, "插件面板不得同时开 allow-same-origin")

    def test_06_panel_activates_on_the_right_slot(self) -> None:
        self.assertIn('var SLOT = "sidebar.right"', PANEL_JS)
        self.assertIn('handle.request("plugin.activate", { slot: SLOT })', PANEL_JS)

    def test_07_panel_falls_back_when_activation_fails(self) -> None:
        self.assertIn("showFallback()", PANEL_JS)
        self.assertIn("context.panel.error", PANEL_JS)
        self.assertRegex(PANEL_JS, r"unmount\(\);\s*\n\s*showFallback\(\);")

    def test_08_only_one_panel_at_a_time(self) -> None:
        self.assertIn("return usable(plugin) ? plugin : null", PANEL_JS)
        self.assertIn("enabled !== false", PANEL_JS, "停用的插件不许继续占右栏")
        # 换主人前先 unmount：插槽里同一时刻只能有一个 iframe
        self.assertRegex(PANEL_JS, r"unmount\(\);\s*\n\s*if \(!window\.JzoStage")

    def test_09_stage_forwards_host_api_for_panels(self) -> None:
        self.assertIn("function attachPanel(frame, plugin)", STAGE_JS)
        self.assertIn("attachPanel: attachPanel", STAGE_JS)
        self.assertIn("panels[p].frame.contentWindow === event.source", STAGE_JS)
        self.assertIn("panels.push(handle)", STAGE_JS)

    def test_10_panel_css_lets_the_slot_scroll(self) -> None:
        """插槽面板吃掉右栏全部剩余高度，滚的是面板内部（2026-10-31 整改）。

        旧版写死 height: 52vh + min-height: 300px，插件面板永远悬在半空、
        底下留一大块空白；现在改成 flex: 1 1 auto + min-height: 0 + overflow: hidden，
        高度整块让给插件。
        """
        self.assertIn(".ws-context-slot-body", CSS)
        body = re.search(r"\.ws-context-slot-body\s*\{([^}]*)\}", CSS).group(1)
        self.assertIn("flex: 1 1 auto", body, "插槽面板不吃满右栏，底下会留半截空白")
        self.assertIn("min-height: 0", body, "不许再拿最小高度把面板撑在视口比例上")
        self.assertIn("overflow: hidden", body, "外框不滚，滚的是插件自己的面板")
        self.assertNotIn("height: 52vh", CSS, "面板不许再写死视口高度")
        self.assertRegex(CSS, r"\.ws-context-frame\s*\{[^}]*height:\s*100%")

    def test_11_spec_documents_the_slot(self) -> None:
        self.assertIn("`sidebar.right`", SPEC)
        self.assertIn("### 2.9 右栏辅助面板", SPEC)
        self.assertIn("`region.right`", SPEC)

    def test_12_sovereignty_follows_only_the_active_canvas_tab(self) -> None:
        """接管者只认「当前画布页签」那一个插件，不是所有声明了槽的插件。"""
        self.assertIn("function claimant(plugins, activePluginId)", PANEL_JS)
        self.assertIn("if (!activePluginId) return null;", PANEL_JS)

    def test_13_no_resident_without_a_claiming_tab(self) -> None:
        """没有页签插件声明 sidebar.right 时，插槽空着、右栏收起；绝不自动弹开。"""
        self.assertNotIn("ASSISTANT_PLUGIN_ID", PANEL_JS)
        self.assertNotIn("assistant.chat", PANEL_JS)
        self.assertIn("function autoOpenCtx()", RAIL_JS)
        self.assertIn("function collapseCtxIfAuto()", RAIL_JS)
        self.assertIn("ctxTouched && !ctxUserWantsOpen", RAIL_JS,
                      "老师手动折叠过就绝不再自动弹开")

    def test_14_no_claimant_gives_a_readable_note_not_a_blank(self) -> None:
        self.assertIn('className = "ws-context-slot-note"', PANEL_JS)
        self.assertIn("当前页签没有右栏面板", PANEL_JS)
        self.assertIn("slotEl.hidden = false", PANEL_JS)
        self.assertNotIn("copilotEl", PANEL_JS, "兜底不许再回到宿主私有副驾那条捷径")


class CtxPreferencePersistenceTest(unittest.TestCase):
    """右栏手动偏好落 localStorage：F5 后照原样；自动开合不许写。"""

    @staticmethod
    def _body(name: str) -> str:
        match = re.search(r"function %s\([^)]*\) \{(.*?)\n  \}" % name, RAIL_JS, re.S)
        assert match, "ws_rail.js 里找不到 %s" % name
        return match.group(1)

    def test_01_storage_key_and_read_write_helpers_exist(self) -> None:
        self.assertIn('var CTX_WANT_KEY = "jzo.ws.ctx.want";', RAIL_JS)
        read_body = self._body("readCtxWant")
        write_body = self._body("writeCtxWant")
        self.assertIn("window.localStorage.getItem(CTX_WANT_KEY)", read_body)
        self.assertIn("window.localStorage.setItem(CTX_WANT_KEY", write_body)
        for body in (read_body, write_body):
            self.assertIn("try {", body)
            self.assertIn("catch (e)", body, "localStorage 不可用必须静默退回，不许抛错")

    def test_02_init_reads_preference_into_memory_flags(self) -> None:
        self.assertIn("var savedCtxWant = readCtxWant();", RAIL_JS)
        self.assertIn('ctxUserWantsOpen = savedCtxWant === "1";', RAIL_JS)
        self.assertIn("ctxTouched = true;", RAIL_JS)

    def test_03_only_manual_toggle_writes_preference(self) -> None:
        self.assertIn("writeCtxWant(open);", self._body("manualCtx"))
        self.assertNotIn("writeCtxWant", self._body("autoOpenCtx"),
                         "插件自动拉起不许改老师的偏好")
        self.assertNotIn("writeCtxWant", self._body("collapseCtxIfAuto"),
                         "住户搬走自动收回不许改老师的偏好")
        self.assertNotIn("localStorage", self._body("autoOpenCtx"))
        self.assertNotIn("localStorage", self._body("collapseCtxIfAuto"))


class CtxReviewAutoExpandTest(unittest.TestCase):
    """进入审核台（list → review）时自动展开收起的辅助栏，但不改手动偏好。"""

    @staticmethod
    def _rail_body(name: str) -> str:
        match = re.search(r"function %s\([^)]*\) \{(.*?)\n  \}" % name, RAIL_JS, re.S)
        assert match, "ws_rail.js 里找不到 %s" % name
        return match.group(1)

    def test_01_reveal_method_expands_once_without_touching_preference(self) -> None:
        self.assertIn("function revealCtxForReview()", RAIL_JS)
        self.assertIn("revealCtxForReview: revealCtxForReview", RAIL_JS)
        body = self._rail_body("revealCtxForReview")
        self.assertIn("ctxOpen()", body, "已展开就不重复动它")
        self.assertIn("mqMobile.matches", body, "窄屏抽屉口径不强行弹开")
        self.assertIn("setCtx(true)", body)
        self.assertNotIn("ctxTouched", body, "进入审核的一次性展开不受手动偏好拦截")
        self.assertNotIn("writeCtxWant", body, "一次性展开不写老师的手动偏好")
        self.assertNotIn("localStorage", body)

    def test_02_workspace_listens_stage_selection_for_entering_review(self) -> None:
        self.assertIn('JzoBus.on("stage.selection"', WORKSPACE_JS)
        self.assertIn('raw.mode', WORKSPACE_JS, "模式从插件选区载荷 raw.mode 取")
        self.assertIn('selectionMode = "review"', WORKSPACE_JS)
        self.assertIn("selectionMode !== \"review\"", WORKSPACE_JS,
                      "只在非 review → review 的那一次触发，题间切换不反复弹开")
        self.assertIn("revealCtxForReview", WORKSPACE_JS)
        self.assertIn("activeCanvasPluginId", WORKSPACE_JS)
        # 无住户的右栏仍不自动弹开。
        start = WORKSPACE_JS.index('JzoBus.on("stage.selection"')
        block = WORKSPACE_JS[start:WORKSPACE_JS.index('JzoBus.on("stage.tab.activated"', start)]
        self.assertIn("JzoContextPanel.activeId()", block)

    def test_03_editor_publishes_selection_mode_to_host(self) -> None:
        selection_js = (EDITOR_DIST / "core_selection.js").read_text(encoding="utf-8")
        self.assertIn('if (state.mode === "list") return listPayload();', selection_js)
        self.assertIn('mode: "list"', selection_js)
        self.assertIn("mode: state.mode", selection_js)
        self.assertRegex(BATCHES_JS, r'setMode\("review"\);\s*publishView\("review"\);')
        self.assertIn("publishSelection();", BATCHES_JS,
                      "切进审核后会把带 mode=review 的选区发给宿主")


class OpenBatchResumeTest(unittest.TestCase):
    """F5 后重开未完成批次要恢复观看；已完成/无路由不添定时器。"""

    @staticmethod
    def _open_body() -> str:
        start = BATCHES_JS.index("function openBatch(batchId)")
        end = BATCHES_JS.index("function backToList", start)
        return BATCHES_JS[start:end]

    def test_01_unfinished_route_resumes_watch(self) -> None:
        body = self._open_body()
        self.assertIn("state.route.done === false", body)
        self.assertIn('typeof deps.watchRoute === "function"', body)
        self.assertIn("deps.watchRoute([id]);", body)

    def test_02_lazy_dependency_avoids_initialization_order_trap(self) -> None:
        self.assertIn(
            "watchRoute: function () { return uiIntake.watchRoute.apply(uiIntake, arguments); },",
            PLUGIN_JS,
            "组合根执行时 uiIntake 还没建，必须懒取")


if __name__ == "__main__":
    unittest.main()
