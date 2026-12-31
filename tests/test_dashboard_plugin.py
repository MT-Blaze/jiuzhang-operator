"""数据看板契约（题库三合一后并入 org.jiuzhang.bank-engine）：看板即引擎入口页。

钉死五件事：
1. 真实插件目录过全套 validate_plugin 契约，不被拒装；
2. 左栏第一位：stage.priority 高于所有其他官方插件；
3. 宿主接线：RELAY 白名单含两条看板通道与查重合并两条通道；
4. 原生 DOM 铁律：插件文件无 iframe、无重型框架、无远程资源、无 localStorage、
   无正则后行断言（AGENTS §6），请求 id 用官方无点号形状；
5. 看板 UI：四卡片 / 7 行 CSS Grid 热力图 / 查重合并独立入口（题库速览与最近录入已下架）。

运行：``.venv/Scripts/python.exe -m unittest tests.test_dashboard_plugin``
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core.plugins import registry as plugins_core
from app.core.plugins.contract import manifests
from tests.core_sources import stage_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_ID = "org.jiuzhang.bank-engine"
PLUGIN_DIR = PLUGIN_SOURCE_DIR / PLUGIN_ID
STAGE = stage_source()
RAIL_JS = (PLUGIN_DIR / "dist" / "rail.js").read_text(encoding="utf-8")
DEDUPE_JS = (PLUGIN_DIR / "dist" / "dedupe.js").read_text(encoding="utf-8")
PLUGIN_JS = (PLUGIN_DIR / "dist" / "plugin.js").read_text(encoding="utf-8") + RAIL_JS
PLUGIN_UI_JS = (PLUGIN_DIR / "dist" / "plugin_ui.js").read_text(encoding="utf-8")
PLUGIN_TOML = (PLUGIN_DIR / "plugin.toml").read_text(encoding="utf-8")
PLUGIN_CSS = (PLUGIN_DIR / "dist" / "plugin.css").read_text(encoding="utf-8")
PLUGIN_HTML = (PLUGIN_DIR / "dist" / "index.html").read_text(encoding="utf-8")
MANIFEST = manifests.load_manifest(PLUGIN_DIR)


class DashboardManifestTest(unittest.TestCase):
    def test_01_real_plugin_dir_passes_full_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plugins_root = Path(tmp) / "plugins"
            plugins_root.mkdir()
            shutil.copytree(PLUGIN_DIR, plugins_root / PLUGIN_ID)
            with mock.patch.dict(os.environ, {"JZO_PLUGINS_DIR": str(plugins_root)}):
                result = plugins_core.discover_plugins()
        ids = [item["id"] for item in result["plugins"]]
        rejected = [item for item in result["rejected"] if item.get("id") == PLUGIN_ID]
        self.assertIn(PLUGIN_ID, ids)
        self.assertEqual(rejected, [])

    def test_02_sidebar_first_position_by_priority(self) -> None:
        self.assertEqual(MANIFEST["stage"]["priority"], 100)
        for plugin_dir in (PLUGIN_SOURCE_DIR).iterdir():
            if plugin_dir.name == PLUGIN_ID or manifests.manifest_path(plugin_dir) is None:
                continue
            other = manifests.load_manifest(plugin_dir)
            other_priority = (other.get("stage") or {}).get("priority", 0)
            self.assertGreater(
                MANIFEST["stage"]["priority"], other_priority,
                f"{other['id']} 的 priority 不得高于看板（看板必须挂左栏第一位）",
            )

    def test_03_readonly_permissions_and_capabilities(self) -> None:
        self.assertEqual(MANIFEST["permissions"], ["questions:read", "questions:write"])
        self.assertIn("question.render", MANIFEST["capabilities"])
        self.assertIn("stage.center", MANIFEST["slots"])
        self.assertTrue((PLUGIN_DIR / "LICENSE").is_file())


class HostWiringTest(unittest.TestCase):
    def test_01_relay_whitelist_has_dashboard_channels(self) -> None:
        self.assertIn('"bank.dashboard_stats"', STAGE)
        self.assertIn('"bank.dashboard_heatmap"', STAGE)
        self.assertIn('"pending.batch_list"', STAGE)
        self.assertIn('fetchJson("/api/bank/dashboard/stats")', STAGE)
        self.assertIn('fetchJson("/api/bank/dashboard/heatmap")', STAGE)
        self.assertIn('"/api/pending/batches"', STAGE)
        self.assertIn('light=1', STAGE)

    def test_02_dedupe_entry_wired_to_host_relay(self) -> None:
        self.assertIn('"bank.dedupe_groups"', STAGE)
        self.assertIn('"bank.dedupe_merge"', STAGE)
        self.assertIn('fetchJson("/api/bank/dedupe/groups")', STAGE)
        self.assertIn('"/api/bank/dedupe/merge"', STAGE)
        self.assertIn("bank.dedupe_groups", DEDUPE_JS + PLUGIN_JS)
        self.assertIn("bank.dedupe_merge", DEDUPE_JS + PLUGIN_JS)
        self.assertIn("dedupe.js", PLUGIN_HTML)
        # 题库速览与最近录入整块下架：脚本、面板、入口都不许残留。
        self.assertNotIn("browse.js", PLUGIN_HTML)
        self.assertNotIn("system.open_editor", PLUGIN_JS)
        self.assertNotIn("system.open_editor", MANIFEST["bus"]["publish"])
        self.assertNotIn("最近录入", PLUGIN_JS + PLUGIN_CSS + PLUGIN_HTML)
        self.assertNotIn("题库速览", PLUGIN_JS + PLUGIN_CSS + PLUGIN_HTML)


class NativeDomHygieneTest(unittest.TestCase):
    def test_01_no_iframe_no_framework_no_remote_assets(self) -> None:
        for name, source in (("plugin.js", PLUGIN_JS), ("rail.js", RAIL_JS),
                             ("dedupe.js", DEDUPE_JS),
                             ("index.html", PLUGIN_HTML), ("plugin.css", PLUGIN_CSS)):
            self.assertNotIn("<iframe", source.lower(), f"{name} 不得嵌 iframe")
            self.assertNotIn("createElement(\"iframe\"", source, name)
            self.assertNotIn("http://", source, f"{name} 不得引远程资源")
            self.assertNotIn("https://", source, f"{name} 不得引远程资源")
            self.assertNotIn("cdn.", source.lower(), name)

    def test_02_no_localstorage_no_lookbehind(self) -> None:
        self.assertNotIn("localStorage", PLUGIN_JS)
        self.assertNotIn("(?<!", PLUGIN_JS)
        self.assertNotIn("(?<=", PLUGIN_JS)

    def test_03_request_id_shape_is_dot_free(self) -> None:
        # 官方形状 "p" + 序号 + "_" + 时间戳36进制；带点号的插件 id 拼 id 会被宿主拒发
        self.assertIn('"p" + seq + "_" + Date.now().toString(36)', PLUGIN_JS)

    def test_04_command_execute_branch_wired(self) -> None:
        """宿主把 command.execute 转发到看板 iframe：两条数据命令必须真有回执。"""
        self.assertIn('msg.method === "command.execute"', PLUGIN_JS)
        branch = PLUGIN_JS.split('msg.method === "command.execute"', 1)[1]
        branch = branch.split("theme.changed", 1)[0]
        for command_id in ("org.jiuzhang.action.data.bank_stats",
                           "org.jiuzhang.action.data.bank_search"):
            self.assertIn(command_id, branch)
        self.assertIn("UNSUPPORTED_COMMAND", branch)
        self.assertIn("reply(event.source, msg.id", branch)


class DashboardUiContractTest(unittest.TestCase):
    def test_01_four_stat_cards(self) -> None:
        for kind in ("total", "today", "pending", "stored"):
            self.assertIn(f'"{kind}"', PLUGIN_JS)
        self.assertIn("db-cards", PLUGIN_CSS)

    def test_02_heatmap_is_css_grid_seven_rows(self) -> None:
        self.assertIn(".db-heatmap", PLUGIN_CSS)
        self.assertIn("display: grid", PLUGIN_CSS)
        self.assertIn("grid-template-rows: repeat(7", PLUGIN_CSS)
        self.assertIn("grid-auto-flow: column", PLUGIN_CSS)
        self.assertIn("renderHeatmap", PLUGIN_JS)
        self.assertIn("bank.dashboard_heatmap", PLUGIN_JS)

    def test_03_dedupe_entry_contract(self) -> None:
        self.assertIn("查重合并", DEDUPE_JS)
        self.assertIn("db-dedupe-panel", DEDUPE_JS + PLUGIN_CSS)
        self.assertIn("db-dedupe-scan", DEDUPE_JS + PLUGIN_CSS)
        # 触控目标不小于 44px（AGENTS §6）
        self.assertIn("min-height: 44px", PLUGIN_CSS)

    def test_04_refresh_debounce_and_idempotent_notifications(self) -> None:
        self.assertIn("system.question_updated", PLUGIN_JS)
        self.assertIn("question.updated", PLUGIN_JS)
        self.assertIn("REFRESH_DEBOUNCE_MS", PLUGIN_JS)
        refresh = PLUGIN_JS[PLUGIN_JS.index("function scheduleRefresh()"):
                            PLUGIN_JS.index("var COMMAND_GRADES")]
        self.assertNotIn("uiDedupe.refresh", refresh,
                         "事件广播不得自动重扫全库查重；只在用户点【开始查重/重新查重】时扫")
        self.assertIn("loadAll(false)", refresh)

    def test_05_assets_are_cache_busted(self) -> None:
        """index.html 引用一律带 ?v=：浏览器旧缓存不得留下旧右栏。"""
        self.assertIn("./plugin.css?v=", PLUGIN_HTML)
        self.assertIn("./plugin.js?v=", PLUGIN_HTML)
        self.assertIn("./rail.js?v=", PLUGIN_HTML)
        self.assertNotIn('src="./plugin.js"', PLUGIN_HTML)
        self.assertNotIn('href="./plugin.css"', PLUGIN_HTML)

    def test_06_pending_card_reads_live_pending_pool(self) -> None:
        """待审核卡取中转站实时待审数（pending.batch_list），不再读题库旧迁移标记。"""
        self.assertIn('call("pending.batch_list", { light: true, summary: true })', PLUGIN_JS)
        self.assertIn("pending_count", PLUGIN_JS)
        self.assertIn("system.pending_updated", PLUGIN_JS)
        self.assertIn("system.pending_updated", PLUGIN_TOML)
        self.assertIn("renderStats(results[0] || {}, results[2])", PLUGIN_JS)
        self.assertIn("value: pendingCount", PLUGIN_UI_JS)
        self.assertNotIn("pending_review", PLUGIN_JS + PLUGIN_UI_JS)


class HeatmapRangeSwitchTest(unittest.TestCase):
    """热力图时间维度：近一周 / 近一月 / 近一年，默认近一周。"""

    def test_01_three_ranges_default_to_week(self) -> None:
        for label in ("近一周", "近一月", "近一年"):
            self.assertIn(label, PLUGIN_JS)
        self.assertIn('DEFAULT_HEAT_RANGE = "week"', PLUGIN_JS)
        self.assertNotIn('DEFAULT_HEAT_RANGE = "year"', PLUGIN_JS)
        self.assertIn("db-range-switch", PLUGIN_JS)
        self.assertIn("db-range-btn", PLUGIN_CSS)
        self.assertIn('aria-pressed', PLUGIN_JS)

    def test_02_each_range_has_its_own_layout(self) -> None:
        self.assertIn("appendWeekGrid", PLUGIN_JS)
        self.assertIn("appendMonthGrid", PLUGIN_JS)
        self.assertIn("appendYearGrid", PLUGIN_JS)
        self.assertIn("db-heatmap--week", PLUGIN_CSS)
        self.assertIn("db-heatmap--month", PLUGIN_CSS)
        self.assertRegex(PLUGIN_CSS, r"repeat\(7,\s*minmax\(0,\s*1fr\)\)")
        self.assertIn(".db-cell-weekday", PLUGIN_CSS)

    def test_03_switch_slices_locally_without_refetch(self) -> None:
        # 后端一次给 365 天，切档只在前端按日期切片，不再请求 bank.dashboard_heatmap
        self.assertIn("heatDays.slice(heatDays.length - spec.days)", PLUGIN_JS)
        self.assertEqual(PLUGIN_JS.count('call("bank.dashboard_heatmap")'), 1)

    def test_04_hover_keeps_date_and_count(self) -> None:
        self.assertIn('node.title = cell.date + "：" + cell.count + " 题"', PLUGIN_JS)

    def test_05_copy_uses_data_and_never_zhanji(self) -> None:
        """用户口径：看板文案一律称「数据」，不出现「战绩」。"""
        for label, source in (("plugin.js", PLUGIN_JS),
                              ("plugin_ui.js", PLUGIN_UI_JS),
                              ("plugin.toml", PLUGIN_TOML)):
            self.assertNotIn("战绩", source, f"{label} 不得残留「战绩」")
        self.assertIn("录题数据一览", PLUGIN_JS)
        # 默认 week 档 title 为「近一周」，骨架与切档两处标题都拼「录题数据」。
        self.assertIn(
            '{ key: "week", label: "近一周", title: "近一周", days: 7 }', PLUGIN_JS)
        self.assertIn('heatSpec().title + "录题数据"', PLUGIN_JS)
        self.assertIn('spec.title + "录题数据"', PLUGIN_JS)


if __name__ == "__main__":
    unittest.main()
