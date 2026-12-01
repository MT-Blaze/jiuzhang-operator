"""插件索引（plugins.json）契约：零写死远程源、坏条目只出局不判死整份清单。

运行：``.venv/Scripts/python.exe -m unittest tests.test_plugin_index``
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

from app.core import wire  # noqa: E402

import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core import toml_io  # noqa: E402
from app.core.plugins.index import catalog as plugin_index  # noqa: E402
from app.core.plugins.index import search as plugin_search  # noqa: E402

TOKEN = "index-test-token"

# 2026-12-01 主公裁决反转：输入框默认填官方索引（用户可改），拉取仍需用户点击。
DEFAULT_INDEX_URL = (
    "https://gh-proxy.com/https://raw.githubusercontent.com/MT-Blaze/"
    "jiuzhang-plugins/main/plugins.json"
)


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def good_entry(**overrides) -> dict:
    entry = {
        "id": "cn.example.card",
        "name": "示例题卡",
        "version": "1.0.0",
        "zip_url": "https://mirror.example.cn/plugins/cn.example.card-1.0.0.zip",
    }
    entry.update(overrides)
    return entry


class IndexParsingTest(unittest.TestCase):
    def test_shipped_example_index_is_valid_and_self_describing(self) -> None:
        """仓库自带的示例必须能被自己的解析器接受（防止规范与样例分叉）。"""
        payload = toml_io.load(ROOT / "examples" / "plugins-index.example.toml", {})
        parsed = plugin_index.parse_index(payload)
        self.assertEqual(parsed["rejected"], [])
        self.assertGreaterEqual(parsed["entry_count"], 1)
        for entry in parsed["entries"]:
            self.assertTrue(entry["zip_url"].startswith("https://"))

    def test_one_broken_entry_is_skipped_not_fatal(self) -> None:
        """单条写错只让它自己出局，并留下可读原因——不得把整份清单判死。"""
        payload = {
            "index_version": "1.0",
            "entries": [
                good_entry(),
                {"id": "not-a-domain", "name": "坏 id", "version": "1.0.0", "zip_url": "https://a.example.cn/x.zip"},
                {"id": "cn.example.two", "name": "缺 zip", "version": "1.0.0"},
                good_entry(id="cn.example.card", name="重复 id"),
                good_entry(id="cn.example.three", zip_url="ftp://a.example.cn/x.zip"),
            ],
        }
        parsed = plugin_index.parse_index(payload)
        self.assertEqual(parsed["entry_count"], 1)
        self.assertEqual(parsed["rejected_count"], 4)
        reasons = "；".join(item["reason"] for item in parsed["rejected"])
        self.assertIn("反向域名", reasons)
        self.assertIn("zip_url", reasons)
        self.assertIn("重复", reasons)
        self.assertIn("http(s)", reasons)

    def test_duplicate_ids_are_rejected(self) -> None:
        payload = {
            "index_version": "1.0",
            "entries": [good_entry(), good_entry()],
        }
        parsed = plugin_index.parse_index(payload)
        self.assertEqual(parsed["entry_count"], 1)
        self.assertEqual(len(parsed["rejected"]), 1)

    def test_wrong_index_version_and_shapes_are_refused(self) -> None:
        with self.assertRaises(plugin_index.IndexRejected):
            plugin_index.parse_index({"index_version": "2.0", "entries": []})
        with self.assertRaises(plugin_index.IndexRejected):
            plugin_index.parse_index({"index_version": "1.0"})
        with self.assertRaises(plugin_index.IndexRejected):
            plugin_index.parse_index([])

    def test_changelog_is_optional_text_and_never_kills_its_entry(self) -> None:
        """更新日志只供控制台展示：留空合法，超长或非文本只丢这一个字段。"""
        parsed = plugin_index.parse_index({
            "index_version": "1.0",
            "entries": [
                good_entry(changelog="新增预设难度\n修复草稿串区"),
                good_entry(id="cn.example.blank", changelog=""),
                good_entry(id="cn.example.big", changelog="x" * 3000),
                good_entry(id="cn.example.bad", changelog={"not": "text"}),
            ],
        })
        self.assertEqual(parsed["rejected"], [])
        by_id = {row["id"]: row for row in parsed["entries"]}
        self.assertEqual(by_id["cn.example.card"]["changelog"], "新增预设难度\n修复草稿串区")
        self.assertEqual(by_id["cn.example.blank"]["changelog"], "")
        self.assertEqual(by_id["cn.example.big"]["changelog"], "")
        self.assertEqual(by_id["cn.example.bad"]["changelog"], "")


class RetiredIndexTest(unittest.TestCase):
    def test_retired_view_plugin_is_never_listed(self) -> None:
        parsed = plugin_index.parse_index({
            "index_version": "1.0",
            "entries": [good_entry(id="org.jiuzhang.bank-ui", name="旧真题题库")],
        })
        self.assertEqual(parsed["entry_count"], 0)
        self.assertIn("已并入", parsed["rejected"][0]["reason"])

    def test_cache_round_trip_keeps_user_fetched_host_block(self) -> None:
        """缓存只存用户亲手拉回的那份清单，不补任何随包内容。"""
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "plugin_index_cache.toml"
            with mock.patch.object(plugin_search, "cache_path", return_value=path):
                plugin_search.save_index_cache({
                    "entries": [],
                    "host": {"version": "9.9.9", "zip_url": "https://example.invalid/host.zip"},
                })
                loaded = plugin_search.load_index_cache()
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["host"]["version"], "9.9.9")


class UrlGuardTest(unittest.TestCase):
    def test_only_plain_http_urls_without_credentials_are_accepted(self) -> None:
        self.assertEqual(
            plugin_index.validate_index_url("https://a.example.cn/plugins.json"),
            "https://a.example.cn/plugins.json",
        )
        for bad in ["", "   ", "file:///etc/passwd", "data:application/json,{}", "/plugins.json"]:
            with self.subTest(bad=bad):
                with self.assertRaises(plugin_index.IndexRejected):
                    plugin_index.validate_index_url(bad)
        with self.assertRaises(plugin_index.IndexRejected):
            plugin_index.validate_index_url("https://user:secret@a.example.cn/plugins.json")

    def test_describe_public_url_strips_path_and_query(self) -> None:
        self.assertEqual(
            plugin_index.describe_public_url("https://a.example.cn/dir/plugins.json?token=1"),
            "https://a.example.cn",
        )

    def test_fetch_never_accepts_local_protocols_before_touching_network(self) -> None:
        """file:// 必须在发起任何请求前被拒——否则一个地址就能读走本机任意文件。"""
        sample = ROOT / "examples" / "plugins-index.example.toml"
        with self.assertRaises(plugin_index.IndexRejected):
            plugin_index.fetch_index(sample.as_uri())


class PluginIndexApiTest(unittest.TestCase):
    """接口面：无令牌不放行、成功只回清单、失败只给可读原因。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.port = _free_port()
        env = os.environ.copy()
        env["JZO_DATA_DIR"] = cls.tmp.name
        env["JZO_LOCAL_TOKEN"] = TOKEN
        cls.process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(cls.port),
                "--log-level",
                "warning",
            ],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        cls.base = f"http://127.0.0.1:{cls.port}"

        deadline = time.time() + 20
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
        raise RuntimeError("服务未在 20 秒内就绪")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.process.terminate()
        try:
            cls.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.process.kill()
        cls.tmp.cleanup()

    def call(self, method: str, path: str, body: dict | None = None, token: str | None = None):
        data = wire.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("X-JZO-Token", token)
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return response.status, wire.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            with error:
                raw = error.read()
            try:
                return error.code, wire.loads(raw.decode("utf-8"))
            except wire.JSONDecodeError:
                return error.code, {"raw": raw.decode("utf-8", errors="replace")[:200]}

    def test_01_index_requires_write_token(self) -> None:
        status, _ = self.call("POST", "/api/plugins/index", {"url": self.base + "/plugins/index-example"})
        self.assertEqual(status, 401)

    def test_02_pull_shipped_example_index(self) -> None:
        """同源示例地址跑通整条链路：底座确实只按用户给的地址发一次只读 GET。"""
        status, body = self.call(
            "POST", "/api/plugins/index", {"url": self.base + "/plugins/index-example"}, token=TOKEN
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(body["entry_count"], 2)
        self.assertEqual(body["rejected_count"], 0)
        self.assertTrue(body["source_host"].startswith("http://127.0.0.1:"))
        self.assertIn("fetched_at", body)
        first = body["entries"][0]
        self.assertEqual(first["id"], "org.jiuzhang.classic-card")
        self.assertTrue(first["mirrors"])

    def test_03_rejects_non_http_scheme(self) -> None:
        sample = (ROOT / "examples" / "plugins-index.example.toml").as_posix()
        status, body = self.call("POST", "/api/plugins/index", {"url": "file:///" + sample.lstrip("/")}, token=TOKEN)
        self.assertEqual(status, 400)
        self.assertIn("http", str(body["detail"]))

    def test_04_unreachable_host_gives_readable_reason_not_500(self) -> None:
        status, body = self.call(
            "POST", "/api/plugins/index", {"url": "http://127.0.0.1:%d/plugins.json" % _free_port()}, token=TOKEN
        )
        self.assertEqual(status, 400, body)
        self.assertTrue(str(body.get("detail", "")).strip())

    def test_05_default_index_is_injected_once_by_shared_script(self) -> None:
        """默认值只经 JS 注入：两处 HTML 输入框不得写 value，地址全仓只许出现一处。"""
        for name in ("plugins.html", "settings.html"):
            html = (ROOT / "static" / name).read_text(encoding="utf-8")
            inputs = re.findall(r'<input[^>]*id="plIndexUrl"[^>]*>', html, re.S)
            self.assertEqual(len(inputs), 1, f"{name} 的索引输入框应当唯一")
            self.assertNotIn("value=", inputs[0], f"{name} 把默认值写进了 HTML")

        plugins_js = (ROOT / "static" / "js" / "plugins.js").read_text(encoding="utf-8")
        self.assertIn("DEFAULT_INDEX_URL", plugins_js)
        self.assertEqual(plugins_js.count(DEFAULT_INDEX_URL), 1,
                         "官方索引地址只许写在 DEFAULT_INDEX_URL 这一处 JS 常量里")
        self.assertRegex(plugins_js, r"urlInput\.value\s*=\s*DEFAULT_INDEX_URL",
                         "初始化时没有把官方索引注入输入框")

        runtime_files = list((ROOT / "app").rglob("*.py")) + list((ROOT / "static" / "js").glob("*.js"))
        runtime_files += [ROOT / "static" / "plugins.html", ROOT / "static" / "settings.html"]
        banned = ("gh-proxy", "ghfast", "jsdelivr", "MT-Blaze/jiuzhang-plugins")
        hits = []
        total_default = 0
        for path in runtime_files:
            text = path.read_text(encoding="utf-8", errors="replace")
            spans = []
            start = text.find(DEFAULT_INDEX_URL)
            while start != -1:
                spans.append((start, start + len(DEFAULT_INDEX_URL)))
                total_default += 1
                start = text.find(DEFAULT_INDEX_URL, start + 1)
            for word in banned:
                for match in re.finditer(re.escape(word), text):
                    # 只放行完整官方默认 URL 内的命中；其它镜像与路径一律仍算违规。
                    if any(begin <= match.start() and match.end() <= end for begin, end in spans):
                        continue
                    hits.append(f"{path.relative_to(ROOT)}: {word}")
        self.assertEqual(total_default, 1, "官方索引地址必须只在 plugins.js 出现一次")
        self.assertEqual(hits, [], "运行时代码里仍残留其它官方索引/镜像地址")


class SingleSourceFetchTest(unittest.TestCase):
    """只访问输入框里的那一个地址：默认值只是初值，点击前不出网、点击后不换源。"""

    def test_fetch_uses_exactly_the_given_url(self) -> None:
        payload = {"index_version": "1.0", "entries": [good_entry()]}
        custom = "https://my.school.example.cn/plugins.json"
        seen: list[str] = []

        def fake_fetch(target: str, timeout: float) -> dict:
            seen.append(target)
            return plugin_index.parse_index(payload)

        with mock.patch.object(plugin_index, "_fetch_once", side_effect=fake_fetch):
            index = plugin_index.fetch_index(custom)

        self.assertEqual(seen, [custom], "底座只该访问用户给的这一个地址")
        self.assertFalse(index["fallback_used"])
        self.assertEqual(index["source_url"], custom)
        self.assertEqual(index["entry_count"], 1)

    def test_failure_is_reported_without_trying_another_source(self) -> None:
        seen: list[str] = []

        def fake_fetch(target: str, timeout: float) -> dict:
            seen.append(target)
            raise plugin_index.IndexRejected("模拟断网")

        with mock.patch.object(plugin_index, "_fetch_once", side_effect=fake_fetch):
            with self.assertRaises(plugin_index.IndexRejected):
                plugin_index.fetch_index("https://only.example.cn/plugins.json")
        self.assertEqual(seen, ["https://only.example.cn/plugins.json"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
