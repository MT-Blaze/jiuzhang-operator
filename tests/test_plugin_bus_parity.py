"""官方插件的 bus.subscribe 与代码监听必须逐字全等（#18-结 第七条遗留）。

三段判据，缺一不算收口：
- **清单 == 代码**：``plugin.toml`` 的 ``bus.subscribe`` 与入口页加载的插件 JS 里真的按 ``event``
  分支处理的主题集合必须完全相等——多写是假授权，少写是暗通道；
- **声明即生效**：声明的每个主题必须活在宿主白名单里，装上后一条不许被 ``_normalize_bus`` 丢弃；
- **投递可达**：代码处理的每个主题必须能在 ``static/js`` 里找到宿主的一次 ``broadcast``/``notify``，
  否则那条分支永远不触发（``stage.tab.*`` 就是这么断掉右栏助手清快照的）。

扫描器本身带负向对照，防止「扫不到」被当成「没问题」。

**独立控制台页不进本对账**：像 ``org.jiuzhang.bank-console`` 这种插件，``entry.frontend``
只是落地页（不挂任何本地脚本），真实界面由宿主 ``contributes.dict_panels[*].page_url``
提供、根本不跑在 iframe 里，也就没有总线订阅。把它当入口页扫只会扫到空气；但「空集」
不能自己变绿——``test_06`` 把排除条件钉死：必须声明 dict_panels、入口页确实无本地脚本、
且 ``bus.subscribe`` 为空，三条齐了才准排除。

运行：``.venv/Scripts/python.exe -m unittest tests.test_plugin_bus_parity``
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from app.core.plugins.contract import manifests
from app.core.plugins.registry import _normalize_bus
from tests.core_sources import plugin_bundle

ROOT = Path(__file__).resolve().parents[1]
from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGINS_DIR = PLUGIN_SOURCE_DIR
HOST_JS = sorted((ROOT / "static" / "js").glob("*.js"))

HANDLED = re.compile(r"\.event\s*(?:===|==)\s*[\"']([A-Za-z0-9_.]+)[\"']")
DELIVERED = re.compile(r"\b(?:broadcast|notify)\(\s*(?:[^,()]+,\s*)?[\"']([A-Za-z0-9_.]+)[\"']")
SCRIPT_SRC = re.compile(r"<script[^>]*src=\"([^\"]+)\"")


def _entry_page(plugin_dir: Path) -> Path:
    frontend = (manifests.load_manifest(plugin_dir).get("entry") or {}).get(
        "frontend") or "dist/index.html"
    return plugin_dir / frontend


def _dict_panels(plugin_dir: Path) -> list:
    manifest = manifests.load_manifest(plugin_dir)
    return (manifest.get("contributes") or {}).get("dict_panels") or []


def _has_local_script(page: Path) -> bool:
    """入口页是否挂了插件自己的脚本（``/static/`` 是底座公共资产，不算插件源码）。"""
    if not page.is_file():
        return False
    return any(
        not value.startswith("/static/")
        for value in SCRIPT_SRC.findall(page.read_text(encoding="utf-8"))
    )


def standalone_consoles() -> list[Path]:
    """仅提供独立控制台页的插件：声明 ``contributes.dict_panels``，但入口页只是落地页
    （不挂任何本地脚本），真实界面由宿主 ``page_url`` 提供、不在 iframe 里跑总线。"""
    out = []
    for plugin_dir in sorted(PLUGINS_DIR.glob("org.jiuzhang.*")):
        if manifests.manifest_path(plugin_dir) is None:
            continue
        if manifests.load_manifest(plugin_dir).get("headless"):
            continue
        if not _dict_panels(plugin_dir):
            continue
        if _has_local_script(_entry_page(plugin_dir)):
            continue
        out.append(plugin_dir)
    return out


def official_plugins() -> list[Path]:
    """带界面的官方插件：headless 引擎与独立控制台页都不参与 iframe 总线对账。"""
    consoles = {plugin_dir.name for plugin_dir in standalone_consoles()}
    out = []
    for plugin_dir in sorted(PLUGINS_DIR.glob("org.jiuzhang.*")):
        if plugin_dir.name in consoles:
            continue
        if manifests.manifest_path(plugin_dir) is None:
            continue
        if manifests.load_manifest(plugin_dir).get("headless"):
            continue
        out.append(plugin_dir)
    return out


# 宿主定向通知（notify）不是总线订阅：portal 收摊与 Esc 由 stage_portal 直投，
# 插件在同一 message 监听里按 event 分支处理，不应要求写进 bus.subscribe。
NOTIFY_ONLY = {"stage.portal.stage", "stage.portal.off", "stage.escape"}


def handled_topics(plugin_dir: Path) -> set[str]:
    """入口页（dist/ 或 webui/）加载的全部本地脚本，按页面次序拼接后扫描。"""
    return set(HANDLED.findall(plugin_bundle(plugin_dir.name))) - NOTIFY_ONLY


def declared_topics(plugin_dir: Path) -> set[str]:
    manifest = manifests.load_manifest(plugin_dir)
    return set((manifest.get("bus") or {}).get("subscribe") or [])


def delivered_topics() -> set[str]:
    found: set[str] = set()
    for js in HOST_JS:
        found |= set(DELIVERED.findall(js.read_text(encoding="utf-8")))
    return found


class BusParityContract(unittest.TestCase):
    def setUp(self) -> None:
        self.plugins = official_plugins()
        self.assertTrue(self.plugins, "plugins/ 下必须扫到官方插件目录")
        self.delivered = delivered_topics()

    def test_01_scanner_is_not_vacuous(self) -> None:
        """负向对照：扫描器必须真能分辨「多声明」「少声明」两种漂移。"""
        self.assertEqual(
            set(HANDLED.findall('a.addEventListener(function(e){ m.event === "p.q"; if (m.event == "r.s") {} });')),
            {"p.q", "r.s"},
        )
        self.assertNotIn("secrets.dump", self.delivered)
        self.assertTrue(self.delivered, "宿主投递主题扫成空集说明判据失效")

    def test_02_manifest_matches_known_shape(self) -> None:
        """参与对账的 iframe 插件集合与各自主题都必须和已知形状逐字一致。"""
        # org.jiuzhang.chat 已随旧 chat 插件包退役，源码树里不再有该目录。
        expect = {
            "org.jiuzhang.bank-engine": {"question.updated", "system.question_updated",
                                         "system.pending_updated"},
            "org.jiuzhang.editor": {"system.open_editor", "ui.params.changed", "editor.apply_patch",
                                    "stage.selection", "system.question_updated",
                                    "system.pending_updated", "editor.collect_files",
                                    "editor.canvas_state", "editor.dup_review",
                                    "editor.clean_review", "editor.clean_review_state",
                                    # 军令 #32 · 第五步：重题池那一屏（开/关窗）与整批扫灯·全部入库
                                    "editor.pool_review", "editor.batch_review",
                                    # 军令·查重三栏：裁判台发令变身 / 决断后换题 / Esc 收窗
                                    "editor.dup_compare",
                                    # 录题偏好：辅助栏改、画布收（AI 提示词 / 预设难度 / 自动暂存）
                                    "editor.settings"},
            "org.jiuzhang.paper-gen": {"ui.params.changed", "basket.changed",
                                       "system.question_updated", "question.updated",
                                       "paper.config_changed"},
            # 讲题台只靠宿主请求驱动（激活/命令/取题），不订总线通知，真话为空集。
            "org.jiuzhang.lecture": set(),
        }
        self.assertEqual(
            {plugin_dir.name for plugin_dir in self.plugins}, set(expect),
            "参与总线对账的 iframe 插件集合变了（新增/删减都要显式登记，别让它悄悄掉出扫描）",
        )
        for plugin_dir in self.plugins:
            with self.subTest(plugin=plugin_dir.name):
                self.assertEqual(declared_topics(plugin_dir), expect[plugin_dir.name])

    def test_03_declared_equals_handled(self) -> None:
        for plugin_dir in self.plugins:
            with self.subTest(plugin=plugin_dir.name):
                declared, handled = declared_topics(plugin_dir), handled_topics(plugin_dir)
                self.assertEqual(
                    declared, handled,
                    f"声明未处理={sorted(declared - handled)} 处理未声明={sorted(handled - declared)}")

    def test_04_every_declaration_survives_normalize(self) -> None:
        for plugin_dir in self.plugins:
            with self.subTest(plugin=plugin_dir.name):
                declared = sorted(declared_topics(plugin_dir))
                info = _normalize_bus({"subscribe": declared, "publish": ["region.dock"]})
                self.assertEqual(sorted(info["subscribe"]), declared,
                                 "有主题被宿主白名单静默丢弃：清单写着、通道却不存在")

    def test_05_every_handler_is_reachable(self) -> None:
        for plugin_dir in self.plugins:
            with self.subTest(plugin=plugin_dir.name):
                silent = sorted(handled_topics(plugin_dir) - self.delivered)
                self.assertEqual(silent, [], "这些主题宿主压根不投递，代码分支永远不触发")

    def test_06_standalone_console_exclusion_is_pinned(self) -> None:
        """把「独立控制台不进 iframe 总线对账」这件事钉死，防止空集被误判为绿。

        被排除的插件必须同时满足三条：声明 ``dict_panels``（界面由宿主 page_url 提供）、
        入口页确实不挂本地脚本（只是落地页）、``bus.subscribe`` 为空。任何一条不成立，
        都说明它该回到总线对账，而不是继续躲在排除名单里。
        """
        consoles = standalone_consoles()
        self.assertEqual(
            {plugin_dir.name for plugin_dir in consoles},
            set(),
            "独立控制台集合变了：字典页已随题库三合一并入引擎，不再有独立控制台插件",
        )
        covered = {plugin_dir.name for plugin_dir in self.plugins} | {
            plugin_dir.name for plugin_dir in consoles}
        every_frontend = {
            plugin_dir.name
            for plugin_dir in sorted(PLUGINS_DIR.glob("org.jiuzhang.*"))
            if manifests.manifest_path(plugin_dir) is not None
            and not manifests.load_manifest(plugin_dir).get("headless")
        }
        self.assertEqual(covered, every_frontend, "有 iframe 插件既没对账也没被显性排除")
        for plugin_dir in consoles:
            with self.subTest(plugin=plugin_dir.name):
                self.assertTrue(_dict_panels(plugin_dir), "被排除的插件必须声明 dict_panels")
                self.assertFalse(
                    _has_local_script(_entry_page(plugin_dir)),
                    "入口页一旦挂上本地脚本，就该回到总线对账而不是继续排除",
                )
                self.assertEqual(
                    declared_topics(plugin_dir), set(),
                    "被排除的插件 bus.subscribe 必须为空，否则排除就成了暗通道",
                )


if __name__ == "__main__":
    unittest.main()
