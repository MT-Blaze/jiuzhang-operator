"""后端插件运行时的底座集成测试：装卷 → 挂路由与能力，不装卷 → 路由消失但底座照常起。

跑法：``.venv/Scripts/python.exe -m unittest tests.test_plugin_backend``
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ID = "org.jiuzhang.bank-engine"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _source_plugin_dir() -> Path:
    override = os.environ.get("JZO_PLUGIN_SOURCE_DIR", "").strip()
    base = Path(override) if override else ROOT.parent / "jiuzhang-plugins" / "src"
    return base / PLUGIN_ID


class _ServerCase(unittest.TestCase):
    plugin: bool = False
    corrupt_backend: bool = False

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.data_dir = root / "data"
        cls.plugins_dir = root / "plugins"
        cls.data_dir.mkdir(parents=True, exist_ok=True)
        cls.plugins_dir.mkdir(parents=True, exist_ok=True)
        if cls.plugin:
            source = _source_plugin_dir()
            if not source.is_dir():
                raise unittest.SkipTest(f"找不到插件源码：{source}")
            target = cls.plugins_dir / PLUGIN_ID
            shutil.copytree(
                source,
                target,
                ignore=shutil.ignore_patterns("__pycache__", "dev", "models", "*.pyc"),
            )
            if cls.corrupt_backend:
                with (target / "backend" / "__init__.py").open("a", encoding="utf-8") as handle:
                    handle.write("\nfrom app.core import config  # 故意的越界依赖\n")
        cls.port = _free_port()
        env = os.environ.copy()
        env["JZO_DATA_DIR"] = str(cls.data_dir)
        env["JZO_PLUGINS_DIR"] = str(cls.plugins_dir)
        env["JZO_LOCAL_TOKEN"] = "plugin-backend-test"
        cls.process = subprocess.Popen(
            [
                sys.executable, "-m", "uvicorn", "app.main:app",
                "--host", "127.0.0.1", "--port", str(cls.port), "--log-level", "warning",
            ],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        cls.base = f"http://127.0.0.1:{cls.port}"
        deadline = time.time() + 30
        while time.time() < deadline:
            if cls.process.poll() is not None:
                output = cls.process.stdout.read() if cls.process.stdout else ""
                raise RuntimeError("服务提前退出：\n" + output)
            try:
                with urllib.request.urlopen(cls.base + "/healthz", timeout=0.5) as response:
                    if response.status == 200:
                        return
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                time.sleep(0.1)
        raise RuntimeError("服务未在 30 秒内就绪")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.process.terminate()
        try:
            cls.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.process.kill()
        if cls.process.stdout is not None:
            cls.process.stdout.close()
        cls.tmp.cleanup()

    def _status(self, path: str) -> int:
        try:
            with urllib.request.urlopen(self.base + path, timeout=5) as response:
                return response.status
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
            return code


class PluginInstalledTest(_ServerCase):
    plugin = True

    def test_engine_routes_are_mounted(self) -> None:
        self.assertEqual(self._status("/api/bank/engine/status"), 200)
        self.assertEqual(self._status("/api/bank/engine/meta"), 200)

    def test_engine_db_lives_in_workspace_data(self) -> None:
        dbs = list(Path(self.data_dir).rglob("*.v2.db"))
        self.assertEqual([path.name for path in dbs], [f"{PLUGIN_ID}.v2.db"])


class PluginMissingTest(_ServerCase):
    plugin = False

    def test_base_starts_without_engine_routes(self) -> None:
        self.assertEqual(self._status("/healthz"), 200)
        self.assertEqual(self._status("/api/bank/engine/status"), 404)


class BrokenBackendTest(_ServerCase):
    plugin = True
    corrupt_backend = True

    def test_bad_backend_is_isolated(self) -> None:
        self.assertEqual(self._status("/healthz"), 200)
        self.assertEqual(self._status("/api/bank/engine/status"), 404)


if __name__ == "__main__":
    unittest.main()
