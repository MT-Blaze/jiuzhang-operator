"""组卷排版 v2 宿主转发与后端路由契约测试（替代旧 /api/paper-templates 测试）。

旧 ``app/api/paper_templates.py`` 与 ``paper_gen_templates.toml`` 已随 2026-12-24 重写退役：
模板/组卷配置改由插件后端写 ``data/workspaces/<id>/paper_gen_config.toml``，试卷记录写
``paper_gen_record_<id>.toml``。本文件守宿主侧：
- 旧路由与旧中继方法不再存在；
- 新 ``paper.*`` / ``basket.add`` / ``bank.paper_catalog`` / ``ai.complete`` 全部进白名单；
- 写操作经宿主代取一次性令牌，二进制导出由宿主落盘下载；
- 插件后端确实声明 [backend] 且路由文件包含约定入口。

运行：``.venv/Scripts/python.exe -m unittest tests.test_paper_templates_api``
"""

from __future__ import annotations

import unittest
from pathlib import Path

from app.core.config import plugin_source_root
from app.core.plugins.contract import manifests

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PAPER_DIR = PLUGIN_SOURCE_DIR / "org.jiuzhang.paper-gen"


def host_js(name: str) -> str:
    return (ROOT / "static" / "js" / name).read_text(encoding="utf-8")


class PaperHostWiringTest(unittest.TestCase):
    def test_01_old_route_is_retired(self) -> None:
        self.assertFalse((ROOT / "app" / "api" / "paper_templates.py").exists())
        main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertNotIn("paper_templates", main)
        command = host_js("stage_command.js")
        self.assertNotIn("paper.templates_load", command)
        self.assertNotIn("paper.templates_save", command)

    def test_02_new_relay_methods_whitelisted(self) -> None:
        command = host_js("stage_command.js")
        expected = [
            "paper.config_load", "paper.config_save",
            "paper.records_list", "paper.records_get", "paper.records_save", "paper.records_delete",
            "paper.preview", "paper.export", "paper.pandoc_status",
            "basket.add", "bank.paper_catalog", "ai.complete",
        ]
        for method in expected:
            self.assertIn('"' + method + '"', command, f"宿主白名单缺 {method}")
        ai_only = command[command.index("var AI_ONLY_METHODS"):command.index("var AGENT_READ_METHODS")]
        self.assertIn('"ai.complete"', ai_only, "ai.complete 必须只对 ai:invoke 插件开放")

    def test_03_paper_relay_uses_token_and_host_download(self) -> None:
        relay = host_js("stage_relay_paper.js")
        for needle in (
            "/api/paper-gen/config", "/api/paper-gen/records",
            "/api/paper-gen/preview", "/api/paper-gen/export",
            "/api/paper-gen/pandoc/status", "rawFetchWithToken", "saveBlob",
            "paper.config_changed", "X-Export-Filename", "X-Export-Warning",
        ):
            self.assertIn(needle, relay)
        self.assertIn("withWriteToken", relay)
        self.assertIn("serialize", relay)
        # 导出目标白名单写死在宿主，避免插件传任意 target
        for target in ("student_pdf", "explain_pdf", "inplace_pdf", "answers_pdf", "sheet_pdf",
                       "tex", "word", "word_answers", "bundle"):
            self.assertIn('"' + target + '"', relay)

    def test_04_stage_injects_new_deps_and_bus_topic(self) -> None:
        stage = host_js("stage.js")
        self.assertIn("stageRelayPaper = window.JzoStageRelayPaper.create", stage)
        self.assertIn("broadcast: broadcast,", stage)
        self.assertIn("bus: bus,", stage)
        self.assertIn("intValue: intValue,", stage)
        registry = (ROOT / "app" / "core" / "plugins" / "registry.py").read_text(encoding="utf-8")
        self.assertIn('"paper.config_changed"', registry)

    def test_05_bank_relay_basket_add_catalog_and_rules(self) -> None:
        bank = host_js("stage_relay_bank.js")
        self.assertIn('method === "basket.add"', bank)
        self.assertIn('withWriteToken("/api/basket"', bank)
        self.assertIn("noteBasketChange(tab, \"add\"", bank)
        self.assertIn('method === "bank.paper_catalog"', bank)
        self.assertIn("/api/bank/paper/catalog", bank)
        self.assertIn('params.set("rules"', bank)
        self.assertIn("RULE_FIELDS", bank)
        self.assertIn('textValue(payload, "topic", 64)', bank)

    def test_06_ai_complete_relay_wired(self) -> None:
        agent = host_js("stage_relay_agent.js")
        self.assertIn('method === "ai.complete"', agent)
        self.assertIn("/api/ai/complete", agent)
        main = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn("ai_router", main)
        self.assertTrue((ROOT / "app" / "api" / "ai.py").is_file())


class PaperBackendContractTest(unittest.TestCase):
    def test_01_manifest_declares_backend_and_slots(self) -> None:
        manifest = manifests.load_manifest(PAPER_DIR)
        self.assertEqual(manifest["id"], "org.jiuzhang.paper-gen")
        self.assertEqual(manifest["version"], "2.0.0")
        self.assertIn("stage.center", manifest["slots"])
        self.assertIn("sidebar.right", manifest["slots"])
        self.assertEqual(manifest["backend"]["module"], "backend")
        self.assertIn("ai:invoke", manifest["permissions"])
        self.assertIn("questions:write", manifest["permissions"])
        self.assertTrue((PAPER_DIR / "backend" / "__init__.py").is_file())

    def test_02_routes_and_workspace_storage_locations(self) -> None:
        routes = (PAPER_DIR / "backend" / "papergen" / "routes.py").read_text(encoding="utf-8")
        for path in (
            "/config", "/records", "/records/{record_id}", "/preview",
            "/preview/{preview_id}/pages/{number}", "/export", "/pandoc/status", "/health",
        ):
            self.assertIn(path, routes)
        self.assertIn("require_write_token", routes)
        runtime = (PAPER_DIR / "backend" / "papergen" / "runtime.py").read_text(encoding="utf-8")
        self.assertIn("paper_gen_config.toml", runtime)
        self.assertIn("paper_gen_record", (PAPER_DIR / "backend" / "papergen" / "records_store.py").read_text(encoding="utf-8"))
        self.assertNotIn("paper_gen_templates.toml", runtime)

    def test_03_backend_does_not_import_app(self) -> None:
        backend = PAPER_DIR / "backend"
        for path in backend.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            lines = path.read_text(encoding="utf-8").splitlines()
            for line in lines:
                stripped = line.strip()
                self.assertFalse(stripped.startswith("import app") or stripped.startswith("from app"),
                                 f"{path.name} 不得 import app：{stripped}")

    def test_04_comments_keep_reference_attribution(self) -> None:
        text = "\n".join(path.read_text(encoding="utf-8") for path in (PAPER_DIR / "backend" / "papergen").glob("*.py"))
        self.assertIn("JudgePeach/math-question-bank", text)
        self.assertIn("AGPL-3.0-only", text)


if __name__ == "__main__":
    unittest.main()
