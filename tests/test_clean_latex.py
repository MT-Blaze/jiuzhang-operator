"""脏 LaTeX 清洗端点与宿主通道契约：军令 #21 任务四。

钉三件事：
1. ``/api/agent/clean_latex`` 是确定性规则：同一段输入永远得到同一段输出，不碰模型；
2. 宿主 ``text.clean_latex`` 通道不截断长文本（半截文本回填比失败更糟），
   也不是 AI 专属方法——录题插件不需要声明 ai:invoke 就能用；
3. 录题端不许再抄一份清洗规则：2026-12-04 用户拍板把辅助栏【清洗当前题 LaTeX】
   按钮连同「AI 帮改」面板整块下架（``dist/ui_ai.js`` 物理删除），清洗只剩
   ``text.clean_latex`` 这一条命令通道（整批由 ``core_commands.js`` 发起）；
   两条对照通道（``editor.clean_review`` / ``editor.clean_review_state``）仍归查重三栏用，
   必须在宿主两张白名单与 ``core_bus`` 里同时活着——清单写了、通道没建等于没声明。

运行：``.venv/Scripts/python.exe -m unittest tests.test_clean_latex``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import asyncio
import unittest
from pathlib import Path

from pydantic import ValidationError

from app.api.agents import CleanLatexRequest, agent_clean_latex
from app.core.content.dollar_number import unwrap_bare_number_dollars
from app.core.content.question_parser import clean_dirty_latex
from app.core.plugins import registry as plugins
from app.core.plugins.contract import manifests
from tests.core_sources import plugin_bundle, stage_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
STAGE_JS = stage_source()
EDITOR_DIR = PLUGIN_SOURCE_DIR / "org.jiuzhang.editor"
EDITOR_JS = plugin_bundle("org.jiuzhang.editor")
EDITOR_HTML = (EDITOR_DIR / "dist" / "index.html").read_text(encoding="utf-8")


class CleanLatexRouteTest(unittest.TestCase):
    def test_01_returns_cleaned_text_and_rules(self) -> None:
        result = asyncio.run(agent_clean_latex(CleanLatexRequest(
            text=r"求 \(x\)，并化简 \[y=\dfrac{1}{2}\]，填 \fillin", task_id="t1"
        )))
        self.assertEqual(result["type"], "complete")
        self.assertEqual(result["task_id"], "t1")
        self.assertFalse(result["mock"])
        self.assertEqual(result["data"]["text"], r"求 $x$，并化简 $$y=\dfrac{1}{2}$$，填 \fillin")
        self.assertTrue(result["data"]["changed"])
        self.assertIn("delimiters", result["data"]["rules"])
        self.assertEqual(result["data"]["warnings"], [])

    def test_02_choices_come_back_as_structured_options(self) -> None:
        result = asyncio.run(agent_clean_latex(CleanLatexRequest(
            text="选一个\n\\begin{choices}\n\\item $(1)$\n\\item 2\n\\end{choices}"
        )))
        self.assertEqual(result["data"]["text"], "选一个")
        self.assertEqual(
            result["data"]["options"],
            [{"key": "A", "content": "$(1)$"}, {"key": "B", "content": "2"}],
        )

    def test_03_is_deterministic_and_does_not_touch_models(self) -> None:
        body = CleanLatexRequest(text=r"\textbf{甲} \(x\)")
        first = asyncio.run(agent_clean_latex(body))["data"]
        second = asyncio.run(agent_clean_latex(body))["data"]
        self.assertEqual(first, second)
        self.assertEqual(first["text"], "**甲** $x$")

    def test_04_rejects_absurdly_long_text(self) -> None:
        with self.assertRaises(ValidationError):
            CleanLatexRequest(text="x" * 20001)


class CleanLatexRelayContractTest(unittest.TestCase):
    def test_01_relay_method_is_open_to_all_plugins(self) -> None:
        self.assertIn('"text.clean_latex"', STAGE_JS, "宿主未开放 text.clean_latex")
        allowed = STAGE_JS.split("var RELAY_METHODS = [", 1)[1].split("];", 1)[0]
        self.assertIn('"text.clean_latex"', allowed, "必须进方法白名单")
        ai_only = STAGE_JS.split("var AI_ONLY_METHODS = [", 1)[1].split("];", 1)[0]
        self.assertNotIn("text.clean_latex", ai_only, "规则清洗不是 AI 专属能力")

    def test_02_relay_posts_to_the_endpoint_and_rejects_oversize(self) -> None:
        block = STAGE_JS.split('if (method === "text.clean_latex") {', 1)[1].split("\n    }", 1)[0]
        self.assertIn('fetchJson("/api/agent/clean_latex"', block)
        self.assertIn("CLEAN_TEXT_MAX", block)
        self.assertIn("文本过长", block)
        self.assertNotIn("dirtyText.slice", block, "超长必须拒，绝不能截断后回填")
        self.assertIn("typeof data.text !== \"string\"", block)


class EditorAiCleanerTest(unittest.TestCase):
    """军令 #23 阶段 3 + #31 · 4.3 的收尾：辅助栏【清洗当前题 LaTeX】按钮已整块下架。

    2026-12-04 用户拍板把「AI 帮改」面板整块下架（dist/ui_ai.js 物理删除），
    单题清洗按钮、预览/采用替换那一套随之退场。保下来的只有一条路：清洗永远走
    宿主 text.clean_latex 命令通道，插件侧一份规则都不留。本用例钉「按钮不存在」
    与「通道还在、且只此一条」两件事。
    """

    GONE_IDS = ("epAiClean", "epCleanBox", "epCleanSummary", "epCleanApplyStem",
                "epCleanDropStem", "epCleanApplySolution", "epCleanDropSolution",
                "epAiPreview", "epAiApply", "epAiDiscard")

    def test_01_clean_button_and_preview_markup_are_gone(self) -> None:
        panel_html = EDITOR_HTML.split('id="epRoot"', 1)[1]
        self.assertNotIn('id="epAiClean"', panel_html, "清洗按钮已随 AI 帮改下架")
        for node_id in self.GONE_IDS:
            self.assertNotIn('id="%s"' % node_id, EDITOR_HTML, f"{node_id} 随 AI 帮改下架")
        for label in ("清洗当前题 LaTeX", "采用替换"):
            self.assertNotIn(label, EDITOR_HTML, f"文案 {label} 不许回来")

    def test_02_cleaning_only_goes_through_the_host_command_channel(self) -> None:
        """插件侧不再有 cleanViaHost：清洗只发 hostCall("text.clean_latex")。"""
        for gone in ("function cleanViaHost(", "function onCleanApply(",
                     "function onCleanDrop(", "function publishClean("):
            self.assertNotIn(gone, EDITOR_JS, f"{gone} 随按钮一起删除")
        block = STAGE_JS.split('if (method === "text.clean_latex") {', 1)[1].split("\n    }", 1)[0]
        self.assertIn('fetchJson("/api/agent/clean_latex"', block,
                      "清洗的唯一实现仍是底座那条确定性规则端点")
        self.assertIn("CLEAN_TEXT_MAX", block)
        self.assertIn("typeof data.text !== \"string\"", block)
        commands = (PLUGIN_SOURCE_DIR / "org.jiuzhang.editor" / "dist" / "core_commands.js").read_text(
            encoding="utf-8")
        self.assertIn('hostCall("text.clean_latex", { text: text, mode: "exam_source" })', commands,
                      "整批清洗也走同一条宿主通道，插件侧不抄规则")

    def test_03_plugin_side_keeps_no_local_clean_rules(self) -> None:
        self.assertNotIn("/api/agent/clean_latex", EDITOR_JS, "插件不许直连清洗端点")
        self.assertNotIn("fetch(", EDITOR_JS)
        self.assertNotIn("clean_dirty", EDITOR_JS, "本地清洗规则表已收归底座 latex_style_dict")

    def test_04_rewrite_entry_is_gone_with_its_module(self) -> None:
        self.assertNotIn('src="ui_ai.js"', EDITOR_HTML)
        self.assertFalse((PLUGIN_SOURCE_DIR / "org.jiuzhang.editor" / "dist" / "ui_ai.js").exists(),
                         "ui_ai.js 已物理删除，改写入口不许回来")
        self.assertNotIn("agent.refine", EDITOR_JS, "插件不再发起改写请求")
        self.assertNotIn("采用并回填画布", EDITOR_HTML)

    def test_05_host_grants_both_clean_review_channels(self) -> None:
        """清单声明了就得真通：Python 白名单与 core_bus 发布白名单都要认这两条。

        按钮退了，通道没退：查重三栏的正文对照仍走 editor.clean_review /
        editor.clean_review_state（ui_dup.js 发布、core_protocol.js 接收）。
        2026-11-02 实跑抓到的漏：插件清单与 dist 代码都写好了 editor.clean_review，
        但 ``app/core/plugins/registry.py`` 的两张白名单没加——``_normalize_bus`` 会静默丢弃，
        「清单写着、通道不存在」正是 bus_parity 判据要拦的那类暗通道。
        """
        core_bus = (ROOT / "static" / "js" / "core_bus.js").read_text(encoding="utf-8")
        manifest = manifests.load_manifest(EDITOR_DIR)
        declared = manifest["bus"]["subscribe"]
        for topic in ("editor.clean_review", "editor.clean_review_state"):
            self.assertIn(topic, declared, "清单没声明订阅，宿主不会投递")
            self.assertIn(topic, plugins._BUS_SUBSCRIBE, "Python 侧入站白名单缺这条")
            self.assertIn(topic, plugins._BUS_PUBLISH, "Python 侧出站白名单缺这条")
            self.assertIn('"%s"' % topic, core_bus, "core_bus 发布白名单缺这条")
        info = plugins._normalize_bus({"subscribe": declared, "publish": ["region.dock"]})
        self.assertEqual(sorted(info["subscribe"]), sorted(declared), "有订阅被静默丢弃")
        self.assertLessEqual(len(declared), plugins._BUS_MAX_TOPICS,
                             "订阅数顶到上限会被截断，上限该跟着真需求一起抬")



class DollarNumberCleanerTest(unittest.TestCase):
    """第 57 条落清洗器（#CLEAN-DOLLAR-NUMBER-01）：``$`` 只圈数学表达式，不圈数字本身。"""

    def test_01_four_pinned_examples(self) -> None:
        self.assertEqual(clean_dirty_latex("已知有 $3$ 个")["text"], "已知有 3 个")
        self.assertEqual(clean_dirty_latex("$3$")["text"], "3")
        self.assertEqual(clean_dirty_latex("当 $n=3$ 时")["text"], "当 $n=3$ 时")
        self.assertEqual(clean_dirty_latex("$x=3.5$")["text"], "$x=3.5$")
        self.assertEqual(clean_dirty_latex("3 cm")["text"], "3 cm")

    def test_02_rule_is_recorded_only_when_unwrapped(self) -> None:
        self.assertIn("dollar_number", clean_dirty_latex("已知有 $3$ 个")["rules"])
        self.assertNotIn("dollar_number", clean_dirty_latex("$x=3$")["rules"])

    def test_03_counter_examples_keep_their_dollars(self) -> None:
        for source in (r"$2x$", r"$a_1$", r"$\frac{1}{2}$", r"$1.5\times10^3$",
                       "$$3$$", r"\$3\$", "$3"):
            self.assertEqual(unwrap_bare_number_dollars(source), (source, 0))
        self.assertEqual(clean_dirty_latex("$$3$$")["text"], "$$3$$")
        self.assertEqual(clean_dirty_latex(r"\$3\$")["text"], r"\$3\$")
        self.assertEqual(clean_dirty_latex("$3")["text"], "$3")
        self.assertEqual(clean_dirty_latex(r"$3\text{ cm}$")["text"], r"$3\text{ cm}$")

    def test_04_percent_sign_and_degree_forms(self) -> None:
        self.assertEqual(clean_dirty_latex(r"$50\%$")["text"], r"50\%")
        self.assertEqual(unwrap_bare_number_dollars("$50%$"), ("50%", 1))
        self.assertEqual(unwrap_bare_number_dollars("$+3$"), ("+3", 1))
        self.assertEqual(unwrap_bare_number_dollars("$\u22125$"), ("\u22125", 1))
        self.assertEqual(unwrap_bare_number_dollars("$30\u00b0$"), ("30\u00b0", 1))

    def test_05_unwrapping_is_idempotent(self) -> None:
        once = clean_dirty_latex("已知有 $3$ 个，答 $x=3$")["text"]
        self.assertEqual(clean_dirty_latex(once)["text"], once)

    def test_06_range_left_number_keeps_dollars(self) -> None:
        """范围左端紧邻「至/到」时保留公式，孤立裸数字仍拆回正文。"""
        for source in ("$3$ 至 $5\\,\\mathrm{cm}$", "$3$至$5\\,\\mathrm{cm}$",
                       "$3$\u3000到 $5\\,\\mathrm{cm}$"):
            with self.subTest(source=source):
                self.assertEqual(unwrap_bare_number_dollars(source), (source, 0))
        self.assertEqual(unwrap_bare_number_dollars("$3$，$5\\,\\mathrm{cm}$"),
                         ("3，$5\\,\\mathrm{cm}$", 1))
        self.assertEqual(unwrap_bare_number_dollars("至 $3$"), ("至 3", 1))
        self.assertEqual(unwrap_bare_number_dollars("$3$"), ("3", 1))


if __name__ == "__main__":
    unittest.main()
