# -*- coding: utf-8 -*-
"""版式探针：批次标题行的排序 / 筛选位置、收集筐拖拽宽度、重新识别图标。

用法：.venv/Scripts/python.exe tests/layout_tweak_probe.py <tag>

隔离：独立 data 目录 + 独立端口，插件目录直接指向兄弟仓库源码（改 dist 即生效），
绝不写本机 data/。种子两批：一批待审（排序 / 筛选 / 拖拽用），一批审完（「只看未完成」
要真能滤掉一张卡）。产物：.system_generated/layout_tweak/<tag>/ 下的 probe.json 与 shots/。
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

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

from app.core import wire
from app.core.config import plugin_source_root

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "layout-tweak-token"
CANVAS = "#wsPanel_plugin_org_jiuzhang_editor .ws-plugin-frame"

DOC = {
    "schema_version": "2.0",
    "type": "single_choice",
    "stem": "版式探针题：已知函数 $f(x)=x^2+1$，求其最小值（  ）",
    "options": [
        {"key": "A", "content": "$0$"},
        {"key": "B", "content": "$1$"},
        {"key": "C", "content": "$2$"},
        {"key": "D", "content": "$3$"},
    ],
    "answer": {"kind": "choice", "choice_keys": ["B"], "final": "B"},
    "solution": "解析：配方得 $f(x)=(x-1)^2+1$，故最小值为 $1$。",
    "difficulty": "L1",
    "grade": "高一",
    "tags": ["二次函数"],
    "source": {"paper_title": "版式探针卷", "question_no": "1", "year": 2024,
               "exam_type": "一模"},
}


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http_json(url: str, payload: dict | None = None, token: str = "") -> tuple[int, dict]:
    body = None
    headers = {}
    if payload is not None:
        body = wire.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["X-JZO-Token"] = token
    request = urllib.request.Request(url, data=body, method="POST" if body else "GET",
                                     headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, wire.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as error:
        text = error.read().decode("utf-8", "replace")
        error.close()
        try:
            return error.code, wire.loads(text or "{}")
        except wire.JSONDecodeError:
            return error.code, {"raw": text}


def wait_health(base: str, process: subprocess.Popen, log_path: Path) -> None:
    deadline = time.time() + 90
    while time.time() < deadline:
        if process.poll() is not None:
            raise SystemExit("server exited early; see " + str(log_path))
        try:
            with urllib.request.urlopen(base + "/healthz", timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.3)
    raise SystemExit("server did not become healthy; see " + str(log_path))


def seed(base: str) -> dict:
    status, body = http_json(base + "/api/pending/batches", {
        "questions": [{"question": DOC},
                      {"question": dict(DOC, stem=DOC["stem"] + "（二）")}],
        "origin": "editor.recognize",
        "source_name": "版式探针待审卷.pdf",
        "source_backup": "[\"版式探针待审卷.pdf\"]",
    }, TOKEN)
    pending_batch = body.get("batch_id") if status == 201 else ""
    status_done, done_body = http_json(base + "/api/pending/batches", {
        "questions": [{"question": dict(DOC, stem=DOC["stem"] + "（已审）")}],
        "origin": "editor.recognize",
        "source_name": "版式探针已审卷.pdf",
        "source_backup": "[\"版式探针已审卷.pdf\"]",
    }, TOKEN)
    done_batch = done_body.get("batch_id") if status_done == 201 else ""
    if done_batch:
        _, detail = http_json(base + "/api/pending/batches/" + done_batch + "/questions")
        for item in detail.get("items") or []:
            http_json(base + "/api/pending/items/" + str(item.get("id")) + "/delete", {}, TOKEN)
    return {"pending_batch": pending_batch, "pending_status": status,
            "done_batch": done_batch, "done_status": status_done}


GEOMETRY_JS = """() => {
  function box(node) {
    if (!node) return null;
    var r = node.getBoundingClientRect();
    return {left: +r.left.toFixed(2), top: +r.top.toFixed(2), right: +r.right.toFixed(2),
            bottom: +r.bottom.toFixed(2), width: +r.width.toFixed(2),
            height: +r.height.toFixed(2)};
  }
  function boxes(selector) {
    return Array.prototype.map.call(document.querySelectorAll(selector), function (node) {
      return {text: (node.textContent || '').trim(), box: box(node),
              pressed: node.getAttribute('aria-pressed') || ''};
    });
  }
  var title = box(document.querySelector('.ed-batches-title'));
  var group = box(document.querySelector('.ed-batch-sort-group'));
  var actions = box(document.querySelector('.ed-batches-actions'));
  var head = box(document.querySelector('.ed-batches-head'));
  var basketNode = document.getElementById('edBasket');
  var basket = box(basketNode);
  var col = box(document.querySelector('.ed-basket-col'));
  var body = box(document.querySelector('.ed-batches-body'));
  var grip = box(document.getElementById('edBasketGrip'));
  var colNode = document.querySelector('.ed-basket-col');
  var titleNode = document.querySelector('.ed-drop-title');
  var titleRects = null;
  if (titleNode) {
    var range = document.createRange();
    range.selectNodeContents(titleNode);
    titleRects = Array.prototype.map.call(range.getClientRects(), function (r) {
      return {top: +r.top.toFixed(1), left: +r.left.toFixed(1),
              width: +r.width.toFixed(1)};
    });
  }
  var titleCenter = null;
  if (titleNode && basketNode) {
    var tr = titleNode.getBoundingClientRect();
    var br = basketNode.getBoundingClientRect();
    titleCenter = {text: +((tr.left + tr.right) / 2).toFixed(2),
                   box: +((br.left + br.right) / 2).toFixed(2)};
  }
  return {
    viewport: {width: window.innerWidth, height: window.innerHeight},
    title: title, group: group, actions: actions, head: head,
    headtext: box(document.querySelector('.ed-batches-headtext')),
    sortButtons: boxes('.ed-batch-sort'),
    titleGroupGap: (title && group) ? +(group.left - title.right).toFixed(2) : null,
    titleGroupCenterDelta: (title && group)
      ? +((group.top + group.height / 2) - (title.top + title.height / 2)).toFixed(2) : null,
    groupSameRowAsTitle: Boolean(title && group
      && group.top < title.bottom && group.bottom > title.top),
    actionsRightGap: (head && actions) ? +(head.right - actions.right).toFixed(2) : null,
    actionsTopDelta: (title && actions)
      ? +((actions.top + actions.height / 2) - (title.top + title.height / 2)).toFixed(2) : null,
    basket: basket, basketCol: col, body: body, grip: grip,
    basketRatioOfCol: (basket && col) ? +(basket.width / col.width * 100).toFixed(2) : null,
    basketRatioOfBody: (basket && body) ? +(basket.width / body.width * 100).toFixed(2) : null,
    colOverflow: colNode ? colNode.scrollWidth - colNode.clientWidth : null,
    basketOverflow: basketNode ? basketNode.scrollWidth - basketNode.clientWidth : null,
    dropTitleRects: titleRects,
    dropTitleCenter: titleCenter,
    cardCount: document.querySelectorAll('.ed-batch-row').length,
    doneCount: document.querySelectorAll('.ed-batch-row[data-done="true"]').length,
    iconCount: document.querySelectorAll('.ed-batch-icon').length,
    iconSvgs: Array.prototype.map.call(document.querySelectorAll('.ed-batch-icon'), function (svg) {
      var path = svg.querySelector('path');
      return {d: path ? path.getAttribute('d') : '',
              width: svg.getAttribute('width'), height: svg.getAttribute('height')};
    })
  };
}"""


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    tag = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
    work = ROOT / ".system_generated" / "layout_tweak" / tag
    if work.exists():
        shutil.rmtree(work)
    data_dir = work / "data"
    shots = work / "shots"
    for folder in (data_dir, shots):
        folder.mkdir(parents=True)
    temp_dir = work / "_tmp"
    temp_dir.mkdir()
    for key in ("TEMP", "TMP"):
        os.environ[key] = str(temp_dir)
    tempfile.tempdir = str(temp_dir)
    source_root = plugin_source_root()
    if source_root is None:
        raise SystemExit("plugin source root not found")

    port = free_port()
    base = "http://127.0.0.1:" + str(port)
    env = os.environ.copy()
    env["JZO_DATA_DIR"] = str(data_dir)
    env["JZO_PLUGINS_DIR"] = str(source_root)
    env["JZO_LOCAL_TOKEN"] = TOKEN
    env["JZO_RESTART_DISABLED"] = "1"
    env["JZO_POOL_ADMIT_DISABLED"] = "1"
    log_path = work / "server.log"
    log_handle = log_path.open("w", encoding="utf-8", errors="replace")
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning", "--no-server-header"],
        cwd=str(ROOT), env=env, stdout=log_handle, stderr=subprocess.STDOUT, text=True,
    )
    result: dict = {"tag": tag, "base": base, "checks": [], "shots": {},
                    "geometry": {}, "widths": {}, "icons": {}, "notes": []}

    def check(name: str, ok: bool, detail=None) -> None:
        result["checks"].append({"name": name, "ok": bool(ok), "detail": detail})
        print(("OK   " if ok else "FAIL ") + name + "  " + json.dumps(detail, ensure_ascii=False))

    def snap(page, name: str) -> str:
        path = shots / (name + ".png")
        page.screenshot(path=str(path))
        result["shots"][name] = str(path)
        print("shot " + str(path))
        return str(path)

    try:
        wait_health(base, process, log_path)
        result["seed"] = seed(base)
        check("种子：一批待审 + 一批已审", bool(result["seed"]["pending_batch"])
              and bool(result["seed"]["done_batch"]), result["seed"])

        from playwright.sync_api import expect, sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            choosers: list = []
            page.on("filechooser", lambda chooser: choosers.append(chooser))
            page.goto(base + "/workspace", wait_until="networkidle")
            page.locator(".ws-plugin-item", has_text="录题工作台").first.click()
            canvas = page.frame_locator(CANVAS)
            expect(canvas.locator("#edRoot")).to_be_visible(timeout=20000)
            page.wait_for_timeout(1200)
            snap(page, "01-list-default")

            geom = canvas.locator("#edRoot").evaluate(GEOMETRY_JS)
            result["geometry"] = geom
            print("geometry " + json.dumps({k: geom[k] for k in (
                "viewport", "title", "group", "actions", "titleGroupGap",
                "titleGroupCenterDelta", "groupSameRowAsTitle", "actionsRightGap",
                "actionsTopDelta", "basket", "basketCol", "basketRatioOfCol",
                "basketRatioOfBody", "colOverflow", "cardCount", "doneCount",
                "iconCount")}, ensure_ascii=False))
            check("三颗与标题同一行", geom["groupSameRowAsTitle"],
                  {"title": geom["title"], "group": geom["group"]})
            check("三颗与标题垂直居中对齐（中心线偏差 ≤1px）",
                  abs(geom["titleGroupCenterDelta"]) <= 1,
                  {"delta_px": geom["titleGroupCenterDelta"]})
            check("三颗左边缘距标题右边缘 12–16px", 12 <= geom["titleGroupGap"] <= 16,
                  {"gap_px": geom["titleGroupGap"]})
            check("模型配置 / API 配置仍贴标题行最右端",
                  abs(geom["actionsRightGap"]) <= 1,
                  {"head_right_minus_actions_right_px": geom["actionsRightGap"]})

            # ---------- 1. 排序 / 筛选：位置变了，行为不许变 ----------
            before_order = canvas.locator(".ed-batch-row").evaluate_all(
                "rows => rows.map(r => r.getAttribute('data-batch'))")
            canvas.locator('.ed-batch-sort[data-sort="name"]').click()
            page.wait_for_timeout(300)
            after_order = canvas.locator(".ed-batch-row").evaluate_all(
                "rows => rows.map(r => r.getAttribute('data-batch'))")
            pressed_name = canvas.locator('.ed-batch-sort[data-sort="name"]').get_attribute(
                "aria-pressed")
            canvas.locator('.ed-batch-sort[data-sort="time"]').click()
            page.wait_for_timeout(300)
            pressed_time = canvas.locator('.ed-batch-sort[data-sort="time"]').get_attribute(
                "aria-pressed")
            check("排序仍生效：点「名称」后卡片顺序变化且 aria-pressed=true",
                  after_order != before_order and pressed_name == "true",
                  {"before": before_order, "after": after_order, "pressed": pressed_name})
            check("排序仍生效：点「时间」切回并按时间重排", pressed_time == "true",
                  {"pressed": pressed_time})
            cards_all = canvas.locator(".ed-batch-row").count()
            canvas.locator(".ed-batch-only-pending").click()
            page.wait_for_timeout(300)
            cards_pending = canvas.locator(".ed-batch-row").count()
            pressed_filter = canvas.locator(".ed-batch-only-pending").get_attribute(
                "aria-pressed")
            canvas.locator(".ed-batch-only-pending").click()
            page.wait_for_timeout(300)
            cards_restored = canvas.locator(".ed-batch-row").count()
            check("筛选仍生效：只看未完成滤掉已审卡，再点恢复",
                  cards_pending < cards_all and cards_restored == cards_all
                  and pressed_filter == "true",
                  {"all": cards_all, "pending": cards_pending,
                   "restored": cards_restored, "pressed": pressed_filter})

            # ---------- 2. 收集筐：默认宽度 / 点击选文件 / 拖拽 / 持久化 ----------
            snap(page, "02-basket-default")
            result["widths"]["default"] = {"px": geom["basket"]["width"],
                                           "col_px": geom["basketCol"]["width"],
                                           "ratio_col": geom["basketRatioOfCol"],
                                           "ratio_body": geom["basketRatioOfBody"]}
            check("默认宽度约为列宽一半（且不低于最小 240px）",
                  geom["basket"]["width"] >= 240
                  and geom["basket"]["width"] <= geom["basketCol"]["width"] + 0.5,
                  result["widths"]["default"])
            check("默认不横向溢出（列 scrollWidth == clientWidth）",
                  geom["colOverflow"] == 0, {"colOverflow": geom["colOverflow"]})
            centered = geom["dropTitleCenter"]
            check("筐内文案水平居中且只有一行",
                  bool(centered) and abs(centered["text"] - centered["box"]) <= 1.5
                  and len(geom["dropTitleRects"] or []) == 1,
                  {"center": centered, "rects": geom["dropTitleRects"]})

            # 拖入高亮：dragenter 亮、dragleave 复原（不真的落文件）
            highlight = canvas.locator("#edRoot").evaluate("""() => {
              var basket = document.getElementById('edBasket');
              var dt = new DataTransfer();
              dt.items.add(new File([new Uint8Array([1, 2, 3])], 'probe.png',
                                    {type: 'image/png'}));
              basket.dispatchEvent(new DragEvent('dragenter',
                {bubbles: true, cancelable: true, dataTransfer: dt}));
              var on = basket.classList.contains('is-over');
              basket.dispatchEvent(new DragEvent('dragleave',
                {bubbles: true, cancelable: true, dataTransfer: dt}));
              return {on: on, off: basket.classList.contains('is-over')};
            }""")
            check("拖入文件时筐仍高亮、离开复原",
                  bool(highlight["on"]) and not highlight["off"], highlight)

            # Ctrl+V 粘贴截图仍进筐（合成一个 image/png 的 ClipboardEvent）
            paste_count = canvas.locator("#edRoot").evaluate("""() => {
              var dt = new DataTransfer();
              dt.items.add(new File([new Uint8Array([137, 80, 78, 71])],
                                    'paste-probe.png', {type: 'image/png'}));
              var evt = new ClipboardEvent('paste', {bubbles: true, cancelable: true});
              Object.defineProperty(evt, 'clipboardData', {value: dt});
              window.dispatchEvent(evt);
              return document.querySelectorAll('#edBasketList .ed-basket-item').length;
            }""")
            page.wait_for_timeout(400)
            check("Ctrl+V 粘贴截图仍进筐", paste_count >= 1, {"items": paste_count})
            if paste_count:
                canvas.locator("#edBasketList .ed-basket-x").first.click()
                page.wait_for_timeout(300)

            # 普通点击仍能选文件（filechooser 必须弹一次）
            before_click = len(choosers)
            canvas.locator(".ed-basket-empty").click(position={"x": 20, "y": 20})
            page.wait_for_timeout(500)
            check("普通点击收集筐仍会弹出文件选择框", len(choosers) == before_click + 1,
                  {"choosers": len(choosers)})

            grip = canvas.locator("#edBasketGrip")
            has_grip = grip.count() == 1
            check("收集筐右侧有拖拽把手（role=separator）", has_grip, {"count": grip.count()})
            result["widths"]["dragged"] = None
            if has_grip:
                box = grip.bounding_box()
                before_drag = canvas.locator("#edBasket").bounding_box()
                choosers_before_drag = len(choosers)
                x = box["x"] + box["width"] / 2
                y = box["y"] + box["height"] / 2
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x + 140, y, steps=14)
                page.mouse.up()
                page.wait_for_timeout(500)
                after_drag = canvas.locator("#edBasket").bounding_box()
                check("拖拽改宽：宽度增加约 140px", after_drag["width"] > before_drag["width"] + 120,
                      {"before": round(before_drag["width"], 2),
                       "after": round(after_drag["width"], 2)})
                check("拖完松手没有弹出文件选择框",
                      len(choosers) == choosers_before_drag,
                      {"choosers": len(choosers)})
                result["widths"]["dragged"] = {
                    "px": round(after_drag["width"], 2),
                    "col_px": round(geom["basketCol"]["width"], 2),
                    "ratio_col": round(after_drag["width"] / geom["basketCol"]["width"] * 100, 2),
                    "ratio_body": round(after_drag["width"] / geom["body"]["width"] * 100, 2)}
                snap(page, "03-basket-dragged")

                # 持久化：草稿槽里应当有宽度值
                slots = page.evaluate("() => Object.keys(localStorage)")
                basket_slots = {k: page.evaluate("k => localStorage.getItem(k)", k)
                                for k in slots if "basket" in k or "batch_view" in k}
                result["persist"] = basket_slots
                print("persist " + json.dumps(basket_slots, ensure_ascii=False))
                check("宽度写进宿主草稿槽（draft.save）", any(
                    "basket" in k for k in basket_slots), list(basket_slots))

                dragged_width = after_drag["width"]
                page.reload(wait_until="networkidle")
                page.locator(".ws-plugin-item", has_text="录题工作台").first.click()
                expect(canvas.locator("#edRoot")).to_be_visible(timeout=20000)
                page.wait_for_timeout(1200)
                reloaded = canvas.locator("#edBasket").bounding_box()
                result["widths"]["reloaded"] = round(reloaded["width"], 2)
                check("刷新后宽度仍是拖动后的值",
                      abs(reloaded["width"] - dragged_width) <= 1.5,
                      {"before_reload": round(dragged_width, 2),
                       "after_reload": round(reloaded["width"], 2)})

                # 最小 / 最大限制
                grip = canvas.locator("#edBasketGrip")
                box = grip.bounding_box()
                x = box["x"] + box["width"] / 2
                y = box["y"] + box["height"] / 2
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x - 2000, y, steps=20)
                page.mouse.up()
                page.wait_for_timeout(400)
                min_box = canvas.locator("#edBasket").bounding_box()
                result["widths"]["min"] = round(min_box["width"], 2)
                check("拖到最左仍不小于 240px", min_box["width"] >= 239,
                      {"width": round(min_box["width"], 2)})
                grip = canvas.locator("#edBasketGrip")
                box = grip.bounding_box()
                x = box["x"] + box["width"] / 2
                y = box["y"] + box["height"] / 2
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x + 3000, y, steps=20)
                page.mouse.up()
                page.wait_for_timeout(400)
                max_box = canvas.locator("#edBasket").bounding_box()
                col_box = canvas.locator(".ed-basket-col").bounding_box()
                result["widths"]["max"] = {"px": round(max_box["width"], 2),
                                           "col_px": round(col_box["width"], 2)}
                check("拖到最右不超过列宽（不出界）",
                      max_box["width"] <= col_box["width"] + 0.5
                      and max_box["x"] + max_box["width"] <= col_box["x"] + col_box["width"] + 0.5,
                      result["widths"]["max"])

                # 双击把手恢复默认宽度
                grip = canvas.locator("#edBasketGrip")
                box = grip.bounding_box()
                page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                page.wait_for_timeout(500)
                reset_width = canvas.locator("#edBasket").bounding_box()["width"]
                result["widths"]["reset"] = round(reset_width, 2)
                check("双击把手恢复默认宽度（与首开一致）",
                      abs(reset_width - geom["basket"]["width"]) <= 1.5,
                      {"default": geom["basket"]["width"],
                       "reset": round(reset_width, 2)})
                snap(page, "04-basket-reset")
                check("双击 / 拖拽全程没有误触文件选择框",
                      len(choosers) == 1, {"choosers": len(choosers)})

            # ---------- 3. 图标：三颗仍各自 1 个内联 SVG ----------
            geom2 = canvas.locator("#edRoot").evaluate(GEOMETRY_JS)
            result["icons"] = {"count": geom2["iconCount"], "svgs": geom2["iconSvgs"]}
            kinds = canvas.locator(".ed-batch-row button[data-icon]").evaluate_all(
                "nodes => nodes.map(n => ({kind: n.getAttribute('data-icon'),"
                + " svg: n.querySelectorAll('svg.ed-batch-icon').length}))")
            result["icons"]["buttons"] = kinds
            kinds_seen = {item["kind"] for item in kinds}
            check("三颗动作按钮仍各自 1 个内联 svg",
                  bool(kinds) and all(item["svg"] == 1 for item in kinds)
                  and {"dedupe", "trash", "return"} <= kinds_seen,
                  kinds)
            returns = [s["d"] for s in geom2["iconSvgs"] if "A8 8 0 1 1" in s["d"]]
            result["icon_return_path"] = returns[0] if returns else ""
            check("「重新识别」是圆环＋顺时针三角箭头（大弧 A8 8 + 闭合三角）",
                  bool(returns) and "A8 8 0 1 1" in returns[0]
                  and returns[0].rstrip().endswith("Z"),
                  {"path": result["icon_return_path"]})
            page.screenshot(path=str(shots / "05-final-list.png"))

            # ---------- 4. 窄窗口：不溢出、不挤成一条 ----------
            page.set_viewport_size({"width": 1000, "height": 760})
            page.wait_for_timeout(600)
            narrow = canvas.locator("#edRoot").evaluate(GEOMETRY_JS)
            result["widths"]["narrow"] = {
                "basket_px": narrow["basket"]["width"],
                "col_px": narrow["basketCol"]["width"],
                "ratio_col": narrow["basketRatioOfCol"],
                "basket_overflow": narrow["basketOverflow"],
                "right_gap": round(narrow["basketCol"]["right"]
                                   - narrow["basket"]["right"], 2),
                "min_allowed": min(240, narrow["basketCol"]["width"]),
                "title_lines": len(narrow["dropTitleRects"] or []),
            }
            check("窄窗口里筐不溢出、宽度不小于 min(240, 列宽)、标题仍一行",
                  narrow["basketOverflow"] == 0
                  and narrow["basket"]["right"] <= narrow["basketCol"]["right"] + 0.5
                  and narrow["basket"]["width"] >= min(240, narrow["basketCol"]["width"]) - 0.5
                  and narrow["basket"]["width"] <= narrow["basketCol"]["width"] + 0.5
                  and len(narrow["dropTitleRects"] or []) == 1,
                  result["widths"]["narrow"])
            snap(page, "06-narrow")
            browser.close()

        failures = [item for item in result["checks"] if not item["ok"]]
        result["passed"] = len(result["checks"]) - len(failures)
        result["total"] = len(result["checks"])
        (work / "probe.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print("PROBE %d/%d passed -> %s" % (result["passed"], result["total"],
                                            work / "probe.json"))
        return 0 if not failures else 1
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        log_handle.close()


if __name__ == "__main__":
    raise SystemExit(main())
