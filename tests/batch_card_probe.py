# -*- coding: utf-8 -*-
"""批次卡片一行式改造的真机取证（2026-12-07 用户拍板）。

用法：
    .venv/Scripts/python.exe tests/batch_card_probe.py <tag> [before|after]

before 模式：用 BATCH_CARD_PLUGIN_SRC 指向改动前的插件副本，只量高度 / 截图 / 记录旧形态；
after 模式：跑全量判据——单卡高度、三颗内联 SVG 图标按钮、aria-label / title、
状态徽标仍在 DOM、三颗排序/筛选钮、排序与筛选的真实顺序、宿主草稿持久化，
以及三颗动作按钮的真机点击（剔除重复弹窗 / 重新识别打回 / 删除批次确认）。

2026-12-07 第 2 版追加：卡片上只留卷名、徽标、待审 N/M、日期、三颗图标——
日期只到「日」（跨年才带年份）、竖直对齐、徽标在日期左侧，卡片文本里不许再有
`#B-` / 池内 / 已保存 / 已裁删。日期取 ``parse_started_at``（开工时刻）。
真实「一次拖 3 个文件」的开工时刻取证在 tests/batch_time_probe.py。

隔离：editor 与 bank-engine 复制进独立插件目录，另起随机端口与独立 JZO_DATA_DIR，
不碰本机 data/。批次用 HTTP 接口真入池，created_at 与 route / 未审数用库里补丁摆好，
全部判据来自真实渲染后的 DOM。
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

from app.core import toml_io, wire  # noqa: E402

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


def _use_workspace_temp() -> Path:
    """把 TEMP/TMP 指进工作区再起 Chromium：系统临时目录会被安全软件钉住，mkdtemp 直接 EPERM。"""
    temp_dir = Path(__file__).resolve().parents[1] / ".system_generated" / "batch_card_compact" / "_tmp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    for key in ("TEMP", "TMP"):
        os.environ[key] = str(temp_dir)
    tempfile.tempdir = str(temp_dir)
    return temp_dir


_use_workspace_temp()

from playwright.sync_api import expect, sync_playwright  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
from app.core.config import plugin_source_root  # noqa: E402

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
EDITOR_ID = "org.jiuzhang.editor"
BANK_ID = "org.jiuzhang.bank-engine"
TOKEN = "batch-card-probe-token"
CANVAS = "#wsPanel_plugin_org_jiuzhang_editor .ws-plugin-frame"

# 五个批次的名字按拼音序 A/B/C/D/E：安徽 < 北京 < 常州 < 大连 < 鄂州。
# 按名称排序的期望顺序因此与创建顺序一致，升序一眼可判。
# 刻意不用多音字（如「长」会被 ICU 的默认读音当成 zhang）——拼音能力就是浏览器的
# zh-Hans-CN 排序规则，多音字取默认读音，这不在本卡片的射程内。
NAMES = [
    "安徽省2024届高三上学期期中数学试卷.pdf",
    "北京市2024届高三上学期期末数学试卷.pdf",
    "常州市2024届高三第一次模考数学试卷.pdf",
    "大连市2024届高二下学期月考数学试卷.pdf",
    "鄂州市2024届高三四月调考数学试卷.pdf",
]
CREATED = ["2026-12-01T09:00:00", "2026-12-02T09:00:00", "2026-12-03T09:00:00",
           "2026-12-04T09:00:00", "2026-12-05T09:00:00"]
# 解析开工时刻（卡片上的日期取它）：按天铺开。第 0 批刻意落在去年，
# 用来验「跨年才带年份」——它仍是最早的一批，排序期望不因此改变。
STARTED = ["2025-12-01T09:00:00+08:00", "2026-12-02T09:00:00+08:00",
           "2026-12-03T09:00:00+08:00", "2026-12-04T09:00:00+08:00",
           "2026-12-05T09:00:00+08:00"]


def _doc(stem: str, answer: str = "A") -> dict:
    return {
        "schema_version": "2.0",
        "type": "single_choice",
        "stem": stem,
        "options": [{"key": "A", "content": "$0$"}, {"key": "B", "content": "$1$"}],
        "answer": {"kind": "choice", "choice_keys": [answer], "final": answer},
        "solution": "解析：按定义直接计算。",
        "difficulty": "L1",
        "grade": "高三",
        "tags": ["探针批次卡"],
        "source": {"paper_title": "探针批次卡", "question_no": "1", "year": 2024,
                   "exam_type": "一模"},
    }


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http_json(url: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            return response.status, wire.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        payload = error.read().decode("utf-8")
        error.close()
        try:
            return error.code, wire.loads(payload or "{}")
        except wire.JSONDecodeError:
            return error.code, {"raw": payload}


def http_post(url: str, payload: dict) -> tuple[int, dict]:
    body = wire.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json", "X-JZO-Token": TOKEN})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, wire.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        payload_text = error.read().decode("utf-8")
        error.close()
        try:
            return error.code, wire.loads(payload_text or "{}")
        except wire.JSONDecodeError:
            return error.code, {"raw": payload_text}


def wait_health(base: str, process: subprocess.Popen, log_path: Path) -> None:
    deadline = time.time() + 40
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError("服务提前退出：\n"
                               + log_path.read_text(encoding="utf-8", errors="replace")[:3000])
        try:
            with urllib.request.urlopen(base + "/healthz", timeout=0.5) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.1)
    raise RuntimeError("服务未在 40 秒内就绪")


def find_pending_db(data_dir: Path) -> Path:
    hits = sorted(data_dir.rglob("pending.db"))
    if not hits:
        raise RuntimeError("找不到 pending.db：" + str(data_dir))
    return hits[0]


def row_order(canvas) -> list:
    return canvas.locator(".ed-batch-row").evaluate_all(
        "nodes => nodes.map(n => n.getAttribute('data-batch'))")


def row_heights(canvas) -> list:
    return canvas.locator(".ed-batch-row").evaluate_all(
        "nodes => nodes.map(n => Math.round(n.getBoundingClientRect().height * 100) / 100)")


def open_editor(page):
    canvas = page.frame_locator(CANVAS)
    item = page.locator(".ws-plugin-item", has_text="录题工作台").first
    try:
        expect(canvas.locator("#edRoot")).to_be_visible(timeout=4000)
        return canvas
    except Exception:  # noqa: BLE001 - 刷新后工作区可能没自动重开录题页
        expect(item).to_be_visible(timeout=15000)
        item.click()
        expect(canvas.locator("#edRoot")).to_be_visible(timeout=20000)
        return canvas


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    tag = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
    mode = sys.argv[2] if len(sys.argv) > 2 else "after"
    src_root = Path(os.environ.get("BATCH_CARD_PLUGIN_SRC") or PLUGIN_SOURCE_DIR)

    work = ROOT / ".system_generated" / "batch_card_compact" / tag
    if work.exists():
        shutil.rmtree(work)
    data_dir = work / "data"
    plugins_dir = work / "plugins"
    shots = work / "shots"
    for folder in (data_dir, plugins_dir, shots):
        folder.mkdir(parents=True)
    shutil.copytree(src_root / EDITOR_ID, plugins_dir / EDITOR_ID)
    shutil.copytree(PLUGIN_SOURCE_DIR / BANK_ID, plugins_dir / BANK_ID)
    # 重新识别要真的有原卷可打回：先在数据目录里放一份原卷副本。
    sources = data_dir / "pending_sources"
    sources.mkdir(parents=True, exist_ok=True)
    (sources / "demo.pdf").write_bytes(b"%PDF-1.4\n% batch-card-probe\n")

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

    result: dict = {"tag": tag, "mode": mode, "src": str(src_root), "checks": [],
                    "console_errors": [], "page_errors": [], "requests": [],
                    "external_requests": [], "dialogs": [], "shots": [], "metrics": {},
                    "orders": {}, "heights": {}}

    def check(name: str, ok: bool, detail=None) -> None:
        result["checks"].append({"name": name, "ok": bool(ok), "detail": detail})

    try:
        wait_health(base, process, server_log)
        batches = []
        for index, name in enumerate(NAMES):
            payload = {"questions": [{"question": _doc("探针批次卡第 %d 题：$1+1=$" % (index + 1))}],
                       "origin": "probe.batch_card",
                       "source_name": name}
            if index == 0:
                # 第一批塞两道逐字重复题：卡片上要能看到「疑重 1」之类的初查徽标。
                payload["questions"] = [
                    {"question": _doc("探针批次卡重复题：$1+1=$")},
                    {"question": _doc("探针批次卡重复题：$1+1=$")},
                ]
            if index == 4:
                payload["source_backup"] = "pending_sources/demo.pdf"
            status, body = http_post(base + "/api/pending/batches", payload)
            if status != 201:
                raise RuntimeError("入池失败 %s: %s" % (status, body))
            batches.append(str(body.get("batch_id") or ""))
        ids = batches
        result["metrics"]["batches"] = ids
        if len(set(ids)) != len(NAMES) or not all(ids):
            raise RuntimeError("批次形状不对：" + repr(ids))

        # 库里摆两件事：时间必须各差一天（排序判据要可复现）；
        # 第 2 批挂一条识别失败（状态徽标），第 4 批清空待审题（变灰 / 已完成）。
        db = find_pending_db(data_dir)
        con = sqlite3.connect(str(db))
        try:
            for index, batch_id in enumerate(ids):
                con.execute("UPDATE batches SET created_at = ?, updated_at = ? WHERE batch_id = ?",
                            (CREATED[index], CREATED[index], batch_id))
                con.execute("UPDATE batches SET route_json = ? WHERE batch_id = ?",
                            (wire.dumps({"started_at": STARTED[index]}, ensure_ascii=False),
                             batch_id))
            failure = {"done": True, "text_layer": True, "started_at": STARTED[1], "failures": [
                {"file": "北京市2024届高三上学期期末数学试卷.pdf", "step": "自动切题",
                 "reason": "探针摆的一条识别失败", "severity": "error", "page_no": 1}]}
            con.execute("UPDATE batches SET route_json = ? WHERE batch_id = ?",
                        (wire.dumps(failure, ensure_ascii=False), ids[1]))
            con.execute("DELETE FROM pending_questions WHERE batch_id = ?", (ids[3],))
            con.commit()
        finally:
            con.close()

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900},
                                   device_scale_factor=2)
            page.on("console", lambda message: result["console_errors"].append(message.text)
                    if message.type == "error" else None)
            page.on("pageerror", lambda error: result["page_errors"].append(str(error)))
            page.on("request", lambda request: result["requests"].append(request.url))
            page.on("dialog", lambda dialog: (result["dialogs"].append(dialog.message),
                                              dialog.accept()))
            page.goto(base + "/workspace", wait_until="networkidle")
            canvas = open_editor(page)
            expect(canvas.locator(".ed-batch-row")).to_have_count(len(ids), timeout=20000)
            page.wait_for_timeout(600)

            heights = row_heights(canvas)
            result["heights"] = {
                "rows": heights,
                "min": min(heights) if heights else None,
                "max": max(heights) if heights else None,
                "avg": round(sum(heights) / len(heights), 2) if heights else None,
            }
            hint_count = canvas.locator("#edBatchesHint").count()
            scope_text = canvas.locator("#edBatches").inner_text()

            if mode == "before":
                check("旧卡片仍是两行（标题 / 按钮）", hint_count == 1,
                      {"hint": scope_text[:80], "heights": heights})
                check("旧卡片右侧是文字按钮「剔除重复」",
                      canvas.locator(".ed-batch-purge").first.inner_text().strip() == "剔除重复",
                      {"text": canvas.locator(".ed-batch-purge").first.inner_text()})
                shot = shots / "before.png"
                page.screenshot(path=str(shot))
                result["shots"].append(str(shot))
                check("before 只取证不判新交互", True, {"note": "before mode"})
            else:
                # ---------- 高度与文案 ----------
                check("单卡高度 ≤ 48px", all(px <= 48 for px in heights),
                      {"heights": heights, "max": result["heights"]["max"]})
                check("标题下那行说明已不存在（innerText 命中 0）",
                      hint_count == 0 and "点任意一行进入审核" not in scope_text,
                      {"hint_nodes": hint_count})
                check("待审 N/M 仍在卡片里",
                      canvas.locator(".ed-batch-row .ed-batch-right").count() == len(ids)
                      and "待审" in canvas.locator(".ed-batch-right").first.inner_text(),
                      {"text": canvas.locator(".ed-batch-right").first.inner_text()})

                # ---------- 日期列：只到日、竖直对齐、徽标在左（2026-12-07 第 2 版） ----------
                cards_text = canvas.locator("#edBatches").inner_text()
                for gone in ("#B-", "池内", "已保存", "已裁删"):
                    check("卡片文本里不再出现「%s」" % gone, gone not in cards_text,
                          {"hit": gone, "sample": cards_text[:160]})
                layout = canvas.locator(".ed-batch-row").evaluate_all(
                    "nodes => nodes.map(n => {"
                    "  const t = n.querySelector('.ed-batch-time');"
                    "  const r = n.querySelector('.ed-batch-right');"
                    "  const edge = (e, side) => e"
                    "    ? Math.round(e.getBoundingClientRect()[side] * 10) / 10 : null;"
                    "  const badges = Array.from(n.querySelectorAll("
                    "    '.ed-batch-dedupe, .ed-batch-failbadge, .ed-batch-fill'));"
                    "  return {"
                    "    batch: n.getAttribute('data-batch'),"
                    "    time: t ? t.textContent.trim() : '',"
                    "    title: t ? t.getAttribute('title') : '',"
                    "    timeLeft: edge(t, 'left'), timeRight: edge(t, 'right'),"
                    "    ledger: r ? r.textContent.trim() : '',"
                    "    ledgerRight: edge(r, 'right'),"
                    "    badges: badges.map(b => ({"
                    "      text: b.textContent.trim(), right: edge(b, 'right')}))};"
                    "})")
                result["metrics"]["date_column"] = layout
                today_year = time.strftime("%Y")

                def _label(iso: str) -> str:
                    """卡片上该显示的日期：今年内只写月-日，跨年才带年份。"""
                    return iso[5:10] if iso[:4] == today_year else iso[:10]

                expected = {batch: _label(STARTED[index]) for index, batch in enumerate(ids)}
                by_batch = {entry["batch"]: entry for entry in layout}
                check("每张卡都有日期，且只写到「日」（跨年才带年份）",
                      len(layout) == len(ids)
                      and all(by_batch.get(batch, {}).get("time") == expected[batch]
                              for batch in ids),
                      {"got": {b: by_batch.get(b, {}).get("time") for b in ids},
                       "expected": expected})
                def _title(iso: str) -> str:
                    """title 里那一串完整时刻：日期 + 星期 + 时分秒，与库里 started_at 同值。"""
                    day = time.strptime(iso[:10], "%Y-%m-%d")
                    return "开始解析：%s-星期%s-%s" % (
                        iso[:10], "一二三四五六日"[day.tm_wday], iso[11:19])

                titles = {batch: by_batch.get(batch, {}).get("title") for batch in ids}
                check("日期的 title 就是库里那一串开工时刻（到秒，不是建批次时刻）",
                      all(titles[batch] == _title(STARTED[index])
                          for index, batch in enumerate(ids)),
                      {"got": titles,
                       "expected": {b: _title(STARTED[i]) for i, b in enumerate(ids)}})
                rights = [by_batch[b]["timeRight"] for b in ids if b in by_batch]
                check("日期右边缘竖直对齐（同一列，误差 ≤1px）",
                      bool(rights) and max(rights) - min(rights) <= 1,
                      {"right_edges": rights})
                ledger_rights = {b: by_batch[b]["ledgerRight"] for b in ids if b in by_batch}
                check("待审 N/M 与日期同列右对齐，且排在日期左边",
                      bool(ledger_rights)
                      and max(ledger_rights.values()) - min(ledger_rights.values()) <= 1
                      and all(value <= by_batch[b]["timeLeft"]
                              for b, value in ledger_rights.items()),
                      {"ledger_right": ledger_rights,
                       "time_left": {b: by_batch[b]["timeLeft"] for b in ids if b in by_batch}})
                badge_rows = {b: by_batch[b]["badges"] for b in ids
                              if b in by_batch and by_batch[b]["badges"]}
                check("状态徽标都在日期左边（疑重 / 未自动切出）",
                      len(badge_rows) >= 2
                      and all(entry["right"] <= by_batch[batch]["timeLeft"]
                              for batch, entries in badge_rows.items() for entry in entries),
                      badge_rows)
                list_shot = shots / "date-column.png"
                canvas.locator("#edBatches .ed-batch-list").screenshot(path=str(list_shot))
                result["shots"].append(str(list_shot))

                # ---------- 三颗图标按钮 ----------
                icons = canvas.locator(".ed-batch-icon")
                checks_icon = []
                for selector in (".ed-batch-purge", ".btn-delete-batch", ".btn-return-batch"):
                    button = canvas.locator(selector).first
                    button.scroll_into_view_if_needed()
                    box = button.bounding_box() or {}
                    checks_icon.append({
                        "selector": selector,
                        "count": canvas.locator(selector).count(),
                        "aria": button.get_attribute("aria-label"),
                        "title": button.get_attribute("title"),
                        "svg": button.locator("svg.ed-batch-icon").count(),
                        "text": button.evaluate("n => n.textContent.trim()"),
                        "box": [round(box.get("width", 0), 1), round(box.get("height", 0), 1)],
                    })
                check("三颗动作按钮都在、都是 28×28 的可点元素",
                      all(item["count"] >= 1 and item["box"][0] >= 28 and item["box"][1] >= 28
                          for item in checks_icon), checks_icon)
                check("三颗按钮的 aria-label 与 title 都在（悬停 / 读屏都能读）",
                      all(item["aria"] and item["title"] for item in checks_icon), checks_icon)
                check("三颗按钮里都是内联 SVG 图标、没有可见文字",
                      all(item["svg"] == 1 and item["text"] == "" for item in checks_icon)
                      and icons.count() >= len(ids) + 2, {"svg_count": icons.count()})
                check("动作按钮的可点区域 28×28",
                      all(abs(item["box"][0] - 28) <= 1 and abs(item["box"][1] - 28) <= 1
                          for item in checks_icon), checks_icon)
                shot = shots / "after.png"
                page.screenshot(path=str(shot))
                result["shots"].append(str(shot))
                row_shot = shots / "row-icons.png"
                canvas.locator('.ed-batch-row[data-batch="%s"]' % ids[4]).screenshot(
                    path=str(row_shot))
                result["shots"].append(str(row_shot))

                # ---------- 状态徽标 ----------
                fail_badge = canvas.locator('.ed-batch-row[data-batch="%s"] .ed-batch-failbadge'
                                            % ids[1])
                check("「识别未完成 / N 份未自动切出」徽标仍在 DOM",
                      fail_badge.count() == 1 and "未自动切出" in fail_badge.inner_text(),
                      {"text": fail_badge.inner_text() if fail_badge.count() else ""})
                dedupe = canvas.locator('.ed-batch-row[data-batch="%s"] .ed-batch-dedupe' % ids[0])
                check("后台初查徽标仍在 DOM（短文字，完整说明在 title）",
                      dedupe.count() == 1
                      and bool(dedupe.get_attribute("data-dedupe-status"))
                      and bool(dedupe.get_attribute("title")),
                      {"text": dedupe.inner_text() if dedupe.count() else "",
                       "status": dedupe.get_attribute("data-dedupe-status") if dedupe.count() else ""})
                done_row = canvas.locator('.ed-batch-row[data-batch="%s"]' % ids[3])
                check("已审完的卡片仍是灰色、点不动",
                      done_row.get_attribute("data-done") == "true"
                      and float(done_row.evaluate("n => getComputedStyle(n).opacity")) < 1,
                      {"opacity": done_row.evaluate("n => getComputedStyle(n).opacity")})

                # ---------- 排序 / 筛选钮 ----------
                time_btn = canvas.locator('.ed-batch-sort[data-sort="time"]')
                name_btn = canvas.locator('.ed-batch-sort[data-sort="name"]')
                only_btn = canvas.locator(".ed-batch-only-pending")
                check("标题行右端有三颗排序 / 筛选钮",
                      time_btn.count() == 1 and name_btn.count() == 1 and only_btn.count() == 1
                      and time_btn.inner_text().strip().endswith("▼")
                      and "is-active" in (time_btn.get_attribute("class") or "")
                      and "is-active" not in (name_btn.get_attribute("class") or ""),
                      {"time": time_btn.inner_text().strip(),
                       "name": name_btn.inner_text().strip(),
                       "only": only_btn.inner_text().strip()})
                initial = row_order(canvas)
                result["orders"]["initial_time_desc"] = initial
                check("默认按时间降序（新的在前）",
                      initial == [ids[4], ids[3], ids[2], ids[1], ids[0]], {"order": initial})

                name_btn.click()
                page.wait_for_timeout(250)
                by_name = row_order(canvas)
                result["orders"]["name_asc"] = by_name
                check("按名称升序＝拼音序（安徽 < 北京 < 常州 < 大连 < 鄂州）",
                      by_name == ids and "▲" in name_btn.inner_text(),
                      {"order": by_name, "label": name_btn.inner_text().strip()})
                check("只有生效的那颗带高亮类名与箭头，另一颗排序钮没有",
                      "is-active" in (name_btn.get_attribute("class") or "")
                      and "is-active" not in (time_btn.get_attribute("class") or "")
                      and "▲" not in time_btn.inner_text()
                      and "▼" not in time_btn.inner_text(),
                      {"name_class": name_btn.get_attribute("class"),
                       "time_class": time_btn.get_attribute("class"),
                       "time_text": time_btn.inner_text().strip()})
                name_btn.click()
                page.wait_for_timeout(250)
                by_name_desc = row_order(canvas)
                result["orders"]["name_desc"] = by_name_desc
                check("同一颗再点一次反向（名称降序）",
                      by_name_desc == list(reversed(ids)) and "▼" in name_btn.inner_text(),
                      {"order": by_name_desc, "label": name_btn.inner_text().strip()})

                time_btn.click()
                page.wait_for_timeout(250)
                by_time = row_order(canvas)
                result["orders"]["time_desc_again"] = by_time
                check("换到时间：默认降序",
                      by_time == [ids[4], ids[3], ids[2], ids[1], ids[0]],
                      {"order": by_time})
                time_btn.click()
                page.wait_for_timeout(250)
                by_time_asc = row_order(canvas)
                result["orders"]["time_asc"] = by_time_asc
                check("时间再点一次反向（升序）",
                      by_time_asc == ids and "▲" in time_btn.inner_text(),
                      {"order": by_time_asc, "label": time_btn.inner_text().strip()})
                shot_sorted = shots / "sorted-name-then-time.png"
                page.screenshot(path=str(shot_sorted))
                result["shots"].append(str(shot_sorted))

                # ---------- 只看未完成 ----------
                only_btn.click()
                page.wait_for_timeout(250)
                filtered = row_order(canvas)
                result["orders"]["only_pending"] = filtered
                check("点「只看未完成」后已审完的那批从 DOM 里消失（不是挪到末尾）",
                      ids[3] not in filtered and len(filtered) == 4
                      and canvas.locator('.ed-batch-row[data-batch="%s"]' % ids[3]).count() == 0
                      and "is-active" in (only_btn.get_attribute("class") or "")
                      and "✓" in only_btn.inner_text(),
                      {"order": filtered, "label": only_btn.inner_text().strip()})
                shot_filter = shots / "only-pending.png"
                page.screenshot(path=str(shot_filter))
                result["shots"].append(str(shot_filter))
                only_btn.click()
                page.wait_for_timeout(250)
                restored = row_order(canvas)
                result["orders"]["restored"] = restored
                check("再点一次恢复全部",
                      restored == ids and "is-active" not in (only_btn.get_attribute("class") or ""),
                      {"order": restored, "label": only_btn.inner_text().strip()})

                # ---------- 三颗动作按钮的真机点击 ----------
                purge = canvas.locator('.ed-batch-row[data-batch="%s"] .ed-batch-purge' % ids[0])
                purge.click()
                modal = canvas.locator("#epBatchPurgeModal")
                expect(modal).to_be_visible(timeout=20000)
                modal_summary = canvas.locator("#epBatchPurgeSummary").inner_text()
                check("点【剔除重复】弹出确认弹窗",
                      "本批实读" in modal_summary or "扫描" in modal_summary,
                      {"summary": modal_summary})
                canvas.locator("#epBatchPurgeCancel").click()
                expect(modal).to_be_hidden(timeout=10000)

                return_row = canvas.locator('.ed-batch-row[data-batch="%s"] .btn-return-batch' % ids[4])
                return_row.click()
                deadline = time.time() + 20
                while time.time() < deadline and len(result["dialogs"]) < 1:
                    page.wait_for_timeout(100)
                check("点【重新识别】先弹确认（读得到作废 / 留库的账）",
                      bool(result["dialogs"]) and "整批打回" in result["dialogs"][-1],
                      {"dialog": result["dialogs"][-1] if result["dialogs"] else ""})
                deadline = time.time() + 20
                while time.time() < deadline:
                    basket = canvas.locator(".ed-basket-name").all_inner_texts()
                    if any("鄂州市" in name for name in basket):
                        break
                    page.wait_for_timeout(150)
                basket_names = canvas.locator(".ed-basket-name").all_inner_texts()
                check("重新识别真的开始：原卷回到收集框，批次随之撤下",
                      any("鄂州市" in name for name in basket_names)
                      and canvas.locator('.ed-batch-row[data-batch="%s"]' % ids[4]).count() == 0,
                      {"basket": basket_names})

                delete_btn = canvas.locator('.ed-batch-row[data-batch="%s"] .btn-delete-batch' % ids[2])
                delete_btn.click()
                deadline = time.time() + 20
                while time.time() < deadline and len(result["dialogs"]) < 2:
                    page.wait_for_timeout(100)
                check("点【删除批次】先弹确认",
                      len(result["dialogs"]) >= 2 and "确认删除该批次" in result["dialogs"][-1],
                      {"dialogs": result["dialogs"]})
                deadline = time.time() + 20
                while time.time() < deadline:
                    if canvas.locator('.ed-batch-row[data-batch="%s"]' % ids[2]).count() == 0:
                        break
                    page.wait_for_timeout(150)
                check("确认后批次真的没了",
                      canvas.locator('.ed-batch-row[data-batch="%s"]' % ids[2]).count() == 0
                      and canvas.locator(".ed-batch-row").count() == 3,
                      {"rows": canvas.locator(".ed-batch-row").count()})

                # ---------- 持久化 ----------
                name_btn.click()
                page.wait_for_timeout(200)
                only_btn.click()
                page.wait_for_timeout(300)
                page.reload(wait_until="networkidle")
                canvas = open_editor(page)
                expect(canvas.locator(".ed-batch-row").first).to_be_visible(timeout=20000)
                page.wait_for_timeout(600)
                time_btn = canvas.locator('.ed-batch-sort[data-sort="time"]')
                name_btn = canvas.locator('.ed-batch-sort[data-sort="name"]')
                only_btn = canvas.locator(".ed-batch-only-pending")
                after_reload = row_order(canvas)
                result["orders"]["after_reload"] = after_reload
                check("刷新后仍是上次的选择（名称 ▲ + 只看未完成）",
                      "is-active" in (name_btn.get_attribute("class") or "")
                      and "▲" in name_btn.inner_text()
                      and "is-active" in (only_btn.get_attribute("class") or "")
                      and canvas.locator('.ed-batch-row[data-done="true"]').count() == 0,
                      {"name": name_btn.inner_text().strip(),
                       "only": only_btn.inner_text().strip(),
                       "order": after_reload,
                       "rows": canvas.locator(".ed-batch-row").count()})
                draft_key = page.evaluate(
                    "() => Object.keys(localStorage).find(k => k.indexOf('batch_view') >= 0)")
                draft_raw = page.evaluate(
                    "k => (k ? localStorage.getItem(k) : null)", draft_key)
                result["metrics"]["draft_key"] = draft_key
                result["metrics"]["draft_raw"] = draft_raw
                check("排序 / 筛选状态落在宿主草稿里（localStorage 实值）",
                      bool(draft_key) and bool(draft_raw)
                      and '"filter":"pending"' in draft_raw.replace(" ", "")
                      and '"key":"name"' in draft_raw.replace(" ", ""),
                      {"key": draft_key, "raw": draft_raw})

                shot = shots / "after-restored.png"
                page.screenshot(path=str(shot))
                result["shots"].append(str(shot))

            external = [url for url in result["requests"]
                        if not url.startswith(base) and not url.startswith("data:")
                        and not url.startswith("blob:") and not url.startswith("about:")]
            result["external_requests"] = external
            check("无外部请求（图标全内联 SVG，不引 CDN / 图标库）", not external,
                  {"external": external[:5], "total_requests": len(result["requests"])})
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
    print(wire.dumps({"tag": tag, "mode": mode, "passed": passed, "total": total,
                      "error": result.get("error"), "heights": result["heights"],
                      "orders": result["orders"], "report": str(report)},
                     ensure_ascii=False))
    for entry in result["checks"]:
        if not entry["ok"]:
            print("FAIL:", entry["name"], wire.dumps(entry["detail"], ensure_ascii=False)[:400])
    return 0 if passed == total and total > 0 and not result.get("error") else 1


if __name__ == "__main__":
    raise SystemExit(main())
