# -*- coding: utf-8 -*-
r"""真机探针：切批时上一批排队的自动同步，绝不许写进新批（2026-12-06 现场事故）。

现场：B-002 建批时 region_id=71（大庆）是对的，另一个客户端整页启动后立即 PATCH，
用上一批的 44（抚顺）覆盖了它，mark_manual 记成 source=manual 从此锁死。修法在
dist/ui_std_name.js：切批时 clearTimeout(metaSyncTimer)、applyMetaSync / applyNameSync
在 metaLoading 或 metaBatchId 不匹配时直接不发。

本探针在真浏览器里跑三条路径（隔离数据目录 + 独立端口，不碰本机 data/）：
1. 打开 A（哈尔滨 66）→ 把 panel.batchId 强行切到 B 后立即 applyMetaSync
   （等价于「用户已切批、面板值还是上一批」那一拍）→ B 的 region_id 必须还是 71 / source=school；
2. 打开 A → queueMetaSync() 后立刻切到 B（400ms 定时器还挂着）→ 同样不许串批；
3. 对照组：从列表正常打开 B 后改年份 → 这一次同步必须真的落库（守卫不许把正常保存也拦掉）。

**判别力说明（如实记录）**：把 dist/ui_std_name.js 的两处守卫摘掉再跑同一支探针，三条路径
仍然全过——本探针复刻不出 21:11:16 那次串批（那一拍前端把字典字段清空了，考试层级必填闸
先一步把同步拦下）。所以它是**守卫的回归测试**，不是事故原样的复现；事故本身以服务端
21:11:16 那条 PATCH 的留痕为准。

产物：.system_generated/meta_batch_switch/<tag>/probe.toml + 截图。
用法：.venv\\Scripts\\python.exe tests\\meta_batch_switch_probe.py [tag]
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
TOKEN = "meta-batch-switch-probe-token"
CANVAS = "#wsPanel_plugin_org_jiuzhang_editor .ws-plugin-frame"
PANEL = "#wsContextSlot .ws-context-frame"
CITY = "#epMetaRegionCity"
YEAR = "#epMetaYear"

NAME_A = "哈尔滨市2024届高三第一次模拟考试.pdf"          # 66 哈尔滨，无学校
NAME_B = "大庆铁人2022-2023学年度高一上学期第一次月考试题+答案.pdf"  # 71 大庆 + 学校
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
    "source": {"paper_title": "切批探针卷", "question_no": "1", "year": 2024, "exam_type": "一模"},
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


def meta_of(data_dir: Path, batch_id: str) -> dict:
    con = sqlite3.connect(str(data_dir / "pending.db"), timeout=10.0)
    try:
        row = con.execute("SELECT meta_json FROM batches WHERE batch_id = ?", (batch_id,)).fetchone()
    finally:
        con.close()
    return json.loads(row[0] or "{}") if row else {}


def region_state(meta: dict) -> dict:
    fields = (meta.get("autofill") or {}).get("fields") or {}
    trace = fields.get("region") if isinstance(fields.get("region"), dict) else {}
    return {"region_id": meta.get("region_id"), "source": trace.get("source")}


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    tag = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
    work = ROOT / ".system_generated" / "meta_batch_switch" / tag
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
        batch_a = str(http_post(base + "/api/pending/batches",
                                {"questions": [{"question": DOC}], "source_name": NAME_A})[1]
                      .get("batch_id") or "")
        batch_b = str(http_post(base + "/api/pending/batches",
                                {"questions": [{"question": DOC}], "source_name": NAME_B})[1]
                      .get("batch_id") or "")
        before_a = region_state(meta_of(data_dir, batch_a))
        before_b = region_state(meta_of(data_dir, batch_b))
        check("种好两批：A=哈尔滨 66、B=大庆 71",
              batch_a and batch_b and before_a["region_id"] == 66
              and before_b["region_id"] == 71,
              {"a": batch_a, "b": batch_b, "before_a": before_a, "before_b": before_b})

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("console", lambda message: result["console_errors"].append(message.text)
                    if message.type in {"error", "warning"} else None)
            page.on("pageerror", lambda error: result["page_errors"].append(str(error)))
            page.goto(base + "/workspace", wait_until="networkidle")
            item = page.locator(".ws-plugin-item", has_text="录题工作台").first
            expect(item).to_be_visible(timeout=15000)
            item.click()
            canvas = page.frame_locator(CANVAS)
            expect(canvas.locator("#edRoot")).to_be_visible(timeout=20000)
            panel = page.frame_locator(PANEL)
            expect(panel.locator("#epRoot")).to_be_visible(timeout=20000)
            city = panel.locator(CITY)
            # 首帧要把批次列表画完再点：列表行先渲染、后进 list 模式（2026-12-06 实测）。
            page.wait_for_timeout(1200)

            def probe_frame():
                for frame in page.frames:
                    try:
                        if frame.evaluate("() => Boolean(window.__jzoEditorV2)"):
                            return frame
                    except Exception:  # noqa: BLE001 - 跨域 / 已卸载的 frame 跳过
                        continue
                raise RuntimeError("找不到挂了 __jzoEditorV2 的 canvas frame")

            frame = probe_frame()

            def open_batch(batch_id: str, city_name: str) -> None:
                # 启动时可能已经自动开了一批（mode=review），先退回批次列表再点。
                frame.evaluate("() => { if (window.__jzoEditorV2.state.mode !== 'list')"
                               " { window.__jzoEditorV2.backToList(); } }")
                row = canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id)
                expect(row).to_be_visible(timeout=20000)
                row.click()
                expect(city).to_have_value(city_name, timeout=20000)
                # 值到了还要等面板落定：紧跟着仍可能有静默补写把字段清一帧重画。
                page.wait_for_timeout(900)

            open_batch(batch_a, "哈尔滨")

            # 路径 1：白盒复刻现场那一刻——panel.batchId 已经切到 B，面板上的值还是 A 的
            # （metaBatchId 仍是 A）。没有守卫时这一拍就会把 A 的地区写进 B。
            frame.evaluate(
                "(bid) => { window.__jzoEditorV2.panel.batchId = bid;"
                " return window.__jzoEditorV2.applyMetaSync({silent: false}); }", batch_b)
            page.wait_for_timeout(1500)
            after = region_state(meta_of(data_dir, batch_b))
            result["metrics"]["path1"] = after
            check("切批途中 applyMetaSync 不发：B 的地区仍是 71/school",
                  after["region_id"] == 71, {"after": after})
            shot = shots / "01-guard-meta-loading.png"
            page.screenshot(path=str(shot))
            result["shots"].append(str(shot))

            # 路径 2：上一批排队的定时同步（clearTimeout 守卫）
            open_batch(batch_a, "哈尔滨")
            frame.evaluate(
                "(bid) => { window.__jzoEditorV2.queueMetaSync();"
                " window.__jzoEditorV2.loadBatchMeta(bid); }", batch_b)
            page.wait_for_timeout(1800)
            after = region_state(meta_of(data_dir, batch_b))
            result["metrics"]["path2"] = after
            check("切批清掉上一批的队列：B 的地区仍是 71/school",
                  after["region_id"] == 71, {"after": after})
            shot = shots / "02-guard-timer.png"
            page.screenshot(path=str(shot))
            result["shots"].append(str(shot))

            # 路径 3（对照）：从列表正常打开 B 后改年份，这一次同步必须真的落库
            open_batch(batch_b, "大庆")
            page.wait_for_timeout(400)
            year = panel.locator(YEAR)
            year.fill("2023")
            year.press("Tab")
            page.wait_for_timeout(1500)
            after_meta = meta_of(data_dir, batch_b)
            result["metrics"]["path3"] = {"year": after_meta.get("year"),
                                          **region_state(after_meta)}
            check("对照组：正常保存照旧落库（year=2023，地区不动）",
                  after_meta.get("year") == 2023
                  and after_meta.get("region_id") == 71,
                  {"year": after_meta.get("year"),
                   "region": region_state(after_meta)})

            # A 批自始至终没被碰过
            final_a = region_state(meta_of(data_dir, batch_a))
            check("A 批（哈尔滨 66）自始至终没被改",
                  final_a["region_id"] == 66, {"a": final_a})
            shot = shots / "03-final.png"
            page.screenshot(path=str(shot))
            result["shots"].append(str(shot))
            browser.close()

        passed = sum(1 for entry in checks if entry["ok"])
        result["verdict"] = {"passed": passed, "total": len(checks)}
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
    for entry in checks:
        print(("PASS " if entry["ok"] else "FAIL ") + entry["name"])
    print("verdict: %d/%d" % (result["verdict"]["passed"], result["verdict"]["total"]))
    print("probe:", work / "probe.toml")
    return 0 if result["verdict"]["passed"] == result["verdict"]["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
