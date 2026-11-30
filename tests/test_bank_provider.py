"""题库 provider 路由契约：v0.8.2 追加令「第三方题库可热插拔替换」。

守的是四条不读代码就想不到的底线：

1. **官方库只是默认值**：默认 provider 由通用能力解析器按已装清单给出，
   底座不写死任何插件 id；
2. **不合规的插件选不上题库**：必须已安装**且**声明 ``bank.provider`` 能力；
3. **配置失效要回退且要说人话**：被选中的库卸载后，读取回退默认库并带 ``fallback_reason``，
   绝不静默换成第三个插件（AGENTS「插件坏了，底座还能用」）；
4. **写接口必须鉴权**：切换 provider 是修改类操作，没写令牌进不来。

运行：``.venv/Scripts/python.exe -m unittest tests.test_bank_provider``
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))


import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core import toml_io, wire
from app.core.plugins.backend import services
from app.core.config import settings
from tests.core_sources import stage_source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
BANK = "org.jiuzhang.bank-engine"
LEGACY = "org.jiuzhang.core-bank"
PAPER = "org.jiuzhang.paper-gen"
CAP = "bank.provider"


class _Isolated(unittest.TestCase):
    """把 plugins_dir 与 root data 目录都搬进临时区，绝不碰本机 plugins/ 与 data/。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.plugins_dir = base / "plugins"
        self.plugins_dir.mkdir()
        self._saved = (os.environ.get("JZO_PLUGINS_DIR"), os.environ.get("JZO_DATA_DIR"))
        for name in (BANK, PAPER):
            shutil.copytree(PLUGIN_SOURCE_DIR / name, self.plugins_dir / name)
        os.environ["JZO_PLUGINS_DIR"] = str(self.plugins_dir)
        os.environ["JZO_DATA_DIR"] = str(base / "data")
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        plugins, data = self._saved
        for key, value in (("JZO_PLUGINS_DIR", plugins), ("JZO_DATA_DIR", data)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _strip_capability(self, plugin_id: str) -> None:
        manifest = self.plugins_dir / plugin_id / "plugin.toml"
        data = toml_io.load(manifest, {})
        data["capabilities"] = [c for c in data["capabilities"] if c != CAP]
        toml_io.write(manifest, data)


class ProviderResolutionTest(_Isolated):
    def test_01_default_is_bank_engine_and_says_so(self) -> None:
        info = services.resolve(CAP)
        self.assertEqual(BANK, info["plugin_id"])
        self.assertTrue(info["is_default"])
        self.assertTrue(info["installed"])
        self.assertEqual("", info["fallback_reason"], "没配置过时不该编造回退原因")

    def test_02_default_id_is_never_a_routing_target_elsewhere(self) -> None:
        """官方库 id 只许当「默认值/文案」，不许再出现在任何拼 URL 的行里。"""
        literal = BANK
        offenders = []
        targets = list((ROOT / "app").rglob("*.py")) + list((ROOT / "static" / "js").rglob("*.js"))
        for path in targets:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if literal not in line:
                    continue
                if "/api/bank/plugins" in line or ("encodeURIComponent" in line and "bank" in line):
                    offenders.append(f"{path.relative_to(ROOT)}:{number}")
        self.assertEqual([], offenders, "这些行把官方题库 id 写死成了路由目标：" + ", ".join(offenders))

    def test_03_declared_capability_is_required_to_be_eligible(self) -> None:
        ids = [item["id"] for item in services.candidates(CAP)]
        self.assertIn(BANK, ids, "官方题库引擎必须自己声明 bank.provider，否则默认库都选不上")
        self.assertNotIn(LEGACY, ids, "拆分前的 core-bank 不再作为可切换 provider 出现")
        self.assertNotIn(PAPER, ids, "组卷是消费端，不该出现在候选里")

    def test_04_set_and_read_back(self) -> None:
        services.set_active(CAP, BANK)
        info = services.resolve(CAP)
        self.assertEqual(BANK, info["plugin_id"])
        self.assertTrue(services.state_path().is_file())
        self.assertEqual(BANK, services.configured(CAP))

    def test_05_rejects_uninstalled_and_undeclared(self) -> None:
        import sys

        from fastapi import HTTPException

        from tests import bank_v2_support

        backend = bank_v2_support._load_backend(BANK)
        routes = sys.modules[backend.__name__ + ".compat_routes"]
        with self.assertRaises(HTTPException) as caught:
            routes.bank_provider_set({"plugin_id": "com.example.never-installed"})
        self.assertEqual(caught.exception.status_code, 400)
        self._strip_capability(BANK)
        with self.assertRaises(HTTPException) as caught:
            routes.bank_provider_set({"plugin_id": BANK})
        self.assertEqual(caught.exception.status_code, 400)
        with self.assertRaises(HTTPException) as caught:
            routes.bank_provider_set({"plugin_id": "../escape"})
        self.assertEqual(caught.exception.status_code, 400, "非法 id 也要拒，不能落盘")

    def test_06_stale_config_falls_back_to_default_with_reason(self) -> None:
        """被选中的库卸载后：回退默认库 + 如实报原因，不静默换成别的插件。"""
        services.set_active(CAP, BANK)
        shutil.rmtree(self.plugins_dir / BANK)
        with mock.patch.object(services, "_services", {}),                 mock.patch.object(services, "_order", []):
            info = services.resolve(CAP)
        self.assertEqual("", info["plugin_id"], "没有任何已装 provider 时如实回空，不编造")
        self.assertFalse(info["installed"], "官方库自己也没装时要如实报未安装")
        self.assertIn("未安装", info["fallback_reason"])

    def test_07_uninstalled_provider_falls_back_not_to_another_plugin(self) -> None:
        """配置指向一个已卸载的第三方库：必须回默认库，而不是随便挑一个装着的。"""
        third = self.plugins_dir / "com.example.bank"
        shutil.copytree(self.plugins_dir / BANK, third)
        manifest = third / "plugin.toml"
        data = toml_io.load(manifest, {})
        data["id"] = "com.example.bank"
        toml_io.write(manifest, data)
        services.set_active(CAP, "com.example.bank")
        shutil.rmtree(third)
        info = services.resolve(CAP)
        self.assertEqual(BANK, info["plugin_id"])
        self.assertIn("com.example.bank", info["fallback_reason"])

    def test_08_corrupt_config_is_treated_as_unset(self) -> None:
        services.state_path().parent.mkdir(parents=True, exist_ok=True)
        services.state_path().write_text('plugin_id = "', encoding="utf-8")
        info = services.resolve(CAP)
        self.assertEqual(BANK, info["plugin_id"])
        self.assertEqual("", info["fallback_reason"])

    def test_08b_legacy_core_bank_config_falls_back_to_engine(self) -> None:
        """旧配置里的 core-bank 已退役：按未安装处理并回落到引擎，不静默改写配置。"""
        services.set_active(CAP, LEGACY)
        info = services.resolve(CAP)
        self.assertEqual(BANK, info["plugin_id"])
        self.assertEqual(LEGACY, info["requested_id"])
        self.assertIn("未安装", info["fallback_reason"])

    def test_08c_legacy_config_without_engine_still_reports_uninstalled(self) -> None:
        """引擎没装时旧配置不能被静默改写，回退原因要说得出口。"""
        services.set_active(CAP, LEGACY)
        shutil.rmtree(self.plugins_dir / BANK)
        with mock.patch.object(services, "_services", {}),                 mock.patch.object(services, "_order", []):
            info = services.resolve(CAP)
        self.assertEqual("", info["plugin_id"])
        self.assertFalse(info["installed"])
        self.assertIn("未安装", info["fallback_reason"])


class ProviderChannelTest(unittest.TestCase):
    def test_09_shared_and_per_tab_channels_are_split(self) -> None:
        """跨页签共享的通道走 provider；题篮与浏览类按页签自身 id 走，天然多库并存。"""
        import sys

        from tests import bank_v2_support

        backend = bank_v2_support._load_backend(BANK)
        routes = sys.modules[backend.__name__ + ".compat_routes"]
        self.assertIn("bank.get", routes.SHARED_METHODS)
        self.assertIn("bank.create", routes.SHARED_METHODS)
        self.assertIn("bank.list", routes.PER_TAB_METHODS)
        self.assertIn("basket.add", routes.PER_TAB_METHODS)
        # 题库视图退役后，浏览型兼容命令不再出现在 provider 回报里
        self.assertNotIn("bank.active_list", routes.SHARED_METHODS)
        self.assertNotIn("bank.active_stats", routes.SHARED_METHODS)
        self.assertFalse(set(routes.SHARED_METHODS) & set(routes.PER_TAB_METHODS),
                         "一个方法不能既走 provider 又走页签自身 id")

    def test_10_host_relay_uses_the_resolved_provider(self) -> None:
        source = stage_source()
        self.assertIn("fetchJson(\"/api/bank/provider\")", source, "宿主没向底座取 provider")
        self.assertIn("function bankProviderBase()", source)
        self.assertIn("var sharedBase = bankProviderBase();", source)
        # 取不到配置时由底座回报缺失，宿主不内置官方 id 兜底
        self.assertNotIn("BANK_PROVIDER_DEFAULT", source)

    def test_11_switching_provider_requires_a_write_token(self) -> None:
        import sys

        from jzo_plugin_sdk import require_write_token

        from tests import bank_v2_support

        backend = bank_v2_support._load_backend(BANK)
        routes = sys.modules[backend.__name__ + ".compat_routes"]

        def route_for(path: str, method: str):
            for item in routes.router.routes:
                if item.path == path and method in (item.methods or set()):
                    return item
            return None

        read = route_for("/api/bank/provider", "GET")
        write = route_for("/api/bank/provider", "POST")
        candidates = route_for("/api/bank/provider/candidates", "GET")
        self.assertIsNotNone(read)
        self.assertIsNotNone(write)
        self.assertIsNotNone(candidates)

        def guards(route) -> list:
            return [dep.call for dep in route.dependant.dependencies if hasattr(dep, "call")]

        self.assertIn(require_write_token, guards(write),
                      "切换活跃题库是修改类操作，必须鉴权")
        self.assertNotIn(require_write_token, guards(read), "只读当前 provider 不该要令牌")
        self.assertNotIn(require_write_token, guards(candidates), "只读候选清单不该要令牌")

    def test_12_missing_bank_is_404_not_400(self) -> None:
        """`BankNotFound` 是 `BankError` 的子类：except 写反序就永远回 400。"""
        import sys
        
        from fastapi import HTTPException

        from jzo_plugin_sdk.errors import BankError, BankNotFound
        from tests import bank_v2_support

        backend = bank_v2_support._load_backend(BANK)
        routes = sys.modules[backend.__name__ + ".compat_routes"]
        compat_api = sys.modules[backend.__name__ + ".bank_engine.compat_api"]

        with mock.patch.object(compat_api, "textbooks",
                               side_effect=BankNotFound("没有这座库")):
            with self.assertRaises(HTTPException) as caught:
                routes.bank_textbooks()
        self.assertEqual(caught.exception.status_code, 404, "缺库要 404，不许被打成 400")

        with mock.patch.object(compat_api, "textbooks", side_effect=BankError("库是坏的")):
            with self.assertRaises(HTTPException) as caught:
                routes.bank_textbooks()
        self.assertEqual(caught.exception.status_code, 400, "其余库错误仍按 400 回")


if __name__ == "__main__":
    unittest.main()
