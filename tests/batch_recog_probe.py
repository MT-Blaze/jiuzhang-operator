# -*- coding: utf-8 -*-
"""批次识别状态标真机取证（待审核批次列表：待审 N/M 右侧、日期左侧）。

用法：
    .venv/Scripts/python.exe tests/batch_recog_probe.py <tag>

隔离：editor 与 bank-engine 复制进独立插件目录，随机端口 + 独立 JZO_DATA_DIR，
不碰本机 data/；全部判据来自真实渲染后的 DOM 与计算样式。
覆盖：识别中（route.done=false）→ 琥珀沙漏；已完成（route.done=true，含带失败徽标的批次）
→ 绿色对号；排队中 → 灰沙漏；老批次无 route → 不打标；位置夹在数字与日期之间；
行高与日期列对齐不变；列表轮询让进行中的行自动从沙漏变对号。
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

from app.core import toml_io, wire  # noqa: E402

import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright  # noqa: E402

from tests.batch_card_probe import (  # noqa: E402
    BANK_ID,
    CREATED,
    EDITOR_ID,
    NAMES,
    PLUGIN_SOURCE_DIR,
    ROOT,
    STARTED,
    TOKEN,
    _doc,
    _use_workspace_temp,
    find_pending_db,
    free_port,
    http_post,
    open_editor,
    wait_health,
)
from tests.batch_time_probe import wait_started  # noqa: E402,F401

_use_workspace_temp()

AMB_RGB = "rgb(192, 138, 46)"   # --amber #c08a2e
INK_RGB = "rgb(109, 99, 85)"    # --ink-soft #6d6355
ACCENT_RGB = "rgb(47, 107, 79)"  # --accent #2f6b4f


def layout_rows(canvas):
    return canvas.locator(".ed-batch-row").evaluate_all(
        "nodes => nodes.map(n => {"
        "  const q = s => n.querySelector(s);"
        "  const r = e => e ? e.getBoundingClientRect() : null;"
        "  const box = e => { const b = r(e); return b ? {"
        "    left: Math.round(b.left * 10) / 10, right: Math.round(b.right * 10) / 10,"
        "    top: Math.round(b.top * 10) / 10, bottom: Math.round(b.bottom * 10) / 10,"
        "    width: Math.round(b.width * 10) / 10, height: Math.round(b.height * 10) / 10"
        "  } : null; };"
        "  const tag = q('.ed-batch-recog');"
        "  const svg = tag ? tag.querySelector('svg') : null;"
        "  const path = svg ? svg.querySelector('path') : null;"
        "  const right = q('.ed-batch-right');"
        "  const time = q('.ed-batch-time');"
        "  return {"
        "    batch: n.getAttribute('data-batch'),"
        "    rowH: r(n) ? Math.round(r(n).height * 100) / 100 : null,"
        "    text: n.innerText.replace(/\\s+/g, ' ').trim(),"
        "    rightText: right ? right.innerText.replace(/\\s+/g, ' ').trim() : '',"
        "    state: tag ? tag.getAttribute('data-recog-state') : null,"
        "    title: tag ? tag.getAttribute('title') : null,"
        "    aria: tag ? tag.getAttribute('aria-label') : null,"
        "    role: tag ? tag.getAttribute('role') : null,"
        "    tagText: tag ? tag.textContent.trim() : '',"
        "    svgCount: tag ? tag.querySelectorAll('svg').length : 0,"
        "    pathD: path ? path.getAttribute('d') : '',"
        "    color: tag ? getComputedStyle(tag).color : '',"
        "    animation: svg ? getComputedStyle(svg).animationName : '',"
        "    tagBox: box(tag),"
        "    rightBox: box(right),"
        "    totalBox: box(q('.ed-batch-total')),"
        "    timeBox: box(time),"
        "    badge: q('.ed-batch-failbadge') ? q('.ed-batch-failbadge').innerText.trim() : '',"
        "  };"
        "})")


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    tag = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
    work = ROOT / ".system_generated" / "batch_recog" / tag
    if work.exists():
        shutil.rmtree(work)
    data_dir, plugins_dir, shots = work / "data", work / "plugins", work / "shots"
    for folder in (data_dir, plugins_dir, shots):
        folder.mkdir(parents=True)
    shutil.copytree(PLUGIN_SOURCE_DIR / EDITOR_ID, plugins_dir / EDITOR_ID)
    shutil.copytree(PLUGIN_SOURCE_DIR / BANK_ID, plugins_dir / BANK_ID)

    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["JZO_DATA_DIR"] = str(data_dir)
    env["JZO_PLUGINS_DIR"] = str(plugins_dir)
    env["JZO_LOCAL_TOKEN"] = TOKEN
    env["JZO_RESTART_DISABLED"] = "1"
    server_log = work / "server.log"
    log_handle = server_log.open("w", encoding="utf-8", errors="replace")
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "info", "--no-server-header"],
        cwd=str(ROOT), env=env, stdout=log_handle, stderr=subprocess.STDOUT, text=True)

    result: dict = {"tag": tag, "checks": [], "console_errors": [], "page_errors": [],
                    "requests": [], "shots": [], "metrics": {}}

    def check(name: str, ok: bool, detail=None) -> None:
        result["checks"].append({"name": name, "ok": bool(ok), "detail": detail})

    try:
        wait_health(base, process, server_log)
        ids = []
        for index, name in enumerate(NAMES[:5]):
            status, body = http_post(base + "/api/pending/batches", {
                "questions": [{"question": _doc("识别状态标探针第 %d 题：$1+1=$" % (index + 1))}],
                "origin": "probe.batch_recog", "source_name": name})
            if status != 201:
                raise RuntimeError("入池失败 %s: %s" % (status, body))
            ids.append(str(body.get("batch_id") or ""))
        result["metrics"]["batches"] = ids

        db = find_pending_db(data_dir)
        con = sqlite3.connect(str(db))
        try:
            for index, batch_id in enumerate(ids):
                stamp = time.strftime("%Y-%m-%dT%H:%M:%S") if index == 3 else CREATED[index]
                con.execute("UPDATE batches SET created_at = ?, updated_at = ? WHERE batch_id = ?",
                            (stamp, stamp, batch_id))
            # 0 运行中；1 已完成；2 已完成但带失败徽标；3 排队中；4 老批次（只有 started_at 无 done）
            routes = {
                ids[0]: {"phase": "parsing", "done": False, "started_at": STARTED[0],
                         "recognize_progress": {"phase": "mineru", "done": 1, "total": 3}},
                ids[1]: {"phase": "done", "done": True, "started_at": STARTED[1],
                         "stats": {"total": 1, "bad": 0}},
                ids[2]: {"phase": "done", "done": True, "started_at": STARTED[2],
                         "failures": [{"file": NAMES[2], "step": "自动切题",
                                       "reason": "探针摆的一条识别失败", "severity": "error",
                                       "page_no": 1}]},
                ids[3]: {},
                ids[4]: {"started_at": STARTED[4]},
            }
            for batch_id, route in routes.items():
                con.execute("UPDATE batches SET route_json = ? WHERE batch_id = ?",
                            (wire.dumps(route, ensure_ascii=False), batch_id))
            con.commit()
        finally:
            con.close()

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900},
                                    device_scale_factor=2)
            page.on("console", lambda m: result["console_errors"].append(m.text)
                    if m.type == "error" else None)
            page.on("pageerror", lambda e: result["page_errors"].append(str(e)))
            page.on("request", lambda r: result["requests"].append(r.url))
            page.on("dialog", lambda d: d.accept())
            page.goto(base + "/workspace", wait_until="networkidle")
            canvas = open_editor(page)
            expect(canvas.locator(".ed-batch-row")).to_have_count(len(ids), timeout=20000)
            page.wait_for_timeout(800)

            rows = layout_rows(canvas)
            result["metrics"]["rows_initial"] = rows
            by = {entry["batch"]: entry for entry in rows}

            running, done, done_fail, queued, legacy = (by.get(b) for b in ids)
            check("识别中行：沙漏标 state=running、role=img、title/aria 齐全",
                  bool(running) and running["state"] == "running" and running["role"] == "img"
                  and bool(running["title"]) and bool(running["aria"])
                  and running["title"] == running["aria"],
                  running)
            check("识别中行：内联 SVG 沙漏（无 emoji/文字）、颜色为琥珀、带翻转动画",
                  bool(running) and running["svgCount"] == 1 and running["tagText"] == ""
                  and "M2.5 2.2" in running["pathD"] and running["color"] == AMB_RGB
                  and "ed-batch-recog-flip" in running["animation"],
                  {k: running.get(k) for k in ("svgCount", "tagText", "pathD", "color", "animation")}
                  if running else None)
            check("已完成行：绿色对号 state=done、内联 SVG 对号路径、无文字",
                  bool(done) and done["state"] == "done" and done["svgCount"] == 1
                  and done["tagText"] == "" and done["pathD"].startswith("M3 8.4")
                  and done["color"] == ACCENT_RGB,
                  {k: done.get(k) for k in ("state", "svgCount", "tagText", "pathD", "color")}
                  if done else None)
            check("带失败徽标的已完成行：原有失败徽标不动，状态标仍按流程结束显示绿对号",
                  bool(done_fail) and done_fail["state"] == "done"
                  and done_fail["color"] == ACCENT_RGB
                  and "未自动切出" in done_fail["badge"]
                  and done_fail["pathD"].startswith("M3 8.4"),
                  {k: done_fail.get(k) for k in ("state", "badge", "color", "pathD")}
                  if done_fail else None)
            check("排队中行：灰沙漏 state=waiting（仍是未完成态）",
                  bool(queued) and queued["state"] == "waiting" and queued["color"] == INK_RGB
                  and "M2.5 2.2" in queued["pathD"],
                  {k: queued.get(k) for k in ("state", "color", "pathD")} if queued else None)
            check("老批次（route 无 done）：不打识别状态标",
                  bool(legacy) and legacy["state"] is None,
                  {"state": legacy.get("state")} if legacy else None)
            check("ed-batch-right 的 innerText 仍只有「待审 N / M」（状态标不污染文案）",
                  all(entry["rightText"] == "待审 1 / 1" for entry in rows),
                  {entry["batch"]: entry["rightText"] for entry in rows})

            tagged = [entry for entry in rows if entry["tagBox"]]
            geometry_ok = bool(tagged)
            for entry in tagged:
                tb, nb, db_, rb = (entry["tagBox"], entry["totalBox"],
                                   entry["timeBox"], entry["rightBox"])
                if not (tb and nb and db_ and rb):
                    geometry_ok = False
                    continue
                # 标在待审数字右侧、日期左侧，且是 ed-batch-right 的最后一个子节点。
                if not (tb["left"] >= nb["right"] - 0.6 and tb["right"] <= db_["left"] + 0.6):
                    geometry_ok = False
                if tb["right"] > rb["right"] + 0.6:
                    geometry_ok = False
                # 轻量：图标 14px 见方，行高 ≤48px。
                if abs(tb["width"] - 16) > 1.5 or abs(tb["height"] - 16) > 1.5:
                    geometry_ok = False
            check("位置在「待审 N/M」右侧、日期左侧，16px 轻量占位",
                  geometry_ok, [{"batch": e["batch"], "total": e["totalBox"], "tag": e["tagBox"],
                                 "time": e["timeBox"], "right": e["rightBox"]} for e in tagged])
            check("单卡高度仍 ≤48px",
                  all((entry["rowH"] or 0) <= 48 for entry in rows),
                  [entry["rowH"] for entry in rows])
            time_rights = [entry["timeBox"]["right"] for entry in rows if entry["timeBox"]]
            check("日期列右边缘仍竖直对齐（误差 ≤1px）",
                  bool(time_rights) and max(time_rights) - min(time_rights) <= 1,
                  {"right_edges": time_rights})

            shot_full = shots / "recog-states.png"
            page.screenshot(path=str(shot_full))
            result["shots"].append(str(shot_full))
            shot_list = shots / "recog-list.png"
            canvas.locator("#edBatches .ed-batch-list").screenshot(path=str(shot_list))
            result["shots"].append(str(shot_list))
            for index, label in ((0, "running"), (1, "done"), (2, "done-with-failure")):
                shot_row = shots / ("row-%s.png" % label)
                canvas.locator('.ed-batch-row[data-batch="%s"]' % ids[index]).screenshot(
                    path=str(shot_row))
                result["shots"].append(str(shot_row))

            # ---------- 轮询自动刷新：运行中 → 已完成，不手动刷新页面 ----------
            con = sqlite3.connect(str(db), timeout=10.0)
            try:
                con.execute("UPDATE batches SET route_json = ? WHERE batch_id = ?",
                            (wire.dumps({"phase": "done", "done": True,
                                         "started_at": STARTED[0]}, ensure_ascii=False), ids[0]))
                con.commit()
            finally:
                con.close()
            deadline = time.time() + 15
            flipped = None
            while time.time() < deadline:
                canvas.locator(".ed-batch-row").first.wait_for(state="attached", timeout=2000)
                current = {e["batch"]: e for e in layout_rows(canvas)}
                hit = current.get(ids[0])
                if hit and hit["state"] == "done":
                    flipped = hit
                    break
                page.wait_for_timeout(300)
            check("运行中批次完成后列表自动轮询刷新：沙漏变绿对号（≤15s，无需手动刷新）",
                  bool(flipped) and flipped["state"] == "done"
                  and flipped["color"] == ACCENT_RGB
                  and flipped["pathD"].startswith("M3 8.4"),
                  {k: flipped.get(k) for k in ("state", "color", "pathD")} if flipped else None)
            shot_flip = shots / "recog-after-poll.png"
            canvas.locator("#edBatches .ed-batch-list").screenshot(path=str(shot_flip))
            result["shots"].append(str(shot_flip))

            external = [url for url in result["requests"]
                        if not url.startswith(base) and not url.startswith("data:")
                        and not url.startswith("blob:") and not url.startswith("about:")]
            result["external_requests"] = external
            check("无外部请求（图标全内联 SVG）", not external,
                  {"external": external[:5], "total_requests": len(result["requests"])})
            check("宿主页无未捕获 JS 错误", not result["page_errors"],
                  {"errors": result["page_errors"][:3]})
    except Exception as exc:  # noqa: BLE001
        result["error"] = "%s: %s" % (type(exc).__name__, exc)
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        log_handle.close()

    passed = sum(1 for entry in result["checks"] if entry["ok"])
    total = len(result["checks"])
    result["passed"] = passed
    result["total"] = total
    report = work / "probe.toml"
    report.write_text(toml_io.dumps(result), encoding="utf-8")
    print(wire.dumps({"tag": tag, "passed": passed, "total": total,
                      "error": result.get("error"), "report": str(report),
                      "shots": result["shots"]}, ensure_ascii=False))
    for entry in result["checks"]:
        if not entry["ok"]:
            print("FAIL:", entry["name"], wire.dumps(entry["detail"], ensure_ascii=False)[:500])
    return 0 if passed == total and total > 0 and not result.get("error") else 1


if __name__ == "__main__":
    raise SystemExit(main())
