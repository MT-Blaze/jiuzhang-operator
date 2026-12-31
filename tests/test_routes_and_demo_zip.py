"""默认路由与 demo_plugin.zip 契约。

覆盖两件事：
1. ``/`` 直达工作台、``/about`` 保留底座介绍页、About/索引收进 ``/settings``；
2. demo_plugin.zip 本体通过插件安装器的全套契约校验，且含 5 道合规题目。

运行：``.venv/Scripts/python.exe -m unittest tests.test_routes_and_demo_zip``
"""

from __future__ import annotations

import asyncio
import io
import tomllib
import unittest
import zipfile
from pathlib import Path

from app import __version__  # noqa: F401  确保包可导入
from app.core import toml_io  # noqa: E402
from tests.core_sources import workspace_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
STATIC = ROOT / "static"
DEMO_ZIP = ROOT / "examples" / "demo_plugin.zip"
DEMO_PLUGIN_ID = "org.jiuzhang.demo-bank"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class DefaultRouteTest(unittest.TestCase):
    """/ 直达工作台；/about 挂底座介绍页；/workspace 保留。"""

    def setUp(self) -> None:
        from app.main import app

        self.endpoints = {
            getattr(route, "path", None): getattr(route, "endpoint", None)
            for route in app.routes
        }

    def _assert_page(self, path: str, name: str) -> None:
        from app.main import _render_page

        endpoint = self.endpoints.get(path)
        self.assertIsNotNone(endpoint, f"缺少路由 {path}")
        response = asyncio.run(endpoint())
        self.assertEqual(response.body, _render_page(name))
        self.assertIn("no-store", response.headers["cache-control"])

    def test_01_root_serves_workspace(self) -> None:
        self._assert_page("/", "workspace.html")

    def test_02_about_serves_intro_page(self) -> None:
        self._assert_page("/about", "index.html")

    def test_03_workspace_route_kept(self) -> None:
        self._assert_page("/workspace", "workspace.html")

    def test_03b_e_route_serves_workspace(self) -> None:
        """专属端口时代的唯一标准入口：/e 直达工作台主页面。"""
        self._assert_page("/e", "workspace.html")

    def test_04_sidebar_has_no_about_link(self) -> None:
        """v0.5.4：About 与插件索引不再堆在左栏，统一收进设置页。"""
        text = _read(STATIC / "workspace.html")
        self.assertNotIn('href="/about"', text)
        self.assertNotIn('href="/plugins"', text)
        # 定调令：左下角不再有齿轮跳页链接，改为纯图标开画布页签；
        # /settings 仍作为防变砖兜底路由存在（见 test_settings_page）。
        self.assertIn('id="wsConsoleBtn"', text)
        self.assertNotIn('id="wsSettingsLink"', text)

        settings_text = _read(STATIC / "settings.html")
        self.assertIn('href="/about"', settings_text)
        self.assertIn("关于底座", settings_text)
        self.assertIn("（About）", settings_text)
        # 不许再留一个指回 / 的「底座首页」链接（/ 现在就是工作台自己）
        self.assertNotIn(">底座首页</a>", text)

    def test_05_settings_route_serves_settings_page(self) -> None:
        self._assert_page("/settings", "settings.html")

    def test_06_assistant_plugin_is_gone(self) -> None:
        # 2026-11-05：常驻 AI 助手整块下架，宿主壳也不得替它留任何欢迎话术。
        self.assertFalse((PLUGIN_SOURCE_DIR / "org.jiuzhang.chat").exists(),
                         "AI 助手插件必须物理删除")
        host_text = workspace_source()
        self.assertNotIn("系统已为您预置了", host_text, "宿主壳不得替插件说谎")


class DemoZipContractTest(unittest.TestCase):
    """demo_plugin.zip 本体：结构、清单与 5 道合规题目。"""

    def setUp(self) -> None:
        self.zf = zipfile.ZipFile(io.BytesIO(DEMO_ZIP.read_bytes()))
        self.names = self.zf.namelist()

    def tearDown(self) -> None:
        self.zf.close()

    def _member(self, relative: str) -> bytes:
        return self.zf.read(f"{DEMO_PLUGIN_ID}/{relative}")

    def test_01_single_top_level_dir_named_by_id(self) -> None:
        tops = {name.split("/", 1)[0] for name in self.names}
        self.assertEqual(tops, {DEMO_PLUGIN_ID})

    def test_02_required_members_present(self) -> None:
        for relative in ("plugin.toml", "LICENSE", "dist/index.html", "dist/plugin.js",
                         "seed/questions.toml"):
            self.assertIn(f"{DEMO_PLUGIN_ID}/{relative}", self.names)

    def test_03_manifest_matches_contract(self) -> None:
        manifest = tomllib.loads(self._member("plugin.toml").decode("utf-8"))
        self.assertEqual(manifest["id"], DEMO_PLUGIN_ID)
        self.assertEqual(manifest["license"], "AGPL-3.0-only")
        self.assertEqual(manifest["api_version"], "1.0")
        self.assertNotIn("backend", manifest)

    def test_04_five_questions_pass_schema(self) -> None:
        from app.core import question_contract

        document = toml_io.loads(self._member("seed/questions.toml").decode("utf-8"))
        questions = document["questions"]
        self.assertEqual(len(questions), 5)
        for question in questions:
            try:
                question_contract.validate(question)
            except question_contract.ContractError as exc:
                self.fail(f"题目 {question.get('id')} 不合规：{exc.errors}")

    def test_05_plugin_js_has_questions_inlined(self) -> None:
        script = self._member("dist/plugin.js").decode("utf-8")
        self.assertNotIn("/*__SEED_QUESTIONS__*/[]", script, "构建时未内联题目数据")
        self.assertIn("q_demo_bank_0001", script)
        self.assertNotIn("</script", script.lower(), "内联数据不得提前闭合 script")


if __name__ == "__main__":
    unittest.main()
