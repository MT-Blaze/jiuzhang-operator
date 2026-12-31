"""宿主侧性能优化契约：静态缓存哈希、插件发现缓存、插件清单 ETag、中继只读缓存。

覆盖 2026-12-24 精简/提速轮新增的四个宿主机制，全部走行为断言：
1. HTML 里的静态资源版本自动换成内容哈希，哈希匹配才 immutable（见 test_static_revalidate）；
2. 插件发现按「清单 mtime/size + 状态内容哈希」缓存，变了立刻重扫（本文件）；
3. GET /api/plugins 带 ETag，If-None-Match 命中回 304 空体（本文件）；
4. 中继只读 fetchJson 短窗缓存 + 并发 single-flight + 写后失效 + 易变口子不缓存（Node 实跑）。
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core import toml_io
from app.core.plugins import registry as plugins_core
from app.core.plugins import state as plugin_state

ROOT = Path(__file__).resolve().parents[1]
STAGE_HTTP = ROOT / "static" / "js" / "stage_http.js"


def _manifest(plugin_id: str, version: str = "1.0.0") -> dict:
    return {
        "schema_version": "1.0", "id": plugin_id, "name": plugin_id,
        "version": version, "api_version": "1.0", "kind": "renderer",
        "description": "缓存契约测试夹具", "license": "AGPL-3.0-only",
        "entry": {"frontend": "dist/index.html"},
        "slots": ["stage.center"], "capabilities": ["question.render"], "permissions": [],
    }


def _make_plugin(root: Path, plugin_id: str) -> Path:
    folder = root / plugin_id
    (folder / "dist").mkdir(parents=True, exist_ok=True)
    (folder / "LICENSE").write_text("AGPL-3.0-only (fixture)", encoding="utf-8")
    (folder / "dist" / "index.html").write_text("<!doctype html><title>p</title>", encoding="utf-8")
    toml_io.write(folder / "plugin.toml", _manifest(plugin_id))
    return folder


class DiscoveryCacheTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.plugins = self.base / "plugins"
        self.plugins.mkdir()
        self._env = mock.patch.dict(os.environ, {"JZO_PLUGINS_DIR": str(self.plugins)})
        self._state = mock.patch.object(
            plugin_state, "_state_path", lambda: self.base / "plugin_state.toml")
        self._env.start()
        self._state.start()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self._env.stop)
        self.addCleanup(self._state.stop)

    def test_01_repeat_discovery_reuses_cache(self) -> None:
        folder = _make_plugin(self.plugins, "org.example.cachea")
        with mock.patch.object(plugins_core, "validate_plugin",
                               wraps=plugins_core.validate_plugin) as spy:
            first = plugins_core.discover_plugins()
            self.assertEqual(spy.call_count, 1)
            second = plugins_core.discover_plugins()
            self.assertEqual(spy.call_count, 1, "清单没变不许重复校验")
            self.assertEqual(first["signature"], second["signature"])
        manifest = folder / "plugin.toml"
        bumped = manifest.stat().st_mtime + 1
        os.utime(manifest, (bumped, bumped))
        with mock.patch.object(plugins_core, "validate_plugin",
                               wraps=plugins_core.validate_plugin) as spy:
            third = plugins_core.discover_plugins()
            self.assertEqual(spy.call_count, 1, "清单变了必须重新校验")
            self.assertNotEqual(third["signature"], first["signature"])

    def test_02_state_change_invalidates_cache(self) -> None:
        _make_plugin(self.plugins, "org.example.cacheb")
        before = plugins_core.discover_plugins()
        plugin_state.set_enabled("org.example.cacheb", False)
        after = plugins_core.discover_plugins()
        self.assertNotEqual(before["signature"], after["signature"])
        self.assertFalse(after["plugins"][0]["enabled"])


class PluginsApiEtagTest(unittest.TestCase):
    @staticmethod
    def _request(headers: dict | None = None):
        from starlette.requests import Request

        raw = [(key.lower().encode("latin-1"), value.encode("latin-1"))
               for key, value in (headers or {}).items()]
        return Request({"type": "http", "method": "GET", "path": "/api/plugins",
                        "query_string": b"", "headers": raw})

    def test_01_etag_and_304(self) -> None:
        from app.api import plugins as plugin_api

        payload = {"protocol": "jzo-plugin/1", "plugins": [], "signature": "sig-1"}
        with mock.patch.object(plugin_api, "discover_plugins", return_value=payload):
            full = asyncio.run(plugin_api.list_plugins(self._request()))
            self.assertEqual(full.status_code, 200)
            etag = full.headers["etag"]
            self.assertTrue(etag)
            self.assertEqual(json.loads(full.body.decode("utf-8"))["signature"], "sig-1")
            cached = asyncio.run(plugin_api.list_plugins(
                self._request({"If-None-Match": etag})))
            self.assertEqual(cached.status_code, 304)
            self.assertEqual(cached.body, b"")
            changed = dict(payload, signature="sig-2")
            with mock.patch.object(plugin_api, "discover_plugins", return_value=changed):
                fresh = asyncio.run(plugin_api.list_plugins(
                    self._request({"If-None-Match": etag})))
            self.assertEqual(fresh.status_code, 200)
            self.assertNotEqual(fresh.headers["etag"], etag)


class RelayReadCacheTest(unittest.TestCase):
    """用 Node 真实加载 static/js/stage_http.js，验证缓存/合并/失效与等价性。"""

    def test_01_cache_singleflight_and_invalidation(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("本机没有 Node，跳过 JS 中继缓存行为测试")
        driver = r"""
const fs = require('fs'), vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');
let calls = [];
const sandbox = {
  console, setTimeout, clearTimeout, Promise, Date, Math, JSON, Object, Array,
  String, Number, Boolean, RegExp, Error, URLSearchParams, TextEncoder,
  AbortController, isFinite,
  fetch: (url, opts) => {
    const method = String((opts && opts.method) || 'GET').toUpperCase();
    calls.push(url + ' ' + method);
    const body = url === '/api/settings' ? { local_token: 'tok' } : { url, n: 1 };
    return Promise.resolve({ ok: true, status: 200, statusText: 'OK',
      headers: { get: () => null }, text: () => Promise.resolve(JSON.stringify(body)) });
  },
  JzoHttp: { failure: (o) => new Error(o.text || 'fail'), detail: () => '' },
};
sandbox.window = sandbox;
vm.createContext(sandbox);
vm.runInContext(code, sandbox);
const http = sandbox.JzoStageHttp.create({ RELAY_TIMEOUT_MS: 20000 });
const count = (prefix) => calls.filter((c) => c.startsWith(prefix)).length;
(async () => {
  const a = await http.fetchJson('/api/bank/paper/catalog');
  const b = await http.fetchJson('/api/bank/paper/catalog');
  const afterRepeat = count('/api/bank/paper/catalog');
  http.invalidateReadCache();
  calls = [];
  const many = await Promise.all([1, 2, 3, 4, 5, 6].map(() => http.fetchJson('/api/bank/paper/catalog')));
  const singleflight = count('/api/bank/paper/catalog');
  const same = many.every((r) => JSON.stringify(r) === JSON.stringify(many[0]));
  calls = [];
  await http.fetchJson('/api/settings');
  await http.fetchJson('/api/settings');
  const settingsCalls = count('/api/settings');
  http.invalidateReadCache();
  calls = [];
  await http.fetchJson('/api/bank/paper/catalog');
  const catalogBeforeWrite = count('/api/bank/paper/catalog');
  await http.withWriteToken('/api/bank/plugins/org.example.bank/questions/q_1', { method: 'PATCH', body: '{}' });
  const afterWrite = await http.fetchJson('/api/bank/paper/catalog');
  const catalogAfterWrite = count('/api/bank/paper/catalog') - catalogBeforeWrite;
  console.log(JSON.stringify({ equal: JSON.stringify(a) === JSON.stringify(b), afterRepeat,
    singleflight, same, settingsCalls, catalogAfterWrite, afterWriteUrl: afterWrite.url }));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        proc = subprocess.run([node, "-e", driver, str(STAGE_HTTP)],
                              capture_output=True, text=True, encoding="utf-8",
                              timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(data["equal"])
        self.assertEqual(data["afterRepeat"], 1, "同 URL 第二次读应命中缓存")
        self.assertEqual(data["singleflight"], 1, "并发同 URL 必须合并成一条请求")
        self.assertTrue(data["same"])
        self.assertEqual(data["settingsCalls"], 2, "一次性令牌口子绝不缓存")
        self.assertEqual(data["catalogAfterWrite"], 1, "写后缓存必须失效重新取")
        self.assertEqual(data["afterWriteUrl"], "/api/bank/paper/catalog")


if __name__ == "__main__":
    unittest.main()
