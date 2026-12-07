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
  var bodyNode = document.getElementById('edBatchesBody');
  var body = box(bodyNode);
  var left = box(document.getElementById('edBatchCol'));
  var right = box(document.getElementById('edBasketCol'));
  var basketNode = document.getElementById('edBasket');
  var basket = box(basketNode);
  var split = box(document.getElementById('edBatchSplit'));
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
  var total = (left && right) ? +(left.width + right.width).toFixed(2) : null;
  var gapCenter = (left && right) ? +((left.right + right.left) / 2).toFixed(2) : null;
  var splitCenter = split ? +((split.left + split.right) / 2).toFixed(2) : null;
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
    body: body, left: left, right: right, basket: basket, split: split,
    total: total,
    leftRatio: total ? +(left.width / total).toFixed(4) : null,
    rightRatio: total ? +(right.width / total).toFixed(4) : null,
    basketFillsRight: Boolean(basket && right)
      && Math.abs(basket.width - right.width) <= 0.5
      && Math.abs(basket.left - right.left) <= 0.5
      && Math.abs(basket.right - right.right) <= 0.5,
    splitCentered: (splitCenter != null && gapCenter != null)
      ? Math.abs(splitCenter - gapCenter) <= 1 : false,
    splitFullHeight: Boolean(split && body)
      && Math.abs(split.top - body.top) <= 0.5
      && Math.abs(split.bottom - body.bottom) <= 0.5,
    gridColumns: bodyNode ? getComputedStyle(bodyNode).gridTemplateColumns : '',
    bodyOverflow: bodyNode ? bodyNode.scrollWidth - bodyNode.clientWidth : null,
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
                "actionsTopDelta", "body", "left", "right", "basket", "split",
                "total", "leftRatio", "rightRatio", "splitCentered",
                "splitFullHeight", "cardCount", "doneCount", "iconCount")},
                ensure_ascii=False))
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

            # ---------- 2. 两栏分栏拖动：默认 / 偏左 / 偏右 / 极限 / 复位 / 持久化 ----------
            snap(page, "02-split-default")

            def metric(g):
                return {"left_px": g["left"]["width"], "right_px": g["right"]["width"],
                        "total_px": g["total"], "basket_px": g["basket"]["width"],
                        "left_ratio": g["leftRatio"], "right_ratio": g["rightRatio"],
                        "grid": g["gridColumns"]}

            def drag_split(dx):
                handle = canvas.locator("#edBatchSplit").bounding_box()
                x = handle["x"] + handle["width"] / 2
                y = handle["y"] + min(handle["height"] / 2, 180)
                page.mouse.move(x, y)
                page.mouse.down()
                page.mouse.move(x + dx, y, steps=24)
                page.mouse.up()
                page.wait_for_timeout(450)
                return canvas.locator("#edRoot").evaluate(GEOMETRY_JS)

            base = geom
            base_total = base["total"]
            result["widths"]["default"] = metric(base)
            check("默认比例仍是 1.618:1（左 61.8% / 右 38.2%）",
                  0.61 <= base["leftRatio"] <= 0.63,
                  {"left_ratio": base["leftRatio"], "right_ratio": base["rightRatio"]})
            check("收集筐填满右栏（宽/左/右三边与右栏重合）",
                  base["basketFillsRight"], {"basket": base["basket"], "right": base["right"]})
            check("分隔条落在两栏缝隙正中且贯穿整个内容高度",
                  base["splitCentered"] and base["splitFullHeight"],
                  {"split": base["split"], "body": base["body"],
                   "left": base["left"], "right": base["right"]})
            check("默认无横向溢出", base["bodyOverflow"] == 0 and base["basketOverflow"] == 0,
                  {"body": base["bodyOverflow"], "basket": base["basketOverflow"]})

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
            choosers_before_drag = len(choosers)
            canvas.locator(".ed-basket-empty").click(position={"x": 20, "y": 20})
            page.wait_for_timeout(500)
            check("普通点击收集筐仍会弹出文件选择框", len(choosers) == choosers_before_drag + 1,
                  {"choosers": len(choosers)})
            choosers_before_drag = len(choosers)

            # 偏左：分隔条左移 260px → 左栏变窄、右栏变宽
            shifted_left = drag_split(-260)
            result["widths"]["shift_left"] = metric(shifted_left)
            snap(page, "03-split-left")
            check("分隔条左移：左栏变窄约 260px、右栏等量变宽，总宽不变",
                  abs(shifted_left["left"]["width"] - (base["left"]["width"] - 260)) <= 2
                  and abs(shifted_left["right"]["width"] - (base["right"]["width"] + 260)) <= 2
                  and abs(shifted_left["total"] - base_total) <= 0.5,
                  result["widths"]["shift_left"])
            check("偏左时收集筐仍填满右栏", shifted_left["basketFillsRight"],
                  {"basket": shifted_left["basket"], "right": shifted_left["right"]})

            # 偏右：分隔条右移 500px → 左栏变宽、右栏变窄
            shifted_right = drag_split(500)
            result["widths"]["shift_right"] = metric(shifted_right)
            snap(page, "04-split-right")
            check("分隔条右移：左栏变宽约 500px、右栏等量变窄，总宽不变",
                  abs(shifted_right["left"]["width"] - (shifted_left["left"]["width"] + 500)) <= 2
                  and abs(shifted_right["right"]["width"] - (shifted_left["right"]["width"] - 500)) <= 2
                  and abs(shifted_right["total"] - base_total) <= 0.5,
                  result["widths"]["shift_right"])
            check("偏右时收集筐仍填满右栏", shifted_right["basketFillsRight"],
                  {"basket": shifted_right["basket"], "right": shifted_right["right"]})

            # 极限：拖到最左（左栏 260 下限）
            min_left = drag_split(-4000)
            result["widths"]["min_left"] = metric(min_left)
            check("拖到最左：左栏不小于 260px、右栏不小于 240px，总宽不变",
                  min_left["left"]["width"] >= 259.5
                  and min_left["right"]["width"] >= 239.5
                  and abs(min_left["total"] - base_total) <= 0.5,
                  result["widths"]["min_left"])
            check("拖到最左：收集筐仍填满右栏", min_left["basketFillsRight"],
                  {"basket": min_left["basket"], "right": min_left["right"]})

            # 极限：拖到最右（右栏 240 下限）
            min_right = drag_split(6000)
            result["widths"]["min_right"] = metric(min_right)
            check("拖到最右：右栏不小于 240px、左栏不小于 260px，总宽不变",
                  min_right["right"]["width"] >= 239.5
                  and min_right["left"]["width"] >= 259.5
                  and abs(min_right["total"] - base_total) <= 0.5,
                  result["widths"]["min_right"])
            check("拖到最右：收集筐仍填满右栏", min_right["basketFillsRight"],
                  {"basket": min_right["basket"], "right": min_right["right"]})

            # 双击复位默认比例
            handle = canvas.locator("#edBatchSplit").bounding_box()
            page.mouse.dblclick(handle["x"] + handle["width"] / 2,
                                handle["y"] + min(handle["height"] / 2, 180))
            page.wait_for_timeout(500)
            reset = canvas.locator("#edRoot").evaluate(GEOMETRY_JS)
            result["widths"]["reset"] = metric(reset)
            snap(page, "05-split-reset")
            check("双击分隔条恢复默认比例（与首开同宽）",
                  abs(reset["left"]["width"] - base["left"]["width"]) <= 1.5
                  and abs(reset["right"]["width"] - base["right"]["width"]) <= 1.5,
                  {"default": metric(base), "reset": metric(reset)})

            # 窄窗口：按比例收，收集筐仍填满右栏、不出界
            page.set_viewport_size({"width": 1200, "height": 800})
            page.wait_for_timeout(700)
            narrow = canvas.locator("#edRoot").evaluate(GEOMETRY_JS)
            result["widths"]["narrow"] = metric(narrow)
            result["widths"]["narrow"]["basket_overflow"] = narrow["basketOverflow"]
            result["widths"]["narrow"]["body_overflow"] = narrow["bodyOverflow"]
            check("窄窗口里两栏仍守下限、收集筐仍填满右栏、无横向溢出",
                  narrow["left"]["width"] >= 259.5
                  and narrow["right"]["width"] >= 239.5
                  and narrow["basketFillsRight"] and narrow["basketOverflow"] == 0
                  and narrow["bodyOverflow"] == 0,
                  result["widths"]["narrow"])
            snap(page, "06-narrow")
            page.set_viewport_size({"width": 1920, "height": 1080})
            page.wait_for_timeout(700)
            restored = canvas.locator("#edRoot").evaluate(GEOMETRY_JS)
            result["widths"]["restored_wide"] = metric(restored)
            check("窗口拉回原宽后回到用户比例（下限夹住不吞掉比例）",
                  abs(restored["left"]["width"] - base["left"]["width"]) <= 1.5,
                  {"default": metric(base), "restored": metric(restored)})

            # 比例持久化：拖到 0.73 左右，刷新后按比例还原
            persisted = drag_split(150)
            slots = page.evaluate("() => Object.keys(localStorage)")
            split_slots = {k: page.evaluate("k => localStorage.getItem(k)", k)
                           for k in slots if "batch_split" in k}
            result["persist"] = split_slots
            print("persist " + json.dumps(split_slots, ensure_ascii=False))
            stored = 0.0
            for text in split_slots.values():
                try:
                    stored = float(json.loads(text).get("value", {}).get("ratio") or 0)
                except (ValueError, TypeError, json.JSONDecodeError):
                    stored = 0.0
            check("比例写进宿主草稿槽（存 ratio，不存像素）",
                  bool(split_slots) and abs(stored - persisted["leftRatio"]) <= 0.01,
                  {"stored_ratio": stored, "live_ratio": persisted["leftRatio"]})
            dragged_left = persisted["left"]["width"]

            page.reload(wait_until="networkidle")
            page.locator(".ws-plugin-item", has_text="录题工作台").first.click()
            expect(canvas.locator("#edRoot")).to_be_visible(timeout=20000)
            page.wait_for_timeout(1200)
            reloaded = canvas.locator("#edRoot").evaluate(GEOMETRY_JS)
            result["widths"]["reloaded"] = metric(reloaded)
            snap(page, "07-split-reloaded")
            check("刷新后比例还原（左栏宽与拖动后一致）",
                  abs(reloaded["left"]["width"] - dragged_left) <= 1.5
                  and abs(reloaded["leftRatio"] - persisted["leftRatio"]) <= 0.005,
                  {"before_reload": metric(persisted), "after_reload": metric(reloaded)})
            check("拖分隔条 / 双击全程没有误触文件选择框",
                  len(choosers) == choosers_before_drag,
                  {"choosers": len(choosers)})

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
