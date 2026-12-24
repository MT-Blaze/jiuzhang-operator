# -*- coding: utf-8 -*-
"""终极军令 任务一/任务三的前端契约：配置中心、单题/批量识别与人机共驾的边界。

这批判据钉四件事：
1. 入口与弹窗住在对的那一帧：双栏配置窗必须回画布（辅助栏只有 300px 宽），
   【API 配置】入口住批次列表头，辅助栏头部不再留任何配置入口（纸面预览已整块移除）；
   批量解析入口仍在辅助栏（【批量 AI 识别全卷】已随职责重复撤除，识别功能本身保留）；
2. Key 只进不出：回读一律 api_key_masked，插件不碰 localStorage、不直连 fetch；
3. 方案 A：AI 只回结构化正文 + 底座套好的源码，插件整题换 source，不自己拼环境；
4. 覆盖机制：有人工修改先问，批量识别经既有 editor.batch_review 主题发令，
   失败只亮红点 + 报错诊断，绝不弹窗打断。

2026-12-04 用户拍板把辅助栏「AI 帮改」面板整块下架。注意两处命名别混：
改写面板住 dist/ui_ai.js（已物理删除）；本文件钉的 dist/ui_ai_copilot.js
是 API 配置中心 + 单题【AI识题】【AI解析】的另一条功能线，必须保留。

运行：``.venv/Scripts/python.exe -m unittest tests.test_ai_copilot_contract``
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from app.core.plugins.contract import manifests
from tests.core_sources import plugin_bundle, stage_source

ROOT = Path(__file__).resolve().parents[1]
from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_DIR = PLUGIN_SOURCE_DIR / "org.jiuzhang.editor"
HTML = (PLUGIN_DIR / "dist" / "index.html").read_text(encoding="utf-8")
JS = plugin_bundle("org.jiuzhang.editor")
CSS = plugin_bundle("org.jiuzhang.editor", "link")
STAGE_JS = stage_source()


def canvas_only(html: str) -> str:
    return html[html.index('id="edRoot"'):html.index('id="epRoot"')]


def panel_only(html: str) -> str:
    start = html.index('id="epRoot"')
    return html[start:html.index("<script", start)]


def manifest() -> dict:
    return manifests.load_manifest(PLUGIN_DIR)


class HostRelayTest(unittest.TestCase):
    """六条 ai.* 方法必须在白名单里，且写操作全由宿主代持令牌。"""

    METHODS = (
        "ai.center", "ai.account_save", "ai.account_delete",
        "ai.assign", "ai.models", "ai.recognize",
    )

    def test_01_every_method_is_whitelisted(self) -> None:
        block = re.search(r"var RELAY_METHODS = \[(.*?)\];", STAGE_JS, re.S).group(1)
        listed = set(re.findall(r'"([^"]+)"', block))
        for method in self.METHODS:
            self.assertIn(method, listed, f"{method} 不在宿主白名单里，插件一调就被拒")

    def test_02_every_method_has_a_branch(self) -> None:
        for method in self.METHODS:
            self.assertIn(f'if (method === "{method}")', STAGE_JS,
                          f"{method} 没写分支，请求会掉到末尾的 UNSUPPORTED_METHOD")

    def test_03_urls_and_write_token(self) -> None:
        for url in ("/api/ai-center", "/api/ai-center/accounts",
                    "/api/ai-center/assign", "/api/ai-center/models",
                    "/api/ai-center/recognize"):
            self.assertIn(url, STAGE_JS)
        start = STAGE_JS.index('if (method === "ai.center")')
        block = STAGE_JS[start:]
        # 五个写/出网口子全走宿主代取的一次性令牌；读口子不必带。
        self.assertGreaterEqual(block.count("withWriteToken("), 5,
                                "保存账号、删除、指派、拉模型、识别都要宿主代持写令牌")

    def test_04_recognize_waits_longer_than_the_base_budget(self) -> None:
        self.assertIn("AI_RECOGNIZE_TIMEOUT_MS = 125000", STAGE_JS,
                      "视觉模型一轮可能几十秒，别按 20 秒的默认预算截断")

    def test_05_solve_does_not_require_an_image(self) -> None:
        self.assertIn('requestedTask === "solve" ? "solve"', STAGE_JS)
        self.assertIn('requestedTask === "solution_ocr" ? "solution_ocr"', STAGE_JS)
        self.assertIn('(aiTask === "ocr" || aiTask === "solution_ocr") && !images.length',
                      STAGE_JS, "ocr 与截图解析强制题图；solve 走题干，不强制题图")
        self.assertIn("task: aiTask", STAGE_JS)
        self.assertIn("AI_IMAGE_URI_MAX = 12 * 1024 * 1024", STAGE_JS,
                      "截图解析的 data URL 不能被 20000 字截断")
        self.assertIn('textValue({ v: rawImages[index] }, "v", AI_IMAGE_URI_MAX)', STAGE_JS)

    def test_06_assign_relays_reasoning_effort(self) -> None:
        start = STAGE_JS.index('if (method === "ai.assign")')
        block = STAGE_JS[start:STAGE_JS.index('if (method === "ai.models")', start)]
        self.assertIn("reasoning_effort", block)
        self.assertIn('typeof payload.reasoning_effort !== "string"', block)
        self.assertIn("reasoning_effort: assignEffort", block)


class ConfigCenterMarkupTest(unittest.TestCase):
    """双栏配置窗住画布；API 配置入口住批次列表右上角，辅助栏头部不再留配置入口。"""

    def test_01_dual_column_modal_lives_in_the_canvas(self) -> None:
        canvas = canvas_only(HTML)
        self.assertIn('id="epAiConfigModal"', canvas, "双栏窗必须住画布：辅助栏只有 300px")
        self.assertNotIn('id="epAiConfigModal"', panel_only(HTML))
        self.assertIn('class="ep-ai-cols"', canvas)
        self.assertIn('class="ep-ai-col"', canvas)
        for node_id in ("epAiPoolList", "epAiAssignList", "epAiName", "epAiBase", "epAiKey"):
            self.assertIn(f'id="{node_id}"', canvas, f"配置窗缺节点 {node_id}")

    def test_02_panel_keeps_only_the_batch_solve_entry(self) -> None:
        """2026-12-04 用户拍板：【批量 AI 识别全卷】与【批量解析】职责重复，识别那颗撤除；

        识别功能本身没删——画布上仍有识别引擎下拉与上传解析路径。
        """
        panel = panel_only(HTML)
        self.assertIn('id="epAiBatchSolve"', panel)
        self.assertIn(">批量解析<", panel)
        self.assertIn('id="epAiBatchNote"', panel, "批量解析的进度只在辅助栏这一行报")
        self.assertNotIn('id="epAiBatch"', panel)
        self.assertNotIn(">批量 AI 识别全卷</button>", panel,
                         "撤的是那颗整卷识别钮，注释里留一句来历不算违规")
        canvas = canvas_only(HTML)
        for still in ("edRecognizeEngine", "edLayoutEngine"):
            self.assertIn(f'id="{still}"', canvas, f"识别入口不许连功能一起删掉：{still}")
        self.assertNotIn('id="epAiConfig"', panel,
                         "API 配置入口已平移到批次列表右上角，辅助栏头部不再留配置入口")

    def test_02b_batch_list_has_its_own_config_entry(self) -> None:
        """入口在批次列表右上角：一进画布就能配，不必先开一道题；API 配置与模型配置相邻。"""
        canvas = canvas_only(HTML)
        head = canvas[canvas.index('class="ed-batches-head"'):canvas.index('class="ed-batches-body"')]
        self.assertIn('id="epAiConfigList"', head)
        self.assertIn('id="epModelConfigList"', head)
        self.assertIn("API 配置", head)
        self.assertLess(head.index('id="epModelConfigList"'), head.index('id="epAiConfigList"'),
                        "两个入口左右相邻并排")
        self.assertNotIn("edPaperToggle", HTML, "纸面预览已整块移除，任何一帧都不许再有开关")
        js = (PLUGIN_DIR / "dist" / "ui_ai_copilot.js").read_text(encoding="utf-8")
        self.assertIn('getElementById("epAiConfigList")', js)

    def test_03_overwrite_modal_is_in_the_canvas_and_registered(self) -> None:
        self.assertIn('id="epAiOverwriteModal"', canvas_only(HTML))
        self.assertNotIn('id="epAiOverwriteModal"', panel_only(HTML))
        modal = (PLUGIN_DIR / "dist" / "ui_modal.js").read_text(encoding="utf-8")
        for name in ("aiConfigModalEl", "aiOverwriteModalEl"):
            self.assertIn(name, modal, f"{name} 没进焦点圈/ Esc 收口名单")

    def test_04_dual_columns_are_real_grid_columns(self) -> None:
        self.assertIn(".ep-ai-cols", CSS)
        block = CSS[CSS.index(".ep-ai-cols"):]
        self.assertIn("grid-template-columns", block[:block.index("}")])
        self.assertIn("minmax(0, 1fr) minmax(0, 1.1fr)", block[:block.index("}")])

    def test_05_account_form_starts_collapsed(self) -> None:
        """新增表单默认收起：点【+ 新增接口】才铺开，存完自动清空收起。"""
        canvas = canvas_only(HTML)
        self.assertIn('id="epAiNewAccount"', canvas)
        self.assertIn('aria-controls="epAiAccountForm"', canvas)
        form = canvas[canvas.index('id="epAiAccountForm"'):]
        self.assertIn("hidden", form[:form.index(">")], "表单必须默认 hidden")
        self.assertIn(".ep-ai-form[hidden]", CSS, "display:flex 会压过 [hidden]，得显式收口")
        self.assertIn("function setAccountFormOpen(", JS)
        self.assertIn('bindSwitcher("epAiAccountForm", "epAiNewAccount"', JS)
        start = JS.index("function saveAccount(")
        block = JS[start:JS.index("function openConfig(", start)]
        self.assertIn("resetAccountForm(true)", block, "保存成功后要清空并收起表单")
        pool = CSS[CSS.index(".ep-ai-pool,"):]
        pool = pool[:pool.index("}")]
        self.assertNotIn("overflow-y", pool, "密钥池内层不再套滚动条")
        self.assertNotIn("max-height", pool)
        self.assertIn("width: min(900px, 100%)", CSS)


class MaskAndSandboxTest(unittest.TestCase):
    """Key 只进不出：回读只有掩码，插件不碰存储、不直连网络。"""

    def test_01_keys_are_never_rendered_raw(self) -> None:
        # 密钥池改成单行列表后只显示名称，连掩码都不再上屏。
        self.assertNotIn("api_key_masked", JS, "密钥池只显示名称，掩码也不上屏")
        # 老师刚敲进框里的 Key 只能随着保存请求一次性交给宿主，读回来的对象永远只有掩码。
        for line in JS.splitlines():
            if re.search(r"\.api_key(?!_masked)[\s,;)\]]", line):
                self.assertIn("payload.api_key", line, f"Key 只许上行、不许回读：{line.strip()}")
        self.assertIn('type="password"', canvas_only(HTML), "输入 Key 时也不该明文铺在屏上")

    def test_02_no_storage_or_direct_network(self) -> None:
        for token in ("localStorage", "sessionStorage", "XMLHttpRequest"):
            self.assertNotIn(token, JS, f"沙箱插件不许碰 {token}")
        self.assertNotIn("fetch(", JS, "插件只能经宿主 Host API 出网")

    def test_03_no_lookbehind_regex(self) -> None:
        self.assertIsNone(re.search(r"\(\?<[=!]", JS), "AGENTS §6：后行断言会打挂旧浏览器")

    def test_04_plugin_keeps_the_ai_grant(self) -> None:
        self.assertIn("ai:invoke", manifest()["permissions"])


class PoolRowContractTest(unittest.TestCase):
    """密钥池 = 单行列表：名称占左，三颗图标钮贴右，连通性原地走状态机。"""

    def test_01_row_hides_base_url_and_key(self) -> None:
        for legacy in ("ep-ai-acc-meta", "ep-ai-acc-key", "ep-ai-acc-head"):
            self.assertNotIn(legacy, JS, f"单行列表不该再渲染 {legacy}")

    def test_02_row_is_one_flex_line(self) -> None:
        block = CSS[CSS.index(".ep-ai-acc {"):]
        block = block[:block.index("}")]
        self.assertIn("display: flex", block)
        self.assertIn("align-items: center", block)
        self.assertNotIn("flex-direction: column", block)

    def test_03_test_icon_has_four_states(self) -> None:
        self.assertIn("function paintTestButton(", JS)
        for state in ('"idle"', '"busy"', '"ok"', '"fail"'):
            self.assertIn(state, JS[JS.index("function paintTestButton("):], f"缺状态 {state}")
        self.assertIn('"连接正常"', JS, "成功态必须带连接正常提示")
        self.assertIn('"连接失败："', JS, "失败态悬停要能看原因")
        self.assertIn(".ep-ai-test[data-state=\"busy\"]", CSS, "测试中要有旋转动画")
        self.assertIn("@keyframes ep-ai-spin", CSS)

    def test_04_saving_auto_tests_the_row(self) -> None:
        start = JS.index("function saveAccount(")
        block = JS[start:JS.index("function openConfig(", start)]
        self.assertIn("testAccount(savedId)", block, "保存后要立刻在原行验证连通性")


class SchemeATest(unittest.TestCase):
    """方案 A：底座套环境，插件只负责整题换上。"""

    def test_01_result_source_is_applied_by_block(self) -> None:
        start = JS.index("function applyResult(index, result, task)")
        block = JS[start: start + 1600]
        self.assertIn("result && result.source", block)
        self.assertIn("item.aiSource = merged;", block)
        self.assertIn("? mergeSolutionSource(item.source, incoming)", block)
        self.assertNotIn("\\begin{question}", block, "插件不许自己拼环境骨架")

    def test_02_human_edits_are_detected(self) -> None:
        start = JS.index("function hasHumanEdits(item)")
        block = JS[start: start + 400]
        self.assertIn("item.source !== item.aiSource", block)
        self.assertIn("item.dirty === true", block)

    def test_03_single_buttons_sit_at_the_source_card_tools(self) -> None:
        """三颗单题 AI 钮 2026-12-20 搬到源码卡片工具栏（与 添加配图/新增切题 同排），
        题头动作条只留 保存 / 删除；旧只读条 ui_meta_strip.js 已停用。"""
        tools = (PLUGIN_DIR / "dist" / "src_card_tools.js").read_text(encoding="utf-8")
        self.assertIn('"AI识题"', tools)
        self.assertIn('"截图解析"', tools)
        self.assertIn('"AI解析"', tools, "任务三要求识别与解析两颗单题钮")
        self.assertNotIn("✨", tools, "三颗钮不再带图标，文案精简到四字")
        self.assertIn('"ai_ocr"', tools)
        self.assertIn('"solution_ocr"', tools)
        self.assertIn('"solve"', tools)
        self.assertIn("data-mode", tools)
        self.assertIn('"添加配图"', tools)
        self.assertIn('"新增切题"', tools)
        self.assertIn("onAiIdentify", JS, "ui_columns 用 onAiIdentify 判定是否画 AI 三钮")
        table = (PLUGIN_DIR / "dist" / "ui_q_meta.js").read_text(encoding="utf-8")
        self.assertNotIn('"AI识题"', table, "题头动作条不再重复放 AI 按钮")
        self.assertNotIn("ed-q-meta-ai", table)
        self.assertIn("qMeta.render", JS, "元数据表仍是渲染入口")

    def test_04_batch_and_config_ride_the_existing_topic(self) -> None:
        protocol = (PLUGIN_DIR / "dist" / "core_protocol.js").read_text(encoding="utf-8")
        self.assertIn('reviewPayload.action === "ai_config"', protocol)
        self.assertIn('reviewPayload.action === "ai_batch"', protocol)
        self.assertIn('reviewPayload.action === "ai_batch_solve"', protocol,
                      "批量解析要有自己的发令分支")
        bus = manifest()["bus"]
        self.assertIn("editor.batch_review", bus["publish"])
        self.assertIn("editor.batch_review", bus["subscribe"])

    def test_05_the_batch_solve_button_lives_in_the_panel(self) -> None:
        """底栏整批两颗：【全部入库】与【批量解析】（原【批量解析全卷】改名）。"""
        panel = panel_only(HTML)
        self.assertNotIn('id="epAiBatch"', panel)
        self.assertIn('id="epAiBatchSolve"', panel)
        self.assertIn(">批量解析<", panel)
        self.assertNotIn("批量解析全卷", panel, "文案已精简为【批量解析】")
        self.assertIn("runBatchSolve", JS)


class SilentSaveTest(unittest.TestCase):
    """识别/解析成功后直接静默存入待审池，不让老师再点一次【存为待审】。"""

    def test_01_success_writes_pending_pool(self) -> None:
        self.assertIn("function stashQuietly(index)", JS)
        self.assertIn('hostCall("pending.save_draft"', JS)
        self.assertIn("documentFor(item, metaFor(item))", JS)

    def test_02_no_manual_step_left_in_the_success_path(self) -> None:
        start = JS.index("function runSingle(")
        block = JS[start:start + 1800]
        self.assertIn("return stashQuietly(index)", block)
        self.assertIn("已存入待审", block)

    def test_03_batch_also_stashes_each_item(self) -> None:
        start = JS.index("function startBatch(")
        block = JS[start:start + 2200]
        self.assertIn("return stashQuietly(index)", block)
        self.assertIn("批量 AI ", block, "批量完成只弹总气泡")


class ToastContractTest(unittest.TestCase):
    """右下角气泡：成功 3s、失败 8s、悬停暂停、不可点击。"""

    def test_01_durations(self) -> None:
        host = (PLUGIN_DIR / "dist" / "core_host.js").read_text(encoding="utf-8")
        self.assertIn("TOAST_OK_MS = 3000", host)
        self.assertIn("TOAST_ERROR_MS = 8000", host)
        self.assertIn('toastEl.addEventListener("mouseenter"', host)
        self.assertIn('toastEl.addEventListener("mouseleave"', host)

    def test_02_bottom_right_and_not_clickable(self) -> None:
        css = CSS
        block = css[css.index(".ed-toast {"):]
        block = block[:block.index("}")]
        self.assertIn("right: 22px", block)
        self.assertIn("bottom: 22px", block)
        self.assertNotIn("left: 50%", block)
        html = canvas_only(HTML)
        start = html.index('id="edToast"')
        tag = html[html.rindex("<", 0, start):html.index(">", start)]
        self.assertNotIn("onclick", tag)
        self.assertNotIn("<a ", tag)

    def test_03_batch_fires_exactly_one_total_toast(self) -> None:
        start = JS.index("function startBatch(")
        block = JS[start:JS.index("function runBatch(", start)]
        self.assertEqual(block.count("toast("), 1, "批量只许弹一枚总气泡")


class FailurePolicyTest(unittest.TestCase):
    """API 报错只亮红点 + 报错诊断，绝不弹窗打断。"""

    def test_01_error_marks_the_button_instead_of_dialog(self) -> None:
        self.assertIn('button.setAttribute("data-error", "true")', JS)
        self.assertIn("dockWarn(", JS)
        self.assertIn('data-error="true"]::after', CSS, "红点必须是纯样式，不靠额外浮层")

    def test_02_batch_progress_is_reported_back_to_the_panel(self) -> None:
        self.assertIn("onBatchReport", JS)
        self.assertIn('phase: "progress"', JS)
        self.assertIn('phase: "done"', JS)
        self.assertIn("payload.applied", JS)

    def test_03_route_hint_from_the_base_is_surfaced(self) -> None:
        batches = (PLUGIN_DIR / "dist" / "ui_batches.js").read_text(encoding="utf-8")
        self.assertIn("state.route = (result && result.route", batches)
        self.assertIn("解析路由：", batches, "乱码/扫描件提示要照实转达，绝不自动调 AI")


class AiAssistPanelRemovalTest(unittest.TestCase):
    """「AI 帮改」面板已整块下架；同名前缀的 copilot 配置/识题模块必须留下。"""

    GONE_IDS = ("epAiSec", "epAiFold", "epAiFoldBody", "epAiField", "epAiAsk",
                "epAiSend", "epAiClean", "epAiState", "epAiNote", "epAiPreview",
                "epAiApply", "epAiDiscard", "epCleanBox", "epCleanSummary",
                "epCleanApplyStem", "epCleanDropStem",
                "epCleanApplySolution", "epCleanDropSolution")

    def test_01_panel_markup_is_gone(self) -> None:
        panel = panel_only(HTML)
        self.assertNotIn("AI 帮改", panel)
        for node_id in self.GONE_IDS:
            self.assertNotIn(f'id="{node_id}"', panel, f"{node_id} 随 AI 帮改下架")
        for label in ("发送改写请求", "采用并回填画布", "清洗当前题 LaTeX", "未发起"):
            self.assertNotIn(label, panel, f"面板文案 {label} 不许回来")

    def test_02_the_rewrite_module_is_not_loaded_or_created(self) -> None:
        self.assertNotIn('src="ui_ai.js"', HTML, "ui_ai.js 已物理删除")
        self.assertFalse((PLUGIN_DIR / "dist" / "ui_ai.js").exists(),
                         "ui_ai.js 不许以任何形式回到盘上")
        plugin = (PLUGIN_DIR / "dist" / "plugin.js").read_text(encoding="utf-8")
        self.assertNotIn("JzoEditorAi.create", plugin, "组合根不再创建 AI 帮改模块")
        for entry in ("onAiSend", "onAiApply", "onAiDiscard", "cleanViaHost"):
            self.assertNotIn(entry, plugin, f"{entry} 是 AI 帮改入口，不许回来")

    def test_03_the_kept_copilot_line_stays(self) -> None:
        """别误删另一条 AI 功能线：API 配置中心 + 单题识题/解析 + 批量解析。"""
        self.assertIn('src="ui_ai_copilot.js"', HTML)
        self.assertIn('id="epAiConfigModal"', canvas_only(HTML))
        panel = panel_only(HTML)
        self.assertNotIn('id="epAiBatch"', panel)
        self.assertIn('id="epAiBatchSolve"', panel)
        # 2026-12-20 起 AI识题/AI解析/截图解析 三钮住进源码卡片工具栏
        # （src_card_tools.js），题头元数据表只留 保存 / 删除；这一条线本身不许消失。
        self.assertFalse((PLUGIN_DIR / "dist" / "ui_meta_strip.js").exists(),
                         "ui_meta_strip.js 已被 ui_q_meta.js 取代，不许回到盘上")
        block = (PLUGIN_DIR / "dist" / "src_card_tools.js").read_text(encoding="utf-8")
        self.assertIn('"AI识题"', block)
        self.assertIn('"AI解析"', block)


class AssignReadbackTest(unittest.TestCase):
    """保存指派只认服务端回读；回读对不上必须报错，不许拿本地变量拼成功。"""

    def _block(self) -> str:
        start = JS.index('hostCall("ai.assign", {')
        return JS[start:JS.index('}, configFailed("保存指派失败"));', start)]

    def test_01_dock_line_is_written_after_success(self) -> None:
        block = self._block()
        self.assertIn(
            'dock("指派已更新：" + label + " → " + accountName + " / " + modelName,', block)
        self.assertIn('"note", "ai.assign"', block)

    def test_02_dock_is_passed_into_the_copilot_deps(self) -> None:
        start = JS.index("var uiAiCopilot = window.JzoEditorAiCopilot.create({")
        deps = JS[start:JS.index("});", start)]
        self.assertIn("dock: dock,", deps)
        self.assertIn("dockWarn: dockWarn,", deps)

    def test_03_readback_mismatch_is_an_error_not_success(self) -> None:
        block = self._block()
        self.assertIn("result.assignments[key]", block)
        self.assertIn("backAccount !== accountId", block)
        self.assertIn("backModel !== modelName", block)
        self.assertIn('setMsg(', block)
        self.assertIn('"error"', block)
        self.assertLess(
            block.index("backAccount !== accountId"),
            block.index('setMsg("已把「"'),
            "回读校验必须排在「已指派」成功话术之前")

    def test_04_tikz_seat_is_not_offered(self) -> None:
        """死座位已下线：前端兜底任务表也不许再把 TikZ 摆出来。"""
        self.assertNotIn('{ key: "tikz"', JS)

    def test_05_reasoning_effort_control_and_readback(self) -> None:
        self.assertIn("思考档位", JS)
        self.assertIn("reasoning_options", JS)
        self.assertIn("reasoning_levels", JS)
        self.assertIn("reasoning_effort: effortValue", JS)
        self.assertIn("backEffort !== effortValue", JS)
        block = self._block()
        self.assertIn("reasoning_effort: effortValue", block)
        self.assertIn("backEffort !== effortValue", block)


if __name__ == "__main__":
    unittest.main()
