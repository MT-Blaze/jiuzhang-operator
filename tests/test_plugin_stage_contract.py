"""插件舞台声明（stage / bus）后端校验契约：v0.6.0 军令任务 3.2。

要点：
- ``slots`` 新增 ``stage.center``，声明它的插件才能在中栏画布开页签；
- 写了 ``stage`` 却没要 ``stage.center`` 直接拒装：声明了没有落点的能力就是假能力；
- ``stage``/``bus`` 走宽容归一（同 ``ui`` 口径）：非法值退回最保守档，不整包拒装；
- ``bus.publish`` 白名单只放三区投递与舞台选区，绝不放行 ui.params.* / layout.*。

运行：``.venv/Scripts/python.exe -m unittest tests.test_plugin_stage_contract``
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))


import copy
import shutil
import tempfile
import unittest
from pathlib import Path

from app.api.plugins import InstalledPlugin
from app.core import toml_io
from app.core.config import plugin_source_root
from app.core.plugins import registry as plugins
from app.core.plugins.contract import manifests
from app.core.plugins.registry import PluginRejected, validate_plugin

PLUGIN_SOURCE_DIR = plugin_source_root() or (_path(__file__).resolve().parents[1] / "plugins")
PLUGIN_ID = "com.example.stage-probe"

BASE_MANIFEST = {
    "schema_version": "1.0",
    "id": PLUGIN_ID,
    "name": "舞台契约探针",
    "version": "1.0.0",
    "api_version": "1.0",
    "kind": "renderer",
    "description": "只用于舞台声明校验的最小插件",
    "license": "Apache-2.0",
    "entry": {"frontend": "dist/index.html"},
    "slots": ["question.card"],
    "capabilities": ["question.render"],
    "permissions": [],
}


def build_plugin_dir(root: Path, manifest: dict) -> Path:
    plugin_dir = root / manifest["id"]
    (plugin_dir / "dist").mkdir(parents=True, exist_ok=True)
    (plugin_dir / "LICENSE").write_text("Apache License 2.0 (fixture)", encoding="utf-8")
    (plugin_dir / "dist" / "index.html").write_text("<!doctype html><title>p</title>", encoding="utf-8")
    toml_io.write(plugin_dir / "plugin.toml", manifest)
    return plugin_dir


class StageDeclarationTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def validate(self, **overrides) -> dict:
        manifest = copy.deepcopy(BASE_MANIFEST)
        manifest.update(overrides)
        return validate_plugin(build_plugin_dir(self.root, manifest), manifest)

    def test_01_stage_slot_is_accepted(self) -> None:
        info = self.validate(slots=["stage.center"])
        self.assertEqual(info["slots"], ["stage.center"])
        self.assertEqual(info["stage"]["region"], "center")
        self.assertEqual(info["stage"]["mode"], "embed", "未写 stage 时给最保守的内嵌档")

    def test_02_stage_without_slot_is_rejected(self) -> None:
        with self.assertRaises(PluginRejected) as caught:
            self.validate(stage={"mode": "takeover"})
        self.assertIn("stage.center", str(caught.exception))

    def test_03_unknown_slot_value_still_rejected(self) -> None:
        with self.assertRaises(PluginRejected):
            self.validate(slots=["stage.left"])

    def test_04_illegal_mode_falls_back_to_embed(self) -> None:
        info = self.validate(slots=["stage.center"], stage={"mode": "overlay"})
        self.assertEqual(info["stage"]["mode"], "embed")

    def test_05_fullscreen_and_priority_are_carried(self) -> None:
        info = self.validate(
            slots=["stage.center"],
            stage={"mode": "fullscreen", "title": "全屏答题卡", "priority": 999},
        )
        self.assertEqual(info["stage"]["mode"], "fullscreen")
        self.assertEqual(info["stage"]["title"], "全屏答题卡")
        self.assertEqual(info["stage"]["priority"], 100, "优先级必须夹在 ±100 内")

    def test_06_long_title_is_truncated(self) -> None:
        info = self.validate(slots=["stage.center"], stage={"title": "标" * 80})
        self.assertLessEqual(len(info["stage"]["title"]), 24)

    def test_07_stage_field_is_not_a_string(self) -> None:
        info = self.validate(slots=["stage.center"], stage="fullscreen")
        self.assertIsNone(info["stage"], "写错类型的 stage 只能作废，不许猜")


class BusGrantTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def validate(self, bus) -> dict:
        manifest = copy.deepcopy(BASE_MANIFEST)
        if bus is not None:
            manifest["bus"] = bus
        return validate_plugin(build_plugin_dir(self.root, manifest), manifest)

    def test_01_defaults_are_minimal(self) -> None:
        info = self.validate(None)
        self.assertEqual(info["bus"]["publish"], ["region.dock"])
        self.assertEqual(info["bus"]["subscribe"], ["ui.params.changed"])

    def test_02_publish_whitelist_blocks_panel_and_layout(self) -> None:
        info = self.validate(
            {"publish": ["region.dock", "ui.params.changed", "layout.changed", "region.right"]}
        )
        self.assertEqual(sorted(info["bus"]["publish"]), ["region.dock", "region.right"])

    def test_03_subscribe_whitelist_filters_unknown_topics(self) -> None:
        info = self.validate({"subscribe": ["ui.params.changed", "secrets.dump", "theme.changed"]})
        self.assertEqual(
            sorted(info["bus"]["subscribe"]), ["theme.changed", "ui.params.changed"]
        )

    def test_04_topic_lists_are_capped(self) -> None:
        """主题清单必须封顶。上限值只认 `_BUS_MAX_TOPICS` 一处，别在判据里写死数字——
        军令 #31 给录题插件加了第九条（查重开窗）时，写死的 8 会把真需求顶回去。"""
        info = self.validate({"subscribe": ["theme.changed"] * 40})
        self.assertLessEqual(len(info["bus"]["subscribe"]), plugins._BUS_MAX_TOPICS)
        # 反过来也要紧：上限被一路抬到几十条，等于没有上限。
        # 军令 #32 第五步抬到 16：录题插件订 13 ∪ 发 11 = 16 个主题名（重题池两帧各加一条），
        # 12 已经把第 13 条静默裁掉。再抬必须先重数官方插件的实际主题名。
        self.assertLessEqual(plugins._BUS_MAX_TOPICS, 16, "总线主题上限不许无节制抬升")
        # 抬上来的余量得真够用：任何官方插件的订阅清单都不许被截断。
        for manifest_path in sorted(PLUGIN_SOURCE_DIR.glob("org.jiuzhang.*/plugin.toml")):
            declared = toml_io.load(manifest_path, {}).get("bus") or {}
            self.assertLessEqual(len(declared.get("subscribe") or []), plugins._BUS_MAX_TOPICS,
                                 f"{manifest_path.parent.name} 的订阅已超出总线上限")

    def test_05_garbage_bus_field_is_ignored(self) -> None:
        info = self.validate("everything")
        self.assertEqual(info["bus"]["publish"], ["region.dock"])

    def test_06_order18_close_topics_are_granted(self) -> None:
        """#18-结 任务二：这四条主题必须声明即生效，不再被白名单静默丢弃。

        #BANK-VIEW-RETIRE 退役题库视图后，system.bank_query 已从白名单移除；
        它与 system.open_bank 一起都不许再被授权。
        """
        granted = ["system.question_updated", "plugin.updated",
                   "editor.apply_patch", "system.open_editor"]
        info = self.validate({"subscribe": granted})
        self.assertEqual(sorted(info["bus"]["subscribe"]), sorted(granted))
        retired = self.validate({"subscribe": ["system.bank_query", "system.open_bank"]})
        self.assertEqual(retired["bus"]["subscribe"], [],
                         "题库视图跳转链的系统主题都不许再被授权")

    def test_07_official_manifests_keep_every_declared_subscription(self) -> None:
        """官方插件订的每个主题都得活过校验：漏一个就是「插件订了但底座没授权」。

        headless 数据引擎（军令 #20）没有界面，可以一条都不订——其余插件必须有订阅。
        """
        root = Path(__file__).resolve().parents[1]
        for manifest_path in sorted((root / "plugins").glob("org.jiuzhang.*/plugin.toml")):
            manifest = toml_io.load(manifest_path, {})
            declared = (manifest.get("bus") or {}).get("subscribe") or []
            if manifest.get("headless") is not True:
                self.assertTrue(declared, manifest["id"])
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / manifest["id"]
                shutil.copytree(manifest_path.parent, target)
                info = validate_plugin(target, manifest)
            self.assertEqual(
                sorted(info["bus"]["subscribe"]), sorted(declared),
                "%s 的订阅被白名单截掉了：%s → %s" % (
                    manifest["id"], declared, info["bus"]["subscribe"]))


class DictPanelUrlTest(unittest.TestCase):
    """字典面板地址只收同源站内路径，外部域与控制字符一律拒装。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    @staticmethod
    def panel(**overrides) -> dict:
        item = {
            "key": "bank", "title": "题库字典", "capability": "bank.dict",
            "catalog_url": "/api/bank/engine/dict/catalog",
            "page_url": "/bank-console",
        }
        item.update(overrides)
        return item

    def validate(self, item: dict) -> dict:
        manifest = copy.deepcopy(BASE_MANIFEST)
        manifest.update({
            "kind": "tool",
            "slots": ["stage.center"],
            "capabilities": ["bank.dict"],
            "contributes": {"dict_panels": [item]},
        })
        return validate_plugin(build_plugin_dir(self.root, manifest), manifest)

    def test_01_external_and_unsafe_paths_are_rejected(self) -> None:
        bad = ["//evil.com", "http://evil.com", "/\\evil.com", "/bank\nconsole"]
        for value in bad:
            for field in ("catalog_url", "page_url"):
                with self.subTest(value=value, field=field):
                    with self.assertRaises(PluginRejected):
                        self.validate(self.panel(**{field: value}))

    def test_02_optional_urls_are_validated_too(self) -> None:
        for field in ("globals_url", "versions_url"):
            with self.subTest(field=field):
                with self.assertRaises(PluginRejected):
                    self.validate(self.panel(**{field: "//evil.com"}))

    def test_03_site_paths_for_both_dict_pages_pass(self) -> None:
        for page in ("/bank-console", "/norm-console"):
            with self.subTest(page=page):
                info = self.validate(self.panel(page_url=page))
                self.assertEqual(info["dict_panels"][0]["page_url"], page)

    def test_04_valid_optional_urls_are_kept(self) -> None:
        info = self.validate(self.panel(
            globals_url="/api/bank/engine/meta",
            versions_url="/api/bank/engine/textbook-versions",
        ))
        panel = info["dict_panels"][0]
        self.assertEqual(panel["globals_url"], "/api/bank/engine/meta")
        self.assertEqual(panel["versions_url"], "/api/bank/engine/textbook-versions")


class DiscoverySurfaceTest(unittest.TestCase):
    def test_01_api_model_carries_stage_and_bus(self) -> None:
        fields = set(InstalledPlugin.model_fields)
        self.assertIn("stage", fields)
        self.assertIn("bus", fields)

    def test_02_shipped_demo_plugin_declares_a_stage(self) -> None:
        """官方示例插件必须真能上舞台，否则这条能力就没有活的样板。"""
        root = Path(__file__).resolve().parents[1]
        source = root / "examples" / "demo_plugin"
        manifest = manifests.load_manifest(source)
        self.assertIn("stage.center", manifest["slots"])
        self.assertEqual(manifest["stage"]["mode"], "takeover")

        # 目录名必须等于 id，所以复制到临时目录后再走一遍真实校验
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / manifest["id"]
            shutil.copytree(source, target)
            info = validate_plugin(target, manifest)
        self.assertEqual(info["stage"]["mode"], "takeover")
        self.assertIn("region.dock", info["bus"]["publish"])
        self.assertTrue(info["entry_url"].startswith("/plugin-assets/"))


if __name__ == "__main__":
    unittest.main()
