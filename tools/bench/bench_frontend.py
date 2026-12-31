# -*- coding: utf-8 -*-
"""宿主前端加载/交互基准（隔离服务 + 真实 Chromium + 原始 HTTP 对照）。

用法：
    .venv/Scripts/python.exe tools/bench/bench_frontend.py --root <仓库根> [--plugins 1]

只写临时 JZO_DATA_DIR/JZO_PLUGINS_DIR，不碰本机 data/ 与 65496 端口。
报告冷/热两档：冷＝全新浏览器上下文；热＝同页刷新（可命中内容哈希缓存）。
外部依赖（浏览器启动、插件 iframe 内脚本、磁盘首次读）单列，不计入宿主净耗时。
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT_DEFAULT = Path(__file__).resolve().parents[2]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * p))))
    return ordered[idx]


def wait_health(origin: str, proc: subprocess.Popen, timeout: float = 30.0,
                log_path: Path | None = None) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            out = ""
            if log_path and log_path.exists():
                out = log_path.read_text(encoding="utf-8", errors="replace")
            elif proc.stdout:
                out = proc.stdout.read()
            raise SystemExit("服务提前退出：\n" + out[-2000:])
        try:
            with urllib.request.urlopen(origin + "/healthz", timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.1)
    raise SystemExit("服务未在 30 秒内就绪")


def prepare_plugins(root: Path, target: Path, count: int) -> None:
    src = root / "examples" / "template-plugin"
    target.mkdir(parents=True, exist_ok=True)
    for index in range(count):
        plugin_id = "org.example.template" if index == 0 else "org.example.bench%02d" % index
        name = "插件开发模板" if index == 0 else "基准插件 %02d" % index
        dest = target / plugin_id
        shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__"))
        if index:
            manifest = dest / "plugin.toml"
            text = manifest.read_text(encoding="utf-8")
            text = text.replace('id = "org.example.template"', 'id = "%s"' % plugin_id)
            text = text.replace('name = "插件开发模板"', 'name = "%s"' % name)
            manifest.write_text(text, encoding="utf-8")
            for path in dest.glob("dist/*.js"):
                body = path.read_text(encoding="utf-8")
                if "org.example.template" in body:
                    path.write_text(body.replace("org.example.template", plugin_id), encoding="utf-8")


def http_bench(origin: str, html: str) -> dict:
    refs = sorted(set(re.findall(r'["\'](/static/(?!vendor/)[^"\']+\.(?:js|css)\?v=[^"\']+)["\']', html)))
    if not refs:
        refs = sorted(set(re.findall(r'["\'](/static/js/[^"\']+\.js[^"\']*)["\']', html)))
    host = origin.split("//", 1)[1]

    def fetch(path: str, etag: str = "") -> tuple[int, int, str, str, float]:
        conn = http.client.HTTPConnection(host, timeout=15)
        headers = {"Accept": "*/*"}
        if etag:
            headers["If-None-Match"] = etag
        started = time.perf_counter()
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        body = resp.read()
        elapsed = (time.perf_counter() - started) * 1000
        tag = resp.getheader("ETag") or ""
        cache = resp.getheader("Cache-Control") or ""
        conn.close()
        return resp.status, len(body), tag, cache, elapsed

    cold_ms, warm_ms, cond_ms = [], [], []
    cold_bytes = warm_bytes = cond_bytes = 0
    etags: dict[str, str] = {}
    immutable = 0
    statuses: dict[int, int] = {}
    for ref in refs:
        status, size, tag, cache, ms = fetch(ref)
        cold_ms.append(ms)
        cold_bytes += size
        statuses[status] = statuses.get(status, 0) + 1
        if tag:
            etags[ref] = tag
        if "immutable" in cache:
            immutable += 1
    for ref in refs:
        status, size, _, _, ms = fetch(ref)
        warm_ms.append(ms)
        warm_bytes += size
    for ref in refs:
        bare = ref.split("?", 1)[0]
        status, size, _, _, ms = fetch(bare, etags.get(ref, ""))
        cond_ms.append(ms)
        cond_bytes += size
        statuses[status] = statuses.get(status, 0) + 1
    return {
        "refs": len(refs),
        "immutable_headers": immutable,
        "cold_bytes": cold_bytes,
        "warm_bytes": warm_bytes,
        "cond_bytes": cond_bytes,
        "cold_p50": pct(cold_ms, 0.5), "cold_p95": pct(cold_ms, 0.95),
        "warm_p50": pct(warm_ms, 0.5), "warm_p95": pct(warm_ms, 0.95),
        "cond_p50": pct(cond_ms, 0.5), "cond_p95": pct(cond_ms, 0.95),
        "statuses": {str(k): v for k, v in statuses.items()},
    }


def api_etag_bench(origin: str) -> dict:
    host = origin.split("//", 1)[1]
    conn = http.client.HTTPConnection(host, timeout=30)
    t0 = time.perf_counter()
    conn.request("GET", "/api/plugins")
    first = conn.getresponse()
    body = first.read()
    first_ms = (time.perf_counter() - t0) * 1000
    etag = first.getheader("ETag") or ""
    t1 = time.perf_counter()
    conn.request("GET", "/api/plugins", headers={"If-None-Match": etag})
    second = conn.getresponse()
    body2 = second.read()
    second_ms = (time.perf_counter() - t1) * 1000
    conn.close()
    return {"first_ms": first_ms, "first_bytes": len(body), "etag": bool(etag),
            "second_status": second.status, "second_ms": second_ms, "second_bytes": len(body2)}


def browser_bench(origin: str, runs: int, server_log: Path) -> dict:
    from playwright.sync_api import sync_playwright

    def static_requests() -> int:
        try:
            return server_log.read_text(encoding="utf-8", errors="replace").count("GET /static/")
        except OSError:
            return 0

    result: dict = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        def attach(context, page=None):
            page = page or context.new_page()
            errors: list[str] = []
            responses: list[tuple[str, int, int]] = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("response", lambda r: responses.append(
                (r.url, r.status, int(r.headers.get("content-length") or 0))))
            cdp = context.new_cdp_session(page)
            cdp.send("Network.enable")
            stats = {"requests": 0, "network_requests": 0, "network_bytes": 0}
            pids: dict[str, int] = {}
            cdp.on("Network.requestWillBeSent", lambda e: (
                stats.__setitem__("requests", stats["requests"] + 1),
                pids.__setitem__(e.get("requestId", ""), 1)))
            cdp.on("Network.loadingFinished", lambda e: (
                stats.__setitem__("network_requests",
                                  stats["network_requests"] + (1 if e.get("encodedDataLength") else 0)),
                stats.__setitem__("network_bytes",
                                  stats["network_bytes"] + int(e.get("encodedDataLength") or 0))))
            return page, errors, stats, responses

        def wait_ready(page) -> float:
            started = time.perf_counter()
            page.wait_for_function(
                "() => window.JzoWorkspace && document.querySelectorAll('#wsPluginList .ws-plugin-row').length > 0",
                timeout=30000)
            return (time.perf_counter() - started) * 1000

        def nav_timing(page) -> dict:
            return page.evaluate("""() => {
              const nav = performance.getEntriesByType('navigation')[0] || {};
              const res = performance.getEntriesByType('resource').filter(r => r.name.includes('/static/'));
              return {dcl: nav.domContentLoadedEventEnd || 0, load: nav.loadEventEnd || 0,
                      ttfb: nav.responseStart || 0, res_count: res.length,
                      res_transfer: res.reduce((a, b) => a + (b.transferSize || 0), 0),
                      res_encoded: res.reduce((a, b) => a + (b.encodedBodySize || 0), 0)};
            }""")

        cold_wall, warm_wall, cold_res, warm_res = [], [], [], []
        cold_stats = warm_stats = {}
        cold_static = warm_static = 0
        for _ in range(runs):
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page, _errors, stats, _resp = attach(context)
            before = static_requests()
            started = time.perf_counter()
            page.goto(origin + "/", wait_until="domcontentloaded")
            wait_ready(page)
            cold_wall.append((time.perf_counter() - started) * 1000)
            cold_res.append(nav_timing(page))
            cold_stats = dict(stats)
            page.wait_for_timeout(120)
            cold_static = static_requests() - before
            # 热路径 = 同页再次导航（浏览器可命中内容哈希缓存）
            stats.update({"requests": 0, "network_requests": 0, "network_bytes": 0})
            before = static_requests()
            page.evaluate("() => performance.clearResourceTimings()")
            started = time.perf_counter()
            page.goto(origin + "/", wait_until="domcontentloaded")
            wait_ready(page)
            warm_wall.append((time.perf_counter() - started) * 1000)
            warm_res.append(nav_timing(page))
            page.wait_for_timeout(120)
            warm_static = static_requests() - before
            warm_stats = dict(stats)
            # 普通刷新（F5）会逐条重验证；当前策略应回 304 空体
            stats.update({"requests": 0, "network_requests": 0, "network_bytes": 0})
            before = static_requests()
            started = time.perf_counter()
            page.reload(wait_until="domcontentloaded")
            wait_ready(page)
            reload_ms = (time.perf_counter() - started) * 1000
            page.wait_for_timeout(120)
            reload_static = static_requests() - before
            context.close()
        result["cold_ready_p50"] = pct(cold_wall, 0.5)
        result["cold_ready_p95"] = pct(cold_wall, 0.95)
        result["cold_nav"] = cold_res[-1]
        result["cold_net"] = cold_stats
        result["cold_static_server_requests"] = cold_static
        result["warm_ready_p50"] = pct(warm_wall, 0.5)
        result["warm_ready_p95"] = pct(warm_wall, 0.95)
        result["warm_nav"] = warm_res[-1]
        result["warm_net"] = warm_stats
        result["warm_static_server_requests"] = warm_static
        result["reload_ready_ms"] = reload_ms
        result["reload_static_server_requests"] = reload_static

        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page, errors, _stats, responses = attach(context)
        page.goto(origin + "/", wait_until="domcontentloaded")
        wait_ready(page)
        terminal = page.locator("#wsDockTabTerminal")
        if terminal.count():
            terminal.click()
        responses.clear()
        row = page.locator('#wsPluginList .ws-plugin-row[data-key="plugin:org.example.template"]')
        if row.count() == 0:
            row = page.locator("#wsPluginList .ws-plugin-row").first
        row.locator("button.ws-plugin-item").click()
        started = time.perf_counter()
        page.wait_for_function(
            "() => window.JzoStage.tabs().some(t => t.kind === 'plugin' && t.state === 'live')",
            timeout=30000)
        result["tab_live_ms"] = (time.perf_counter() - started) * 1000
        try:
            page.wait_for_function(
                "() => window.JzoStage.tabs().some(t => t.kind === 'plugin' && t.ready === true)"
                " || ((document.getElementById('wsDockLog') || {}).textContent || '').includes('已挂载并就绪')",
                timeout=30000)
            result["tab_ready_ms"] = (time.perf_counter() - started) * 1000
        except Exception:
            result["tab_ready_ms"] = -1
        plugin_reqs = [r for r in responses if "/plugin-assets/" in r[0]]
        result["tab_requests"] = len(plugin_reqs)
        result["tab_request_bytes"] = sum(size for _, _, size in plugin_reqs)
        result["page_errors"] = errors[:5]
        context.close()
        browser.close()
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(ROOT_DEFAULT))
    parser.add_argument("--plugins", type=int, default=1)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--label", default="")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    base = root / ".system_generated" / "bench"
    base.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="fe-", dir=str(base)))
    for key in ("TEMP", "TMP"):
        os.environ[key] = str(tmp)
    port = free_port()
    origin = "http://127.0.0.1:%d" % port
    env = os.environ.copy()
    env.update({
        "JZO_DATA_DIR": str(tmp / "data"),
        "JZO_PLUGINS_DIR": str(tmp / "plugins"),
        "JZO_PLUGIN_SOURCE_DIR": str(tmp / "plugins"),
        "JZO_RESTART_DISABLED": "1",
        "JZO_LOCAL_TOKEN": "bench-token",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    })
    prepare_plugins(root, tmp / "plugins", args.plugins)
    server_log = tmp / "server.log"
    log_handle = open(server_log, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "info"],
        cwd=str(root), env=env, stdout=log_handle, stderr=subprocess.STDOUT, text=True,
    )
    try:
        wait_health(origin, proc, log_path=server_log)
        with urllib.request.urlopen(origin + "/", timeout=15) as resp:
            html = resp.read().decode("utf-8")
        report = {
            "label": args.label or str(root),
            "plugins": args.plugins,
            "html_bytes": len(html.encode("utf-8")),
            "static_http": http_bench(origin, html),
            "plugins_api": api_etag_bench(origin),
            "browser": browser_bench(origin, args.runs, server_log),
        }
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log_handle.close()
        shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
