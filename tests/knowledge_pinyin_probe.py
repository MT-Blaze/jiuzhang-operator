# -*- coding: utf-8 -*-
"""知识点拼音首字母的真机探针（v24，2026-12-06）。

用法：.venv/Scripts/python.exe tests/knowledge_pinyin_probe.py [tag]

隔离：临时数据目录 + 独立端口 + 插件源码副本，不碰本机 data/。真浏览器路径：

1. 经引擎自己的写入口（模块下新建知识点）建 3 条：函数 / 函数奇偶性 / 函数单调性与最值；
2. 落库即带拼音：断言 dim_knowledge_points.initials / pinyin 三行逐条对上；
3. GET /api/bank/engine/knowledge-points?q=hs / q=hanshu / q=函数 都回这 3 条，
   且精确命中（函数）排第一位；
4. 录题画布题块的知识点格敲 hs，候选菜单出现这 3 条（DOM 断言 + 截图）。

产物：.system_generated/knowledge_pinyin/<tag>/probe.toml + shots/。
"""

from __future__ import annotations

import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core import toml_io, wire  # noqa: E402
from app.core.config import plugin_source_root  # noqa: E402

from playwright.sync_api import expect, sync_playwright  # noqa: E402

EDITOR_ID = "org.jiuzhang.editor"
BANK_ID = "org.jiuzhang.bank-engine"
TOKEN = "knowledge-pinyin-probe-token"
CANVAS = "#wsPanel_plugin_org_jiuzhang_editor .ws-plugin-frame"
PANEL = "#wsContextSlot .ws-context-frame"
SUBJECT_MATH = 2  # dict_subjects 的「数学」
POINTS = (
    ("函数", "hs", "hanshu"),
    ("函数奇偶性", "hsjox", "hanshujiouxing"),
    ("函数单调性与最值", "hsddxyzz", "hanshudandiaoxingyuzuizhi"),
)

DOC = {
    "schema_version": "2.0",
    "type": "single_choice",
    "stem": "探针用题：已知函数 $f(x)=x^2+1$，求其最小值（  ）",
    "options": [{"key": "A", "content": "$0$"}, {"key": "B", "content": "$1$"}],
    "answer": {"kind": "choice", "choice_keys": ["B"], "final": "B"},
    "solution": "解析：配方得 $f(x)=(x-1)^2+1$，最小值为 $1$。",
    "difficulty": "L1",
    "grade": "高一",
    "tags": ["二次函数"],
    "source": {"paper_title": "知识点拼音探针卷", "question_no": "1",
               "year": 2024, "exam_type": "一模"},
}


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_health(base: str, process: subprocess.Popen, log_path: Path) -> None:
    deadline = time.time() + 60
    while time.time() < deadline:
        if process.poll() is not None:
            output = (log_path.read_text(encoding="utf-8", errors="replace")
                      if log_path.exists() else "")
            raise RuntimeError("服务提前退出：\n" + output[:3000])
        try:
            with urllib.request.urlopen(base + "/healthz", timeout=0.5) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.1)
    raise RuntimeError("服务未在 60 秒内就绪")


def http_json(base: str, path: str, *, method: str = "GET", payload=None,
              token: bool = False) -> tuple[int, dict]:
    """本机 JSON 请求：写接口带一次性令牌，读接口不带。"""
    url = base + path
    data = None
    headers = {}
    if payload is not None:
        data = wire.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["X-JZO-Token"] = TOKEN
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read().decode("utf-8") or "{}"
            return response.status, wire.loads(raw)
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8")
        error.close()
        try:
            return error.code, wire.loads(raw or "{}")
        except wire.JSONDecodeError:
            return error.code, {"raw": raw}


def find_engine_db(data_dir: Path) -> Path | None:
    folder = data_dir / "banks"
    if not folder.is_dir():
        return None
    candidates = sorted(folder.glob("*.v2.db")) or sorted(folder.glob("*.db"))
    return candidates[0] if candidates else None


def stored_spellings(data_dir: Path) -> list[tuple[str, str, str]]:
    db = find_engine_db(data_dir)
    if db is None:
        return []
    con = sqlite3.connect(str(db), timeout=10.0)
    try:
        return [
            (str(row[0]), str(row[1]), str(row[2]))
            for row in con.execute(
                "SELECT name, initials, pinyin FROM dim_knowledge_points "
                "ORDER BY sort_order, id"
            ).fetchall()
        ]
    finally:
        con.close()


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    tag = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
    work = ROOT / ".system_generated" / "knowledge_pinyin" / tag
    if work.exists():
        shutil.rmtree(work)
    data_dir = work / "data"
    plugins_dir = work / "plugins"
    shots = work / "shots"
    scratch = work / "tmp"
    for folder in (data_dir, plugins_dir, shots, scratch):
        folder.mkdir(parents=True)
    os.environ["TEMP"] = str(scratch)
    os.environ["TMP"] = str(scratch)
    tempfile.tempdir = str(scratch)

    source = plugin_source_root() or (ROOT / "plugins")
    for plugin_id in (EDITOR_ID, BANK_ID):
        shutil.copytree(source / plugin_id, plugins_dir / plugin_id)

    port = free_port()
    base = "http://127.0.0.1:" + str(port)
    env = os.environ.copy()
    env["JZO_DATA_DIR"] = str(data_dir)
    env["JZO_PLUGINS_DIR"] = str(plugins_dir)
    env["JZO_LOCAL_TOKEN"] = TOKEN
    env["JZO_RESTART_DISABLED"] = "1"
    env["JZO_POOL_ADMIT_DISABLED"] = "1"
    for key in ("JZO_AI_API_KEY", "JZO_BAILIAN_API_KEY",
                "JZO_SILICONFLOW_API_KEY", "JZO_OLLAMA_API_KEY"):
        env[key] = ""
    log_path = work / "server.log"
    log_handle = log_path.open("w", encoding="utf-8", errors="replace")
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning", "--no-server-header"],
        cwd=str(ROOT), env=env, stdout=log_handle, stderr=subprocess.STDOUT, text=True,
    )

    checks: list[dict] = []
    result: dict = {"tag": tag, "base": base, "checks": checks, "metrics": {},
                    "shots": [], "console_errors": [], "page_errors": []}

    def check(name: str, ok: bool, detail=None) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    try:
        wait_health(base, process, log_path)

        # ---------- 1. 经真实写入口建 3 条知识点 ----------
        status, modules = http_json(
            base, "/api/bank/engine/linkage/modules?subject_id=%d" % SUBJECT_MATH)
        items = modules.get("items") or []
        module_id = int(items[0]["id"]) if items else 0
        check("引擎里有数学模块可挂知识点", status == 200 and module_id > 0,
              {"status": status, "module_id": module_id, "modules": len(items)})
        created = []
        for name, _, _ in POINTS:
            code, row = http_json(
                base, "/api/bank/engine/linkage/modules/%d/points" % module_id,
                method="POST", payload={"name": name}, token=True)
            created.append({"status": code, "name": name,
                            "point_id": row.get("id"), "code": row.get("code")})
        check("三条知识点经写入口建好", all(item["status"] == 200 for item in created)
              and len({item["point_id"] for item in created}) == 3, created)
        result["metrics"]["created"] = created

        # ---------- 2. 落库即带拼音 ----------
        stored = stored_spellings(data_dir)
        expected = [(name, initials, full) for name, initials, full in POINTS]
        result["metrics"]["stored"] = stored
        check("写入时就把 initials / pinyin 落库（hs / hanshu…）",
              stored == expected, {"stored": stored, "expected": expected})

        # ---------- 3. 接口检索：首字母 / 全拼 / 中文 ----------
        for keyword in ("hs", "hanshu", "函数"):
            quoted = urllib.parse.quote(keyword)
            code, payload = http_json(
                base, "/api/bank/engine/knowledge-points?q=%s&limit=20" % quoted)
            names = [item["name"] for item in payload.get("items") or []]
            check("GET /knowledge-points?q=%s 回这 3 条且函数排第一" % keyword,
                  code == 200 and names == [name for name, _, _ in POINTS],
                  {"status": code, "names": names, "total": payload.get("total")})
        code, payload = http_json(base, "/api/bank/engine/knowledge-points?q=hs&limit=20")
        first = (payload.get("items") or [{}])[0]
        check("候选行带 initials / pinyin（前端 initialsScore 的输入）",
              first.get("initials") == "hs" and first.get("pinyin") == "hanshu",
              {"initials": first.get("initials"), "pinyin": first.get("pinyin")})

        # ---------- 4. 录题画布题块：知识点格敲 hs ----------
        status, seeded = http_json(
            base, "/api/pending/batches",
            method="POST", payload={"questions": [{"question": DOC}],
                                    "origin": "probe.knowledge"}, token=True)
        batch_id = str(seeded.get("batch_id") or "")
        check("待审批次已种好", status == 201 and bool(batch_id),
              {"status": status, "batch": batch_id})

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("console", lambda message: result["console_errors"].append(message.text)
                    if message.type in {"error", "warning"} else None)
            page.on("pageerror", lambda error: result["page_errors"].append(str(error)))
            page.goto(base + "/workspace", wait_until="networkidle")
            item = page.locator(".ws-plugin-item", has_text="录题工作台").first
            expect(item).to_be_visible(timeout=20000)
            item.click()
            canvas = page.frame_locator(CANVAS)
            panel = page.frame_locator(PANEL)
            expect(canvas.locator("#edRoot")).to_be_visible(timeout=30000)
            expect(panel.locator("#epRoot")).to_be_visible(timeout=30000)
            row = canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id)
            expect(row).to_be_visible(timeout=30000)
            row.click()
            expect(canvas.locator("#edCols")).to_be_visible(timeout=30000)
            # 打开批次后画布还会补一次首帧重绘：等它稳下来再点知识点格，
            # 否则搜索框可能被重绘摘掉（探针第一轮就是这么假红的）。
            page.wait_for_timeout(2000)

            chips = canvas.locator(
                '.ed-q-meta[data-index="0"] .ed-q-meta-cell[data-field="knowledge"]'
                ' .ed-q-meta-chips')
            expect(chips).to_be_visible(timeout=20000)

            def open_search():
                """点空胶囊造搜索框；被重绘摘掉过就再点一次。"""
                for _ in range(3):
                    if chips.locator(".ed-q-meta-search").count():
                        return chips.locator(".ed-q-meta-search")
                    chips.locator(".ed-q-meta-ghost").click()
                    page.wait_for_timeout(250)
                return chips.locator(".ed-q-meta-search")

            def search_names(keyword: str) -> dict:
                box = open_search()
                expect(box).to_be_visible(timeout=10000)
                box.fill(keyword)
                page.wait_for_timeout(1600)
                names = [value.strip() for value in
                         canvas.locator("ul.ep-pick-menu:visible .ep-pick-name")
                         .all_inner_texts()]
                return {
                    "names": names,
                    "input": chips.locator(".ed-q-meta-search").count(),
                    "menu": canvas.locator("ul.ep-pick-menu").count(),
                }

            hs = search_names("hs")
            page.screenshot(path=str(shots / "hs-candidates.png"))
            result["shots"].append(str(shots / "hs-candidates.png"))
            check("知识点格敲 hs 出现 3 条候选（函数排第一）",
                  hs["names"] == [name for name, _, _ in POINTS], hs)

            full = search_names("hanshu")
            page.screenshot(path=str(shots / "hanshu-candidates.png"))
            result["shots"].append(str(shots / "hanshu-candidates.png"))
            check("知识点格敲 hanshu 也出现这 3 条",
                  full["names"] == [name for name, _, _ in POINTS], full)

            browse = search_names("函数")
            check("知识点格敲 函数 仍照旧出现这 3 条",
                  browse["names"] == [name for name, _, _ in POINTS], browse)
            browser.close()
    finally:
        try:
            log_handle.close()
        except OSError:
            pass
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
        result["passed"] = sum(1 for item in checks if item["ok"])
        result["total"] = len(checks)
        result["server_exit"] = process.returncode
        toml_io.write(work / "probe.toml", result)
        print("probe: %d/%d passed" % (result["passed"], result["total"]))
        for item in checks:
            print(("  [PASS] " if item["ok"] else "  [FAIL] ") + item["name"])
        print("artifacts:", work)

    return 0 if result["passed"] == result["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
