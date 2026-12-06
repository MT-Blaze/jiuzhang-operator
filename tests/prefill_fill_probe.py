"""真机探针：字典慢 3 秒时，批次卡片「补全中」状态与面板自动回填。

隔离数据目录 + 独立端口 + 插件源码副本（副本里的字典读取注入 3 秒延迟），
不进本机 data/、不出网。只验证前端两件事（2026-12-06 预填事故）：
1. 降级批次在列表与面板上都有「还在补」的状态，不是空白；
2. 后台补写完，不刷新页面，列表与面板都自动变成补好的值。

运行：.venv\\Scripts\\python.exe -X utf8 tests\\prefill_fill_probe.py
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
EDITOR_ID = "org.jiuzhang.editor"
BANK_ID = "org.jiuzhang.bank-engine"
TOKEN = "prefill-probe-token"
CANVAS = "#wsPanel_plugin_org_jiuzhang_editor .ws-plugin-frame"
PANEL = "#wsContextSlot .ws-context-frame"
NAMES = [
    "大庆铁人中学2024-2025学年高一下学期期中考试数学.pdf",
    "哈三中2024-2025学年高三上学期期末考试数学.pdf",
    "大庆实验中学2024-2025学年高三第一次模拟考试数学.pdf",
    "大庆市大庆中学2024年6月月考高二数学.pdf",
    "哈尔滨市第三中学2023-2024学年高三上学期期中考试数学.pdf",
]
SLOW_PATCH = '''

# ---- 真机探针注入：字典读取固定慢 3 秒，让「降级 -> 补写」在界面上看得见 ----
_PROBE_REAL_FETCH = _fetch_dicts


def _fetch_dicts():  # noqa: F811 - 探针只改副本，不动仓库源码
    time.sleep(10.0)
    return _PROBE_REAL_FETCH()
'''


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http_json(url: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            return response.status, json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8")
        error.close()
        try:
            return error.code, json.loads(body or "{}")
        except ValueError:
            return error.code, {"raw": body}


def http_post(url: str, payload: dict) -> tuple[int, dict]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json", "X-JZO-Token": TOKEN})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8")
        error.close()
        try:
            return error.code, json.loads(raw or "{}")
        except ValueError:
            return error.code, {"raw": raw}


def wait_health(base: str, process: subprocess.Popen, log: Path) -> None:
    deadline = time.time() + 40
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError("服务提前退出：\n" + log.read_text(encoding="utf-8", errors="replace")[-3000:])
        try:
            with urllib.request.urlopen(base + "/healthz", timeout=0.5) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.1)
    raise RuntimeError("服务未在 40 秒内就绪")


def cards(base: str) -> list[dict]:
    _status, data = http_json(base + "/api/pending/batches")
    found = data.get("batches")
    return found if isinstance(found, list) else []


def summarize(card: dict) -> dict:
    meta = card.get("meta") or {}
    block = meta.get("autofill") or {}
    return {
        "batch_id": card.get("batch_id"),
        "source_name": card.get("source_name"),
        "degraded": block.get("degraded"),
        "region": meta.get("region"),
        "region_id": meta.get("region_id"),
        "schools": meta.get("schools"),
        "school_ids": meta.get("school_ids"),
        "exam_level": meta.get("exam_level"),
        "exam_level_id": meta.get("exam_level_id"),
    }


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    tag = time.strftime("%Y%m%d-%H%M%S")
    work = ROOT / ".system_generated" / "prefill_fill" / tag
    if work.exists():
        shutil.rmtree(work)
    data_dir = work / "data"
    plugins_dir = work / "plugins"
    shots = work / "shots"
    pw_temp = work / "tmp"
    for folder in (data_dir, plugins_dir, shots, pw_temp):
        folder.mkdir(parents=True)
    # Playwright/Chromium 的 mkdtemp 走 TEMP：指到工作区里，别去碰被策略挡住的用户临时目录。
    os.environ["TEMP"] = str(pw_temp)
    os.environ["TMP"] = str(pw_temp)
    tempfile.tempdir = str(pw_temp)
    for plugin_id in (EDITOR_ID, BANK_ID):
        shutil.copytree(PLUGIN_SOURCE_DIR / plugin_id, plugins_dir / plugin_id)
    store = plugins_dir / EDITOR_ID / "backend" / "pending" / "meta" / "autofill_store.py"
    store.write_text(store.read_text(encoding="utf-8") + SLOW_PATCH, encoding="utf-8")

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["JZO_DATA_DIR"] = str(data_dir)
    env["JZO_PLUGINS_DIR"] = str(plugins_dir)
    env["JZO_LOCAL_TOKEN"] = TOKEN
    env["JZO_RESTART_DISABLED"] = "1"
    log = work / "server.log"
    handle = log.open("w", encoding="utf-8", errors="replace")
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning", "--no-server-header"],
        cwd=str(ROOT), env=env, stdout=handle, stderr=subprocess.STDOUT, text=True)

    result: dict = {"tag": tag, "base": base, "checks": [], "cards": {},
                    "console_errors": [], "page_errors": []}

    def check(name: str, ok: bool, detail=None) -> None:
        result["checks"].append({"name": name, "ok": bool(ok), "detail": detail})
        print(("PASS " if ok else "FAIL ") + name + ("" if detail is None else " | " + json.dumps(detail, ensure_ascii=False)))

    try:
        wait_health(base, process, log)
        doc = {
            "type": "solution", "difficulty": "L2",
            "stem": "第 1 题：已知 $x+1=2$，求 $x$。",
            "answer": {"kind": "text", "content": "$x=1$"},
        }
        for name in NAMES:
            status, body = http_post(base + "/api/pending/batches", {
                "questions": [{"question": doc}], "source_name": name,
                "origin": "editor.prefill_probe"})
            check("建批次 " + name, status == 201 and bool(body.get("batch_id")), status)

        immediate = cards(base)
        result["cards"]["immediate"] = [summarize(card) for card in immediate[:5]]
        check("5 份刚建好时全部处于降级（字典还没到）",
              all((card.get("meta") or {}).get("autofill", {}).get("degraded")
                  for card in immediate[:5]), result["cards"]["immediate"])
        check("降级时参考地区 / 考试层级确实空着（复现用户现象）",
              all(not (card.get("meta") or {}).get("region_id")
                  and not (card.get("meta") or {}).get("exam_level_id")
                  for card in immediate[:5]), result["cards"]["immediate"])

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("console", lambda message: result["console_errors"].append(message.text)
                    if message.type in {"error", "warning"} else None)
            page.on("pageerror", lambda error: result["page_errors"].append(str(error)))
            page.goto(base + "/workspace", wait_until="networkidle")
            item = page.locator(".ws-plugin-item", has_text="录题工作台").first
            expect(item).to_be_visible(timeout=10000)
            item.click()
            canvas = page.frame_locator(CANVAS)
            panel = page.frame_locator(PANEL)
            expect(canvas.locator("#edRoot")).to_be_visible(timeout=20000)
            expect(panel.locator("#epRoot")).to_be_visible(timeout=20000)

            fill = canvas.locator(".ed-batch-fill")
            expect(fill.first).to_be_visible(timeout=10000)
            check("列表卡片出现「元数据补全中」状态", fill.count() == 5, fill.count())
            shot_list = shots / "list-degraded.png"
            page.screenshot(path=str(shot_list))

            row = canvas.locator(".ed-batch-row", has_text="大庆铁人中学").first
            expect(row).to_be_visible(timeout=10000)
            row.click()
            note = panel.locator("#epMetaFillNote")
            expect(note).to_be_visible(timeout=10000)
            check("面板出现「补全中」提示", "补全中" in (note.text_content() or ""),
                  note.text_content())
            empty_region = panel.locator("#epMetaRegion").input_value()
            empty_level = panel.locator("#epMetaExamLevel").input_value()
            check("面板此刻确实没值（同一现象）", not empty_region and not empty_level,
                  {"region": empty_region, "exam_level": empty_level})
            page.screenshot(path=str(shots / "panel-degraded.png"))

            expect(note).to_be_hidden(timeout=25000)
            expect(panel.locator("#epMetaRegion")).to_have_value("黑龙江", timeout=25000)
            expect(panel.locator("#epMetaRegionCity")).to_have_value("大庆", timeout=25000)
            expect(panel.locator("#epMetaBody")).to_have_value("铁人中学", timeout=25000)
            expect(panel.locator("#epMetaExamLevel")).to_have_value("学校统考", timeout=25000)
            check("后台补完后面板自动回填地区 / 学校 / 层级（未刷新页面）", True,
                  {"province": panel.locator("#epMetaRegion").input_value(),
                   "city": panel.locator("#epMetaRegionCity").input_value(),
                   "school": panel.locator("#epMetaBody").input_value(),
                   "exam_level": panel.locator("#epMetaExamLevel").input_value()})
            page.screenshot(path=str(shots / "panel-filled.png"))

            expect(canvas.locator(".ed-batch-fill")).to_have_count(0, timeout=25000)
            check("列表卡片的「补全中」状态自动消失", True)
            page.screenshot(path=str(shots / "list-filled.png"))

            final = cards(base)
            result["cards"]["final"] = [summarize(card) for card in final[:5]]
            check("5 份最终全部 degraded=false 且地区 / 学校 / 层级都有值",
                  all(not (card.get("meta") or {}).get("autofill", {}).get("degraded")
                      and (card.get("meta") or {}).get("region_id")
                      and (card.get("meta") or {}).get("schools")
                      and (card.get("meta") or {}).get("exam_level_id")
                      for card in final[:5]), result["cards"]["final"])
            browser.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        handle.close()

    result["ok"] = all(check["ok"] for check in result["checks"])
    (work / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    print("RESULT", json.dumps({"ok": result["ok"], "checks": result["checks"],
                                "cards": result["cards"],
                                "page_errors": result["page_errors"]},
                               ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
