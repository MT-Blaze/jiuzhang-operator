"""组卷排版插件（org.jiuzhang.paper-gen）v2.0.0 契约测试。

旧的 DOM 排版内核 / 组件模板弹窗外壳已在 2026-12-24 重写中退役，旧测试
（A4 几何、虚排引擎、探针 data-* 指标）随之退役；本文件改守新契约：

- 清单：舞台 + 右栏辅助面板 + 后端声明 + 权限（读/写/AI）与命令；
- 前端只吃宿主总线与本地资源：无远程资源、无后行断言、无凭据/持久化直连；
- 模块化顺序与资产齐全（每个 dist 资源都在入口页加载）；
- 发行 zip 顶层为插件 id 且携带 backend，无缓存/临时文件。

运行：``.venv/Scripts/python.exe -m unittest tests.test_paper_gen_contract``
"""

from __future__ import annotations

import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from app.core.config import plugin_source_root
from app.core.plugins.contract import manifests
from app.core.plugins.registry import validate_plugin
from tests.core_sources import bundle_local_assets
from tools.build_plugin import build_plugin

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_DIR = PLUGIN_SOURCE_DIR / "org.jiuzhang.paper-gen"
DIST = PLUGIN_DIR / "dist"


def read(name: str) -> str:
    if name.endswith(".js"):
        return bundle_local_assets(DIST / "index.html", "script")
    return (DIST / name).read_text(encoding="utf-8")


class PaperGenManifestTest(unittest.TestCase):
    def test_01_manifest_passes_host_validation(self) -> None:
        manifest = manifests.load_manifest(PLUGIN_DIR)
        info = validate_plugin(PLUGIN_DIR, manifest)
        self.assertEqual(info["id"], "org.jiuzhang.paper-gen")
        self.assertIn("stage.center", info["slots"])
        self.assertIn("sidebar.right", info["slots"])
        self.assertTrue(info["entry_url"].startswith("/plugin-assets/"))
        self.assertEqual(manifest["backend"]["module"], "backend")

    def test_02_stage_is_high_priority_and_single_instance(self) -> None:
        manifest = manifests.load_manifest(PLUGIN_DIR)
        stage = manifest["stage"]
        self.assertEqual(stage["region"], "center")
        self.assertEqual(stage["mode"], "takeover")
        self.assertEqual(stage["priority"], 70)
        self.assertIs(stage["singleton"], True)
        self.assertLessEqual(len(stage["title"]), 24)

    def test_03_permissions_cover_basket_and_ai(self) -> None:
        manifest = manifests.load_manifest(PLUGIN_DIR)
        self.assertEqual(sorted(manifest["permissions"]),
                         ["ai:invoke", "questions:read", "questions:write"])
        self.assertIn("paper.generate", manifest["capabilities"])

    def test_04_bus_topics_include_two_frame_config_sync(self) -> None:
        manifest = manifests.load_manifest(PLUGIN_DIR)
        self.assertIn("paper.config_changed", manifest["bus"]["subscribe"])
        self.assertIn("paper.config_changed", manifest["bus"]["publish"])
        self.assertIn("basket.changed", manifest["bus"]["subscribe"])
        self.assertIn("system.question_updated", manifest["bus"]["subscribe"])

    def test_05_commands_and_handlers_present(self) -> None:
        source = read("plugin.js")
        for command_id in (
            "org.jiuzhang.action.process.generate_paper",
            "org.jiuzhang.action.output.export_paper",
        ):
            self.assertIn('commandId === "' + command_id + '"', source)


class PaperGenFrontendContractTest(unittest.TestCase):
    EXPECTED_MODULES = (
        "core_defaults.js", "core_host.js", "core_render.js", "core_selection.js",
        "core_actions.js", "core_store.js", "ui_modal.js", "ui_filter.js",
        "ui_blueprint.js", "ui_stream.js", "ui_sheet.js", "ui_records.js",
        "ui_aux.js", "plugin.js",
    )
    EXPECTED_STYLES = ("layout.css", "cards.css", "paper.css")

    def test_01_all_modules_exist_and_are_loaded(self) -> None:
        html = read("index.html")
        for name in self.EXPECTED_MODULES + self.EXPECTED_STYLES:
            self.assertTrue((DIST / name).is_file(), f"缺 {name}")
            self.assertIn(name, html, f"{name} 未在 index.html 加载")
        # 入口页目录里不允许多余未加载的 JS/CSS
        listed = set(re.findall(r'(?:src|href)="([^"]+)"', html))
        for asset in DIST.iterdir():
            if asset.suffix in (".js", ".css"):
                self.assertIn(asset.name, listed, f"{asset.name} 没被入口页加载")

    def test_02_mathjax_is_local(self) -> None:
        html = read("index.html")
        self.assertIn("/static/vendor/mathjax/jzo_mathjax.js", html)
        self.assertIn("/static/vendor/mathjax/tex-svg-full.js", html)
        self.assertNotIn("cdn", html.lower())

    def test_03_no_remote_assets_or_lookbehind(self) -> None:
        for path in sorted(DIST.iterdir()):
            if path.suffix not in (".html", ".css", ".js"):
                continue
            source = path.read_text(encoding="utf-8")
            self.assertNotIn("http://", source, f"{path.name} 不得引用远程资源")
            self.assertNotIn("https://", source, f"{path.name} 不得引用远程资源")
            self.assertNotIn("@import", source, f"{path.name} 不得远程导入样式")
            self.assertNotIn("(?<", source, f"{path.name} 不得使用正则后行断言")

    def test_04_plugin_never_touches_credentials_or_host_storage(self) -> None:
        source = read("plugin.js")
        combined = "\n".join(
            (DIST / name).read_text(encoding="utf-8") for name in self.EXPECTED_MODULES
        )
        for needle in ("X-JZO-Token", "local_token", "api_key", "sk-", "localStorage",
                       "parent.document"):
            self.assertNotIn(needle, combined, f"插件侧不得出现：{needle}")
        self.assertIn("postMessage", source + combined)

    def test_05_backend_route_contract_present(self) -> None:
        routes = (PLUGIN_DIR / "backend" / "papergen" / "routes.py").read_text(encoding="utf-8")
        for needle in ("/api/paper-gen", "/config", "/records", "/preview", "/export"):
            self.assertIn(needle, routes)
        self.assertIn("require_write_token", routes)

    def test_06_ux_surfaces_are_generated(self) -> None:
        combined = "\n".join((DIST / name).read_text(encoding="utf-8") for name in self.EXPECTED_MODULES)
        for needle in (
            "编辑卷面", "成品预览", "整卷讲题", "试卷记录", "AI 选题", "分组配题",
            "我的模板", "导入 JSON", "导出 JSON", "第 ${entry.number} 题",
            "start_lecture", "content_override", "solution_space_cm", "solution_space_lines",
        ):
            self.assertIn(needle, combined, f"界面能力缺失：{needle}")


class PaperGenPackageTest(unittest.TestCase):
    def test_01_zip_top_level_is_plugin_id_and_carries_backend(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = build_plugin(PLUGIN_DIR, Path(tmp))
            self.assertTrue(target.is_file())
            with zipfile.ZipFile(target) as bundle:
                names = bundle.namelist()
        self.assertTrue(names)
        for name in names:
            parts = name.split("/")
            self.assertEqual(parts[0], "org.jiuzhang.paper-gen", name)
            self.assertNotIn(".env", parts, name)
            self.assertNotIn("__pycache__", parts, name)
        joined = "\n".join(names)
        self.assertIn("org.jiuzhang.paper-gen/plugin.toml", joined)
        self.assertIn("org.jiuzhang.paper-gen/dist/index.html", joined)
        self.assertIn("org.jiuzhang.paper-gen/backend/__init__.py", joined)
        self.assertIn("org.jiuzhang.paper-gen/backend/papergen/latex_gen.py", joined)
        self.assertIn("org.jiuzhang.paper-gen/LICENSE", joined)
        self.assertFalse(any(name.endswith((".pyc", ".log", ".tmp", ".zip")) for name in names))


if __name__ == "__main__":
    unittest.main()
