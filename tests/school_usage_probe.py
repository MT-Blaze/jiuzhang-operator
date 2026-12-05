# -*- coding: utf-8 -*-
"""学校频次 + 「新建学校」浮层的真机探针（2026-12-05 第二轮口径）。

用法：.venv/Scripts/python.exe tests/school_usage_probe.py [tag]

隔离：临时数据目录 + 独立端口 + 插件源码副本，不碰本机 data/。流程走真实浏览器：
1. 打开录题工作台，点进唯一的待审批次；
2. 学校框输入字典里没有的全称，回车：新口径**不自动建档**，只提示去点【新建学校】；
3. 点【新建学校】→ 浮层按全称预填并认出「黑龙江 / 大庆」→ 提交：
   断言库里新增一行、界面选中、右下角「已入库」并截图；
4. 输入「哈三中」回车：断言直接选中哈尔滨市第三中学校、学校行数不变、频次 +1；
5. 预置一所占用简称的学校，在浮层里填同简称：断言浮层内报冲突、输入保留、学校行数不变。
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core import toml_io, wire  # noqa: E402
from app.core.config import plugin_source_root  # noqa: E402

from playwright.sync_api import expect, sync_playwright  # noqa: E402

EDITOR_ID = "org.jiuzhang.editor"
BANK_ID = "org.jiuzhang.bank-engine"
TOKEN = "school-usage-probe-token"
CANVAS = "#wsPanel_plugin_org_jiuzhang_editor .ws-plugin-frame"
PANEL = "#wsContextSlot .ws-context-frame"

NEW_SCHOOL = "大庆市九章探针中学校"
HASAN_FULL = "哈尔滨市第三中学校"
CONFLICT_FULL = "九章探针冲突乙学校"
CONFLICT_SHORT = "探针冲突简称"
CONFLICT_OWNER = "九章探针冲突甲学校"

DOC = {
    "schema_version": "2.0",
    "type": "single_choice",
    "stem": "探针用题：已知函数 $f(x)=x^2+1$，求其最小值（  ）",
    "options": [
        {"key": "A", "content": "$0$"},
        {"key": "B", "content": "$1$"},
    ],
    "answer": {"kind": "choice", "choice_keys": ["B"], "final": "B"},
    "solution": "解析：配方得 $f(x)=(x-1)^2+1$，最小值为 $1$。",
    "difficulty": "L1",
    "grade": "高一",
    "tags": ["二次函数"],
    "source": {"paper_title": "学校频次探针卷", "question_no": "1",
               "year": 2024, "exam_type": "一模"},
}


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_health(base: str, process: subprocess.Popen, log_path: Path) -> None:
    deadline = time.time() + 40
    while time.time() < deadline:
        if process.poll() is not None:
            output = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
            raise RuntimeError("服务提前退出：\n" + output[:3000])
        try:
            with urllib.request.urlopen(base + "/healthz", timeout=0.5) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.1)
    raise RuntimeError("服务未在 40 秒内就绪")


def http_post(url: str, payload: dict) -> tuple[int, dict]:
    body = wire.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json", "X-JZO-Token": TOKEN},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, wire.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8")
        error.close()
        try:
            return error.code, wire.loads(raw or "{}")
        except wire.JSONDecodeError:
            return error.code, {"raw": raw}


def db_scalar(data_dir: Path, sql: str, params: tuple = ()):
    con = sqlite3.connect(data_dir / "pending.db", timeout=10.0)
    try:
        return con.execute(sql, params).fetchone()
    finally:
        con.close()


def bank_region(data_dir: Path, full_name: str):
    found = sorted((data_dir / "banks").glob("*.db"))
    target = [path for path in found if path.name.endswith(".v2.db")] or found
    if not target:
        return None
    con = sqlite3.connect(target[0], timeout=10.0)
    try:
        row = con.execute(
            "SELECT s.code, r.name FROM dim_schools s"
            " LEFT JOIN dim_regions r ON r.id = s.region_id WHERE s.name = ?",
            (full_name,),
        ).fetchone()
        return row
    finally:
        con.close()


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    tag = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
    work = ROOT / ".system_generated" / "school_usage" / tag
    if work.exists():
        shutil.rmtree(work)
    data_dir = work / "data"
    plugins_dir = work / "plugins"
    shots = work / "shots"
    scratch = work / "tmp"
    for folder in (data_dir, plugins_dir, shots, scratch):
        folder.mkdir(parents=True)
    # 浏览器启动要在本机临时目录建 artifacts；AppData\Temp 在受控环境里可能被 ACL 挡住。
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
                    "shots": [], "console_errors": [], "page_errors": [],
                    "write_calls": []}

    def check(name: str, ok: bool, detail=None) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    try:
        wait_health(base, process, log_path)
        status, seeded = http_post(base + "/api/pending/batches",
                                   {"questions": [{"question": DOC}], "origin": "probe.school"})
        batch_id = str(seeded.get("batch_id") or "")
        check("待审批次已种好", status == 201 and bool(batch_id),
              {"status": status, "batch": batch_id})
        result["metrics"]["batch_id"] = batch_id

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("console", lambda message: result["console_errors"].append(message.text)
                    if message.type in {"error", "warning"} else None)
            page.on("pageerror", lambda error: result["page_errors"].append(str(error)))
            page.on("request", lambda request: result["write_calls"].append(
                request.post_data or "") if request.method == "POST"
                and request.url.endswith("/api/meta/schools") else None)
            page.goto(base + "/workspace", wait_until="networkidle")
            item = page.locator(".ws-plugin-item", has_text="录题工作台").first
            expect(item).to_be_visible(timeout=15000)
            item.click()
            canvas = page.frame_locator(CANVAS)
            expect(canvas.locator("#edRoot")).to_be_visible(timeout=20000)
            panel = page.frame_locator(PANEL)
            expect(panel.locator("#epRoot")).to_be_visible(timeout=20000)
            row = canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id)
            expect(row).to_be_visible(timeout=20000)
            row.click()
            expect(canvas.locator("#edCols")).to_be_visible(timeout=20000)
            body_input = panel.locator("#epMetaBody")
            full_input = panel.locator("#epMetaBodyFull")
            toast = panel.locator(".ep-school-toast")
            expect(body_input).to_be_visible(timeout=20000)

            def school_count() -> int:
                return int(db_scalar(data_dir, "SELECT COUNT(*) FROM schools")[0])

            # ---------- 1. 回车不再自动建档：只把人往【新建学校】上引 ----------
            before_count = school_count()
            body_input.click()
            body_input.fill(NEW_SCHOOL)
            expect(panel.locator("ul.ep-pick-menu:visible .ep-pick-empty")).to_be_visible(
                timeout=10000)
            body_input.press("Enter")
            expect(panel.locator("#epMetaBodyHint")).to_contain_text("新建学校", timeout=10000)
            check("回车不自动建档：学校行数不变、只提示去点【新建学校】",
                  school_count() == before_count,
                  {"before": before_count, "after": school_count(),
                   "hint": panel.locator("#epMetaBodyHint").inner_text()})

            # ---------- 2. 点【新建学校】→ 预填 / 认地区 → 提交 ----------
            panel.locator("#epBodySchoolNew").click()
            dialog = panel.locator(".ep-school-dialog")
            expect(dialog).to_be_visible(timeout=10000)
            name_input = dialog.locator('input[aria-label="学校全称（必填）"]')
            short_input = dialog.locator('input[aria-label="学校简称（选填）"]')
            province_input = dialog.locator('input[aria-label="省份（区划字典第一级）"]')
            city_input = dialog.locator('input[aria-label="市 / 县（区划字典第二级）"]')
            expect(name_input).to_have_value(NEW_SCHOOL, timeout=10000)
            expect(province_input).to_have_value("黑龙江", timeout=10000)
            expect(city_input).to_have_value("大庆", timeout=10000)
            check("浮层按全称预填，并认出「黑龙江 / 大庆」",
                  name_input.input_value() == NEW_SCHOOL
                  and province_input.input_value() == "黑龙江"
                  and city_input.input_value() == "大庆",
                  {"full": name_input.input_value(),
                   "province": province_input.input_value(),
                   "city": city_input.input_value()})
            page.screenshot(path=str(shots / "01-create-dialog.png"))
            result["shots"].append(str(shots / "01-create-dialog.png"))
            dialog.locator("button", has_text="新建并入库").click()
            expect(toast).to_have_attribute("data-show", "true", timeout=10000)
            expect(toast).to_have_text("已入库")
            page.screenshot(path=str(shots / "02-created-toast.png"))
            result["shots"].append(str(shots / "02-created-toast.png"))
            expect(dialog).to_be_hidden(timeout=10000)
            expect(full_input).to_have_value(NEW_SCHOOL, timeout=10000)
            created = db_scalar(
                data_dir, "SELECT id, short_name FROM schools WHERE full_name = ?", (NEW_SCHOOL,))
            check("字典里新增了这所学校", created is not None,
                  {"school": list(created) if created else None})
            code = str(created[0]) if created else ""
            stats = db_scalar(
                data_dir, "SELECT pick_count, last_used_at FROM school_pick_stats WHERE code = ?",
                (code,))
            check("新学校当场被记为选中 1 次，last_used_at 已写入",
                  stats is not None and int(stats[0]) == 1 and bool(stats[1]),
                  {"stats": list(stats) if stats else None})
            region_row = bank_region(data_dir, NEW_SCHOOL)
            check("引擎里这所学校落在「大庆」",
                  region_row is not None and str(region_row[1]) == "大庆",
                  {"region": list(region_row) if region_row else None})
            sent = []
            for raw in result["write_calls"]:
                try:
                    body = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if body.get("full_name") == NEW_SCHOOL:
                    sent.append(body)
            check("建档出站体带着地区文本「黑龙江大庆」",
                  bool(sent) and sent[0].get("region") == "黑龙江大庆",
                  {"bodies": sent})
            check("界面选中了新建的学校（全称回填）",
                  full_input.input_value() == NEW_SCHOOL,
                  {"full": full_input.input_value()})
            expect(toast).to_have_attribute("data-show", "false", timeout=6000)

            # ---------- 3. 能匹配到：回车只选中、不建档 ----------
            count_before_pick = school_count()
            panel.locator("#epBodySchoolChange").click()
            body_input.fill("哈三中")
            expect(panel.locator("ul.ep-pick-menu:visible .ep-pick-item").first).to_be_visible(
                timeout=10000)
            body_input.press("Enter")
            expect(full_input).to_have_value(HASAN_FULL, timeout=10000)
            page.wait_for_timeout(700)
            hasan_stats = db_scalar(
                data_dir, "SELECT pick_count FROM school_pick_stats WHERE code = ?",
                ("sch_b84fa1fe44d",))
            check("「哈三中」回车直接选中，学校行数不变",
                  school_count() == count_before_pick,
                  {"before": count_before_pick, "after": school_count(),
                   "full": full_input.input_value()})
            check("「哈三中」选中即记一次频次（不建档）",
                  hasan_stats is not None and int(hasan_stats[0]) >= 1,
                  {"stats": list(hasan_stats) if hasan_stats else None})
            page.screenshot(path=str(shots / "03-existing-school-selected.png"))
            result["shots"].append(str(shots / "03-existing-school-selected.png"))

            # ---------- 4. 浮层内冲突：错误留在窗里、输入原样保留 ----------
            status, first = http_post(base + "/api/meta/schools",
                                      {"full_name": CONFLICT_OWNER,
                                       "short_name": CONFLICT_SHORT})
            check("冲突用的另一所学校已预置", status == 201, {"status": status})
            count_before_fail = school_count()
            panel.locator("#epBodySchoolChange").click()
            full_input.fill(CONFLICT_FULL)
            body_input.fill(CONFLICT_SHORT)
            panel.locator("#epBodySchoolNew").click()
            expect(dialog).to_be_visible(timeout=10000)
            expect(name_input).to_have_value(CONFLICT_FULL, timeout=10000)
            # 窗内实时校验会当场把同名简称标红并锁住提交：不必再点，等它报出来。
            error_el = dialog.locator(".ep-school-dialog-error")
            expect(error_el).to_contain_text("简称冲突", timeout=10000)
            page.screenshot(path=str(shots / "04-conflict.png"))
            result["shots"].append(str(shots / "04-conflict.png"))
            check("浮层内报出简称冲突", "简称冲突" in error_el.inner_text(),
                  {"error": error_el.inner_text()})
            check("失败后全称原样保留", name_input.input_value() == CONFLICT_FULL,
                  {"full": name_input.input_value()})
            check("失败后简称原样保留", short_input.input_value() == CONFLICT_SHORT,
                  {"short": short_input.input_value()})
            leaked = db_scalar(data_dir, "SELECT id FROM schools WHERE full_name = ?",
                               (CONFLICT_FULL,))
            check("冲突时学校行数不变、没有落下半所学校",
                  school_count() == count_before_fail and leaked is None,
                  {"before": count_before_fail, "after": school_count(), "leaked": leaked})
            browser.close()

        passed = sum(1 for item in checks if item["ok"])
        result["verdict"] = {"passed": passed, "total": len(checks)}
        result["metrics"]["school_count_final"] = int(
            db_scalar(data_dir, "SELECT COUNT(*) FROM schools")[0])
        result["metrics"]["console_errors"] = len(result["console_errors"])
        result["metrics"]["page_errors"] = len(result["page_errors"])
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        log_handle.close()
        toml_io.write(work / "probe.toml", result)

    print("tag:", tag)
    for item in checks:
        print(("PASS " if item["ok"] else "FAIL ") + item["name"])
    print("verdict: %d/%d" % (result["verdict"]["passed"], result["verdict"]["total"]))
    print("probe:", work / "probe.toml")
    for shot in result["shots"]:
        print("shot:", shot)
    return 0 if result["verdict"]["passed"] == result["verdict"]["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
