# -*- coding: utf-8 -*-
"""「开始解析的时刻」真机取证（2026-12-07 批次卡第 2 版）。

用法：
    .venv/Scripts/python.exe tests/batch_time_probe.py <tag>

走的是老师那条真人路径：把 3 个真 PDF 放进收集筐 → 点【开始解析】。然后同时取证两边：

1. **库里**：三批的 ``created_at``（建批次时刻）与 ``route_json.started_at``（开工时刻），
   还有开工那一条过程流水（应当正是「开始解析 <文件名>」）；
2. **卡片上**：三张卡的日期文本、title、右边缘坐标、列表顺序与实际像素高度。

判据（对应验收 1/3/4/5）：

- 开工时刻三个都有、两两不同、与文件顺序同向严格递增；
- 建批次时刻三个挤在同一个秒级窗口里（证明它分不出先后，不能拿来当编号）；
- 卡片上的日期三个相同（同一天）、只到「日」，格式 ``MM-DD``；
- 列表顺序 = 开工时刻降序（最新的在前），仍按秒级完整时刻比；
- 卡片文本里没有 ``#B-`` / 池内 / 已保存 / 已裁删；
- 日期右边缘竖直对齐（≤1px），单卡高度 ≤48px，零外部请求。

隔离：editor 与 bank-engine 复制进独立插件目录，随机端口 + 独立 JZO_DATA_DIR，不碰本机 data/。
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

from app.core import toml_io, wire  # noqa: E402

import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright  # noqa: E402

from tests.batch_card_probe import (  # noqa: E402
    BANK_ID,
    EDITOR_ID,
    PLUGIN_SOURCE_DIR,
    ROOT,
    find_pending_db,
    free_port,
    open_editor,
    wait_health,
)

TOKEN = "batch-time-probe-token"
# 三个真文件、三种卷面：只按后缀选解析通道，名字用来认批次。
FILES = [
    "test_papers/A3_2027【绵阳一诊】.pdf",
    "test_papers/I2_南京师大附中27届10高三期中测试.pdf",
    "test_papers/I3_考试试题(2)(1).pdf",
]


def wait_started(db: Path, wanted: int, deadline_seconds: float = 180.0) -> list[dict]:
    """等库里 ``wanted`` 个批次都钉上开工时刻；超时就报当前实际状态，不猜。"""
    deadline = time.time() + deadline_seconds
    rows: list[dict] = []
    while time.time() < deadline:
        rows = read_batches(db)
        if len(rows) >= wanted and all(row["started_at"] for row in rows[:wanted]):
            return rows
        time.sleep(0.4)
    return rows


def read_batches(db: Path) -> list[dict]:
    """批次表的原始读数：建批次时刻、开工时刻与开工那一条流水。"""
    con = sqlite3.connect(str(db), timeout=10.0)
    con.row_factory = sqlite3.Row
    try:
        raw = con.execute(
            "SELECT batch_id, created_at, updated_at, route_json, source_name"
            " FROM batches ORDER BY batch_id ASC").fetchall()
    finally:
        con.close()
    rows: list[dict] = []
    for row in raw:
        try:
            route = wire.loads(row["route_json"] or "{}")
        except (TypeError, ValueError):
            route = {}
        progress = route.get("progress") or []
        rows.append({
            "batch_id": str(row["batch_id"]),
            "source_name": str(row["source_name"] or ""),
            "created_at": str(row["created_at"]),
            "started_at": str(route.get("started_at") or ""),
            "first_progress": str((progress[0] or {}).get("text") or "") if progress else "",
            "done": bool(route.get("done")),
        })
    return rows


def _seconds(moment: str) -> float:
    """ISOish 时刻 → 秒（只用来比先后与差值，不涉及时区换算）。"""
    from datetime import datetime

    return datetime.fromisoformat(moment).timestamp()


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    tag = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
    work = ROOT / ".system_generated" / "batch_time" / tag
    if work.exists():
        shutil.rmtree(work)
    data_dir = work / "data"
    plugins_dir = work / "plugins"
    shots = work / "shots"
    for folder in (data_dir, plugins_dir, shots):
        folder.mkdir(parents=True)
    shutil.copytree(PLUGIN_SOURCE_DIR / EDITOR_ID, plugins_dir / EDITOR_ID)
    shutil.copytree(PLUGIN_SOURCE_DIR / BANK_ID, plugins_dir / BANK_ID)

    port = free_port()
    base = "http://127.0.0.1:%d" % port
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
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900},
                                    device_scale_factor=2)
            page.on("console", lambda message: result["console_errors"].append(message.text)
                    if message.type == "error" else None)
            page.on("pageerror", lambda error: result["page_errors"].append(str(error)))
            page.on("request", lambda request: result["requests"].append(request.url))
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(base + "/workspace", wait_until="networkidle")
            canvas = open_editor(page)

            # ---------- 真路径：3 个文件进筐 → 点【开始解析】 ----------
            picked = [str(ROOT / name) for name in FILES]
            for path in picked:
                if not Path(path).is_file():
                    raise RuntimeError("测试原卷不在了：" + path)
            canvas.locator("#edBasketFile").set_input_files(picked)
            expect(canvas.locator(".ed-basket-name")).to_have_count(3, timeout=20000)
            check("收集筐里三份原卷都在（建批次前一个都不许先立）",
                  canvas.locator(".ed-basket-name").count() == 3
                  and canvas.locator(".ed-batch-row").count() == 0,
                  {"basket": canvas.locator(".ed-basket-name").all_inner_texts()})
            canvas.locator("#edBasketGo").click()

            expect(canvas.locator(".ed-batch-row")).to_have_count(3, timeout=180000)
            db = find_pending_db(data_dir)
            rows = wait_started(db, 3, 180.0)
            result["metrics"]["batches"] = rows
            page.wait_for_timeout(1200)

            ids = [row["batch_id"] for row in rows]
            started = [row["started_at"] for row in rows]
            created = [row["created_at"] for row in rows]
            check("一次拖 3 个文件 → 3 个批次，每批都钉住开工时刻",
                  len(rows) == 3 and all(started), {"ids": ids, "started": started})
            check("开工时刻两两不同、按文件顺序严格递增",
                  len(set(started)) == 3
                  and all(_seconds(started[i]) < _seconds(started[i + 1])
                          for i in range(2)),
                  {"started": started})
            spans = max(_seconds(value) for value in created) - min(
                _seconds(value) for value in created)
            result["metrics"]["created_span_seconds"] = round(spans, 3)
            check("建批次时刻三个挤在同一秒级窗口里（≤5 秒），分不出先后",
                  spans <= 5.0, {"created_at": created, "span_seconds": round(spans, 3)})
            check("开工不早于建批次（时刻取自解析开工，不是倒填）",
                  all(_seconds(started[i]) >= _seconds(created[i]) for i in range(3)),
                  {"created_at": created, "started": started})
            check("开工那一条流水正是「开始解析 <文件名>」",
                  all(row["first_progress"].startswith("开始解析 ") for row in rows),
                  {row["batch_id"]: row["first_progress"] for row in rows})

            # ---------- 卡片上：日期、顺序、对齐、高度 ----------
            layout = canvas.locator(".ed-batch-row").evaluate_all(
                "nodes => nodes.map(n => {"
                "  const t = n.querySelector('.ed-batch-time');"
                "  const r = n.querySelector('.ed-batch-right');"
                "  const rect = e => e ? e.getBoundingClientRect() : null;"
                "  const edge = (e, side) => e"
                "    ? Math.round(rect(e)[side] * 10) / 10 : null;"
                "  return {"
                "    batch: n.getAttribute('data-batch'),"
                "    time: t ? t.textContent.trim() : '',"
                "    title: t ? t.getAttribute('title') : '',"
                "    timeLeft: edge(t, 'left'), timeRight: edge(t, 'right'),"
                "    ledger: r ? r.textContent.trim() : '',"
                "    ledgerRight: edge(r, 'right'),"
                "    height: Math.round(rect(n).height * 100) / 100};"
                "})")
            result["metrics"]["cards"] = layout
            order = [entry["batch"] for entry in layout]
            by_batch = {entry["batch"]: entry for entry in layout}
            check("三张卡按开工时刻降序排（最后开工的排最前）",
                  order == list(reversed(ids)),
                  {"order": order, "started": started, "ids": ids})
            labels = [by_batch[i]["time"] for i in ids]
            today_year = time.strftime("%Y")
            # 今天拖进去的三批：同一个日期，只写「月-日」，时分不上卡片。
            check("三张卡显示同一个日期（同一天），只到「日」",
                  len(set(labels)) == 1
                  and re.fullmatch(r"\d{2}-\d{2}", labels[0]) is not None,
                  {"labels": labels, "year": today_year})
            def _title(iso: str) -> str:
                """title 里那一串完整时刻：日期 + 星期 + 时分秒，与库里 started_at 同值。"""
                day = time.strptime(iso[:10], "%Y-%m-%d")
                return "开始解析：%s-星期%s-%s" % (
                    iso[:10], "一二三四五六日"[day.tm_wday], iso[11:19])

            started_of = {row["batch_id"]: row["started_at"] for row in rows}
            created_of = {row["batch_id"]: row["created_at"] for row in rows}
            titles = {entry["batch"]: entry["title"] for entry in layout}
            check("日期的 title 就是库里那一串开工时刻（到秒），不是建批次时刻",
                  all(titles[i] == _title(started_of[i]) for i in ids)
                  and all(titles[i] != _title(created_of[i]) for i in ids),
                  {"got": titles,
                   "started": {i: _title(started_of[i]) for i in ids},
                   "created": {i: _title(created_of[i]) for i in ids}})
            rights = [entry["timeRight"] for entry in layout]
            check("日期右边缘竖直对齐（同一列，误差 ≤1px）",
                  len(rights) == 3 and max(rights) - min(rights) <= 1,
                  {"right_edges": rights})
            ledger_rights = [entry["ledgerRight"] for entry in layout]
            check("待审 N/M 与日期同列右对齐、排在日期左边",
                  all(value is not None for value in ledger_rights)
                  and max(ledger_rights) - min(ledger_rights) <= 1
                  and all(entry["ledgerRight"] <= entry["timeLeft"] for entry in layout),
                  {"ledger_right": ledger_rights})
            heights = [entry["height"] for entry in layout]
            result["metrics"]["heights"] = heights
            check("单卡高度仍 ≤48px", all(px <= 48 for px in heights),
                  {"heights": heights, "max": max(heights)})
            cards_text = canvas.locator("#edBatches").inner_text()
            for gone in ("#B-", "池内", "已保存", "已裁删"):
                check("卡片文本里不再出现「%s」" % gone, gone not in cards_text,
                      {"sample": cards_text[:160]})

            shot = shots / "three-files.png"
            page.screenshot(path=str(shot))
            result["shots"].append(str(shot))
            list_shot = shots / "three-files-list.png"
            canvas.locator("#edBatches .ed-batch-list").screenshot(path=str(list_shot))
            result["shots"].append(str(list_shot))

            external = [url for url in result["requests"]
                        if not url.startswith(base) and not url.startswith("data:")
                        and not url.startswith("blob:") and not url.startswith("about:")]
            result["external_requests"] = external
            check("无外部请求（解析走本地通道，出网铁律守住）", not external,
                  {"external": external[:5], "total": len(result["requests"])})
            check("宿主页无未捕获 JS 错误", not result["page_errors"],
                  {"errors": result["page_errors"][:3]})
    except Exception as exc:  # noqa: BLE001 - 探针要把异常也写进回传单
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
                      "error": result.get("error"),
                      "batches": result["metrics"].get("batches"),
                      "cards": result["metrics"].get("cards"),
                      "report": str(report)}, ensure_ascii=False))
    for entry in result["checks"]:
        if not entry["ok"]:
            print("FAIL:", entry["name"], wire.dumps(entry["detail"], ensure_ascii=False)[:400])
    return 0 if passed == total and total > 0 and not result.get("error") else 1


if __name__ == "__main__":
    raise SystemExit(main())