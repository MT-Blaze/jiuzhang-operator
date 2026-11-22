"""五插件拔插件矩阵：任一插件缺席，底座与小店其余插件照常开门。

每个场景都把六支插件复制进临时目录（五支原有 + 题库字典），删掉一支再起真机：
/healthz 与 /api/plugins 必须 200；其余插件的入口页/核心只读口 200；
被拔插件的专属入口 404/503，绝不 500；全程只写临时 JZO_DATA_DIR。

另加一条静态守卫：底座运行时（app/、static/、jzo_plugin_sdk/ 与根 index.html）
不得再出现六支插件的 id；测试夹具、docs 与示例不在扫描范围。

运行：``.venv/Scripts/python.exe -m unittest tests.test_plugin_unplug_matrix``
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
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
PLUGIN_IDS = (
    "org.jiuzhang.bank-engine",
    "org.jiuzhang.editor",
    "org.jiuzhang.dashboard",
    "org.jiuzhang.handout",
    "org.jiuzhang.paper-gen",
    "org.jiuzhang.bank-console",
)
UNIQUE_PROBES = {
    "org.jiuzhang.bank-engine": "/api/bank/textbooks",
    "org.jiuzhang.editor": "/api/questions",
    "org.jiuzhang.bank-console": "/bank-console",
}
CORE_PROBES = {
    "org.jiuzhang.bank-engine": "/api/bank/textbooks",
    "org.jiuzhang.editor": "/api/questions",
    "org.jiuzhang.bank-console": "/bank-console",
}


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _status(url: str) -> int:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return int(response.status)
    except urllib.error.HTTPError as error:
        error.close()
        return int(error.code)


def _json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=5) as response:
        return __import__("json").loads(response.read().decode("utf-8"))


class BaseRuntimeHasNoPluginIdsTest(unittest.TestCase):
    @staticmethod
    def _runtime_sources():
        """与回单 rg 同口径：三个目录全量扫（跳过 .md 与二进制），外加根 index.html。"""
        yield ROOT / "index.html"
        for base in (ROOT / "app", ROOT / "static", ROOT / "jzo_plugin_sdk"):
            for path in base.rglob("*"):
                if not path.is_file() or path.suffix.lower() == ".md":
                    continue
                if "__pycache__" in path.parts:
                    continue
                yield path

    def test_no_official_plugin_id_in_runtime_sources(self) -> None:
        hits = []
        for path in self._runtime_sources():
            raw = path.read_bytes()
            if b"\x00" in raw:
                continue
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
            for plugin_id in PLUGIN_IDS:
                if plugin_id in text:
                    hits.append(f"{path.relative_to(ROOT).as_posix()} -> {plugin_id}")
        self.assertEqual([], hits, "底座运行时又写死了插件 id")

    def test_host_dict_console_is_gone(self) -> None:
        self.assertFalse((ROOT / "static" / "dict_console.html").exists())
        self.assertFalse((ROOT / "static" / "js" / "dict_console").exists())
        self.assertFalse(list((ROOT / "static" / "css").glob("dict_console*.css")))


class UnplugMatrixTest(unittest.TestCase):
    """逐支拔掉，看底座和其余插件是否照常。"""

    def _prepare(self, base: Path, removed: str) -> Path:
        plugins = base / "plugins"
        plugins.mkdir(parents=True)
        for plugin_id in PLUGIN_IDS:
            if plugin_id == removed:
                continue
            shutil.copytree(
                PLUGIN_SOURCE_DIR / plugin_id,
                plugins / plugin_id,
                ignore=shutil.ignore_patterns("__pycache__", "dev", "models", "*.pyc"),
            )
        return plugins

    def _run(self, removed: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            data = base / "data"
            data.mkdir()
            plugins = self._prepare(base, removed)
            port = _free_port()
            env = os.environ.copy()
            env["JZO_DATA_DIR"] = str(data)
            env["JZO_PLUGINS_DIR"] = str(plugins)
            env["JZO_LOCAL_TOKEN"] = "unplug-matrix-token"
            process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app",
                 "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
                cwd=str(ROOT), env=env, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True,
            )
            try:
                origin = f"http://127.0.0.1:{port}"
                deadline = time.time() + 25
                while time.time() < deadline:
                    if process.poll() is not None:
                        output = process.stdout.read() if process.stdout else ""
                        self.fail(f"拔掉 {removed} 后底座提前退出：\n{output}")
                    try:
                        if _status(origin + "/healthz") == 200:
                            break
                    except (urllib.error.URLError, TimeoutError, ConnectionError):
                        time.sleep(0.1)
                else:
                    self.fail(f"拔掉 {removed} 后底座没有在 25 秒内就绪")

                self.assertEqual(200, _status(origin + "/healthz"))
                listing = _json(origin + "/api/plugins")
                installed = {item["id"]: item for item in listing.get("plugins", [])}
                self.assertNotIn(removed, installed, "被拔插件还出现在清单里")
                expected = [plugin_id for plugin_id in PLUGIN_IDS if plugin_id != removed]
                self.assertEqual(sorted(expected), sorted(installed))

                for plugin_id in expected:
                    probes = []
                    entry = str(installed[plugin_id].get("entry_url") or "")
                    if entry:
                        probes.append(entry)
                    if plugin_id in CORE_PROBES:
                        probes.append(CORE_PROBES[plugin_id])
                    for path in probes:
                        code = _status(origin + path)
                        self.assertEqual(200, code, f"拔掉 {removed} 后 {plugin_id} 的 {path} 应为 200")

                missing_probes = []
                if removed in UNIQUE_PROBES:
                    missing_probes.append(UNIQUE_PROBES[removed])
                if removed != "org.jiuzhang.bank-engine":
                    missing_probes.append(f"/plugin-assets/{removed}/dist/index.html")
                for path in missing_probes:
                    code = _status(origin + path)
                    self.assertIn(code, (404, 503),
                                  f"{removed} 已拔掉，{path} 不许 500")

                # 任何核心入口都不许 500（缺失只允许明确 404/503）
                for plugin_id in PLUGIN_IDS:
                    if plugin_id == removed or plugin_id not in CORE_PROBES:
                        continue
                    self.assertNotEqual(500, _status(origin + CORE_PROBES[plugin_id]))

                startup = _json(origin + "/api/startup")
                if removed == "org.jiuzhang.dashboard":
                    self.assertEqual("", startup.get("default_target"),
                                     "默认页插件被拔掉时不许再指回硬编码 id")
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                if process.stdout:
                    process.stdout.close()

    def test_each_plugin_can_be_removed_alone(self) -> None:
        for plugin_id in PLUGIN_IDS:
            with self.subTest(removed=plugin_id):
                self._run(plugin_id)


if __name__ == "__main__":
    unittest.main()
