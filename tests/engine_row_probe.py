# -*- coding: utf-8 -*-
"""引擎行搬迁探针：两个引擎下拉搬到批次标题行、排在【模型配置 / API 配置】左侧。

用法：.venv/Scripts/python.exe tests/engine_row_probe.py <tag>

隔离：独立 data 目录＋独立端口＋**插件源目录的副本**（脚本每次运行现拷 dist/backend，
models/ 用硬链接挂载，避免 models.prefs_save 写脏真实插件仓）。产物：
.system_generated/engine_row/<tag>/probe.json 与 shots/。

判据：同一行内四控件的垂直中心差、引擎组与按钮组左右次序与间距、标签小灰字、
收集筐顶边、窄窗换行、下拉选项与选中值快照、真实切换一次的落地值。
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
TOKEN = "engine-row-token"
CANVAS = "#wsPanel_plugin_org_jiuzhang_editor .ws-plugin-frame"
EDITOR_ID = "org.jiuzhang.editor"

DOC = {
    "schema_version": "2.0",
    "type": "single_choice",
    "stem": "引擎行探针题：已知函数 $f(x)=x^2+1$，求其最小值（  ）",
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
    "source": {"paper_title": "引擎行探针卷", "question_no": "1", "year": 2024,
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


def stage_plugin(src: Path, dest: Path) -> Path:
    """把插件源目录拷成一次性副本：models/ 走硬链接（只读），其余真拷。

    这样 models.prefs_save 只会写副本里的 model_prefs.toml，
    真实插件仓零改动；dist 每次现拷，改完的代码立刻进探针。
    """
    dest.mkdir(parents=True)
    for child in src.iterdir():
        if child.name == "models":
            continue
        if child.is_dir():
            shutil.copytree(child, dest / child.name,
                            ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(child, dest / child.name)
    models = src / "models"
    if models.is_dir():
        shutil.copytree(models, dest / "models", copy_function=os.link)
    return dest


def seed(base: str) -> dict:
    status, body = http_json(base + "/api/pending/batches", {
        "questions": [{"question": DOC}],
        "origin": "editor.recognize",
        "source_name": "引擎行探针卷.pdf",
        "source_backup": "[\"引擎行探针卷.pdf\"]",
    }, TOKEN)
    return {"batch": body.get("batch_id") if status == 201 else "", "status": status}


GEOMETRY_JS = """() => {
  function box(node) {
    if (!node) return null;
    var r = node.getBoundingClientRect();
    return {left: +r.left.toFixed(2), top: +r.top.toFixed(2), right: +r.right.toFixed(2),
            bottom: +r.bottom.toFixed(2), width: +r.width.toFixed(2),
            height: +r.height.toFixed(2)};
  }
  function centerY(node) {
    var b = box(node);
    return b ? +((b.top + b.bottom) / 2).toFixed(2) : null;
  }
  function selectInfo(select) {
    if (!select) return null;
    return {
      id: select.id,
      value: select.value,
      selectedIndex: select.selectedIndex,
      options: Array.prototype.map.call(select.options, function (option) {
        return {value: option.value, text: (option.textContent || '').trim(),
                disabled: option.disabled};
      })
    };
  }
  var head = document.querySelector('.ed-batches-head');
  var headtext = document.querySelector('.ed-batches-headtext');
  var sortGroup = document.querySelector('.ed-batch-sort-group');
  var engines = document.querySelector('.ed-basket-engines');
  var labels = Array.prototype.slice.call(
    document.querySelectorAll('.ed-basket-engines .ed-engine'));
  var layout = document.getElementById('edLayoutEngine');
  var recognize = document.getElementById('edRecognizeEngine');
  var actions = document.querySelector('.ed-batches-actions');
  var modelBtn = document.getElementById('epModelConfigList');
  var apiBtn = document.getElementById('epAiConfigList');
  var basket = document.getElementById('edBasket');
  var basketCol = document.getElementById('edBasketCol');
  var bodyNode = document.getElementById('edBatchesBody');
  var centers = [centerY(layout), centerY(recognize), centerY(modelBtn), centerY(apiBtn)];
  var valid = centers.filter(function (value) { return value != null; });
  var softColor = '';
  var sample = document.querySelector('.ed-batch-time') || document.querySelector('.ed-batch-sort');
  if (sample) softColor = getComputedStyle(sample).color;
  var labelColors = labels.map(function (node) {
    var span = node.querySelector('.ed-engine-label');
    return span ? getComputedStyle(span).color : '';
  });
  var labelSizes = labels.map(function (node) {
    var span = node.querySelector('.ed-engine-label');
    return span ? getComputedStyle(span).fontSize : '';
  });
  var enginesCenterY = engines ? centerY(engines) : null;
  var actionsCenterY = actions ? centerY(actions) : null;
  var headBox = box(head);
  var headtextBox = box(headtext);
  var enginesBox = box(engines);
  var actionsBox = box(actions);
  var basketBox = box(basket);
  var labelBoxes = labels.map(box);
  var labelSpans = labels.map(function (node) {
    return node.querySelector('.ed-engine-label');
  });
  var spanBoxes = labelSpans.map(box);
  var layoutBox = box(layout);
  return {
    viewport: {width: window.innerWidth, height: window.innerHeight},
    head: box(head), headtext: box(headtext), sortGroup: box(sortGroup),
    engines: box(engines), actions: box(actions),
    layoutSelect: box(layout), recognizeSelect: box(recognize),
    labels: labels.map(box), modelBtn: box(modelBtn), apiBtn: box(apiBtn),
    basketCol: box(basketCol), basket: box(basket), body: box(bodyNode),
    centers: {layout: centerY(layout), recognize: centerY(recognize),
              model: centerY(modelBtn), api: centerY(apiBtn)},
    centerSpread: valid.length
      ? +(Math.max.apply(null, valid) - Math.min.apply(null, valid)).toFixed(2) : null,
    enginesActionsCenterDelta: (enginesCenterY != null && actionsCenterY != null)
      ? +Math.abs(enginesCenterY - actionsCenterY).toFixed(2) : null,
    gaps: {
      enginesToActions: (enginesBox && actionsBox)
        ? +(actionsBox.left - enginesBox.right).toFixed(2) : null,
      betweenEngines: labelBoxes.length > 1
        ? +(labelBoxes[1].left - labelBoxes[0].right).toFixed(2) : null,
      labelToSelect: (spanBoxes.length && layoutBox)
        ? +(layoutBox.left - spanBoxes[0].right).toFixed(2) : null,
      headToActions: (headBox && actionsBox)
        ? +(headBox.right - actionsBox.right).toFixed(2) : null
    },
    enginesOnHeadRow: Boolean(enginesBox && headtextBox
      && enginesBox.top < headtextBox.bottom && enginesBox.bottom > headtextBox.top),
    enginesLeftOfActions: Boolean(enginesBox && actionsBox
      && enginesBox.right <= actionsBox.left + 0.5),
    enginesAboveBasket: Boolean(enginesBox && basketBox
      && enginesBox.bottom <= basketBox.top + 0.5),
    softColor: softColor, labelColors: labelColors, labelSizes: labelSizes,
    headOverflow: head ? head.scrollWidth - head.clientWidth : null,
    bodyOverflow: bodyNode ? bodyNode.scrollWidth - bodyNode.clientWidth : null,
    docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    headHeight: head ? +head.getBoundingClientRect().height.toFixed(2) : null,
    selects: {layout: selectInfo(layout), recognize: selectInfo(recognize)}
  };
}"""


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    tag = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
    work = ROOT / ".system_generated" / "engine_row" / tag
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
    staged_root = work / "plugins"
    staged_root.mkdir()
    stage_plugin(source_root / EDITOR_ID, staged_root / EDITOR_ID)
    staged_prefs = staged_root / EDITOR_ID / "model_prefs.toml"
    prefs_before = staged_prefs.read_text(encoding="utf-8")

    port = free_port()
    base = "http://127.0.0.1:" + str(port)
    env = os.environ.copy()
    env["JZO_DATA_DIR"] = str(data_dir)
    env["JZO_PLUGINS_DIR"] = str(staged_root)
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
                    "geometry": {}, "widths": {}, "behavior": {}, "notes": []}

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
        check("种子：一批待审", bool(result["seed"]["batch"]), result["seed"])

        from playwright.sync_api import expect, sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(base + "/workspace", wait_until="networkidle")
            page.locator(".ws-plugin-item", has_text="录题工作台").first.click()
            canvas = page.frame_locator(CANVAS)
            expect(canvas.locator("#edRoot")).to_be_visible(timeout=20000)
            page.wait_for_timeout(1500)

            snap(page, "01-row-1920")
            canvas.locator(".ed-batches-head").screenshot(path=str(shots / "02-head-1920.png"))
            canvas.locator("#edBatches").screenshot(path=str(shots / "03-screen-1920.png"))
            result["shots"]["02-head-1920"] = str(shots / "02-head-1920.png")
            result["shots"]["03-screen-1920"] = str(shots / "03-screen-1920.png")
            wide = canvas.locator("#edRoot").evaluate(GEOMETRY_JS)
            result["geometry"]["w1920"] = wide
            print("geometry1920 " + json.dumps(wide, ensure_ascii=False))

            check("四控件垂直中心同一 y（1920：最大差 ≤1px）",
                  wide["centerSpread"] is not None and wide["centerSpread"] <= 1,
                  {"centers": wide["centers"], "spread_px": wide["centerSpread"]})
            check("引擎组整体在标题行内（1920）", wide["enginesOnHeadRow"],
                  {"engines": wide["engines"], "headtext": wide["headtext"]})
            check("引擎组在【模型配置/API 配置】左侧（1920）",
                  bool(wide["enginesLeftOfActions"]),
                  {"engines": wide["engines"], "actions": wide["actions"]})
            check("引擎组与按钮组间距 8–12px（1920）",
                  wide["gaps"]["enginesToActions"] is not None
                  and 7.5 <= wide["gaps"]["enginesToActions"] <= 12.5,
                  {"gap_px": wide["gaps"]["enginesToActions"]})
            check("两个引擎块间距 8px 量级（1920）",
                  wide["gaps"]["betweenEngines"] is not None
                  and 7.5 <= wide["gaps"]["betweenEngines"] <= 12.5,
                  {"gap_px": wide["gaps"]["betweenEngines"]})
            check("标签与下拉紧挨（≤8px）",
                  wide["gaps"]["labelToSelect"] is not None
                  and wide["gaps"]["labelToSelect"] <= 8,
                  {"gap_px": wide["gaps"]["labelToSelect"]})
            check("标签是小灰字（12px、与 ink-soft 同色）",
                  all(size == "12px" for size in wide["labelSizes"])
                  and all(color == wide["softColor"] for color in wide["labelColors"]),
                  {"sizes": wide["labelSizes"], "colors": wide["labelColors"],
                   "ink_soft": wide["softColor"]})
            check("两颗按钮仍钉在标题行最右端",
                  wide["gaps"]["headToActions"] is not None
                  and abs(wide["gaps"]["headToActions"]) <= 1,
                  {"gap_px": wide["gaps"]["headToActions"]})
            check("引擎组在收集筐上方（不再占筐前那一行）",
                  bool(wide["enginesAboveBasket"]),
                  {"engines": wide["engines"], "basket": wide["basket"]})
            check("宽窗无横向溢出",
                  wide["headOverflow"] == 0 and wide["bodyOverflow"] == 0
                  and wide["docOverflow"] == 0,
                  {"head": wide["headOverflow"], "body": wide["bodyOverflow"],
                   "doc": wide["docOverflow"]})

            # ---------- 1000px 窄窗：整组换行不散、按钮仍在最右 ----------
            page.set_viewport_size({"width": 1000, "height": 800})
            page.wait_for_timeout(900)
            snap(page, "04-row-1000")
            canvas.locator(".ed-batches-head").screenshot(path=str(shots / "05-head-1000.png"))
            canvas.locator("#edBatches").screenshot(path=str(shots / "06-screen-1000.png"))
            result["shots"]["05-head-1000"] = str(shots / "05-head-1000.png")
            result["shots"]["06-screen-1000"] = str(shots / "06-screen-1000.png")
            narrow = canvas.locator("#edRoot").evaluate(GEOMETRY_JS)
            result["geometry"]["w1000"] = narrow
            result["widths"]["w1000"] = {
                "viewport": narrow["viewport"], "head": narrow["head"],
                "basket_top": narrow["basket"]["top"], "basket_left": narrow["basket"]["left"],
                "head_over": narrow["headOverflow"], "body_over": narrow["bodyOverflow"],
                "doc_over": narrow["docOverflow"]}
            print("geometry1000 " + json.dumps(narrow, ensure_ascii=False))
            check("1000px：按钮组整组换行到下一行、仍钉最右",
                  narrow["actions"]["top"] >= narrow["engines"]["bottom"] - 0.5
                  and abs(narrow["gaps"]["headToActions"]) <= 1,
                  {"engines": narrow["engines"], "actions": narrow["actions"],
                   "head_to_actions": narrow["gaps"]["headToActions"]})
            check("1000px：两个下拉仍同一行、整组右对齐、没有被拆散",
                  narrow["gaps"]["betweenEngines"] is not None
                  and 7.5 <= narrow["gaps"]["betweenEngines"] <= 12.5
                  and abs(narrow["engines"]["right"] - narrow["head"]["right"]) <= 1
                  and abs(narrow["centers"]["layout"] - narrow["centers"]["recognize"]) <= 1,
                  {"between": narrow["gaps"]["betweenEngines"],
                   "engines_right": narrow["engines"]["right"],
                   "head_right": narrow["head"]["right"],
                   "select_center_delta": abs(narrow["centers"]["layout"]
                                             - narrow["centers"]["recognize"])})
            check("1000px：无横向溢出", narrow["headOverflow"] == 0
                  and narrow["bodyOverflow"] == 0 and narrow["docOverflow"] == 0,
                  {"head": narrow["headOverflow"], "body": narrow["bodyOverflow"],
                   "doc": narrow["docOverflow"]})

            # ---------- 800px：再窄一档，仍不许横向溢出 ----------
            page.set_viewport_size({"width": 800, "height": 800})
            page.wait_for_timeout(900)
            snap(page, "07-row-800")
            canvas.locator(".ed-batches-head").screenshot(path=str(shots / "08-head-800.png"))
            result["shots"]["08-head-800"] = str(shots / "08-head-800.png")
            tiny = canvas.locator("#edRoot").evaluate(GEOMETRY_JS)
            result["geometry"]["w800"] = tiny
            print("geometry800 " + json.dumps(tiny, ensure_ascii=False))
            check("800px：无横向溢出", tiny["headOverflow"] == 0
                  and tiny["bodyOverflow"] == 0 and tiny["docOverflow"] == 0,
                  {"head": tiny["headOverflow"], "body": tiny["bodyOverflow"],
                   "doc": tiny["docOverflow"]})

            page.set_viewport_size({"width": 1920, "height": 1080})
            page.wait_for_timeout(900)

            # ---------- 行为：选项清单 / 选中值 / 真切换一次 ----------
            for key, select_id in (("layout", "#edLayoutEngine"),
                                   ("recognize", "#edRecognizeEngine")):
                info = canvas.locator(select_id).evaluate("""select => ({
                  id: select.id, value: select.value,
                  options: Array.prototype.map.call(select.options, function (o) {
                    return {value: o.value, text: (o.textContent || '').trim(),
                            disabled: o.disabled};})
                })""")
                result["behavior"][key + "_initial"] = info

            layout_info = result["behavior"]["layout_initial"]
            check("版面下拉选中值仍是 auto，且选项表与静态契约一致（含自动）",
                  layout_info["value"] == "auto"
                  and layout_info["options"][0]["value"] == "auto",
                  layout_info)
            check("识别下拉选中值仍是 auto",
                  result["behavior"]["recognize_initial"]["value"] == "auto",
                  result["behavior"]["recognize_initial"])

            layout_values = [item["value"] for item in layout_info["options"]]
            if len(layout_values) > 1:
                target = layout_values[1]
                canvas.locator("#edLayoutEngine").select_option(target)
                page.wait_for_timeout(900)
                after_pick = canvas.locator("#edLayoutEngine").input_value()
                dock_text = page.evaluate("() => document.body.innerText")
                lines = [line.strip() for line in dock_text.splitlines()
                         if "版面引擎：" in line]
                prefs_picked = staged_prefs.read_text(encoding="utf-8")
                canvas.locator("#edLayoutEngine").select_option("auto")
                page.wait_for_timeout(900)
                restored = canvas.locator("#edLayoutEngine").input_value()
                prefs_restored = staged_prefs.read_text(encoding="utf-8")
                result["behavior"]["layout_switch"] = {
                    "picked": target, "value_after_pick": after_pick,
                    "dock_lines": lines[-3:], "prefs_after_pick": prefs_picked,
                    "value_after_restore": restored,
                    "prefs_after_restore": prefs_restored}
                check("切换版面引擎：值立刻生效并写回默认（行为不变）",
                      after_pick == target and restored == "auto"
                      and any("版面引擎：" in line for line in lines)
                      and ('default_layout = "%s"' % target) in prefs_picked
                      and 'default_layout = "auto"' in prefs_restored,
                      result["behavior"]["layout_switch"])
            else:
                result["behavior"]["layout_switch"] = {"skipped": "only auto available",
                                                       "prefs_before": prefs_before}
                result["notes"].append("本机 registry 没给版面引擎就绪条目，未做真实切换")

            # 最长引擎名（本机是「千问 Qwen2.5-VL（本地）」）：桌面宽度下选中值不许被裁。
            rec_opts = result["behavior"]["recognize_initial"]["options"]
            longest = max(rec_opts, key=lambda item: len(item["text"]))
            if len(rec_opts) > 1:
                canvas.locator("#edRecognizeEngine").select_option(longest["value"])
                page.wait_for_timeout(600)
                fit = canvas.locator("#edRecognizeEngine").evaluate("""select => {
                  var option = select.options[select.selectedIndex];
                  var style = getComputedStyle(select);
                  var canvas = document.createElement('canvas');
                  var ctx = canvas.getContext('2d');
                  ctx.font = style.fontSize + ' ' + style.fontFamily;
                  var textWidth = +ctx.measureText(option.textContent).width.toFixed(2);
                  var padding = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
                  return {text: option.textContent, text_width: textWidth,
                          padding: padding, select_width: select.clientWidth,
                          needed: +(textWidth + padding + 12).toFixed(2)};
                }""")
                result["behavior"]["longest_name_fit"] = fit
                canvas.locator(".ed-batches-head").screenshot(
                    path=str(shots / "09-head-long-name-1920.png"))
                result["shots"]["09-head-long-name-1920"] = str(
                    shots / "09-head-long-name-1920.png")
                check("桌面宽度下最长引擎名的选中值不被截断",
                      fit["needed"] <= fit["select_width"],
                      fit)
                canvas.locator("#edRecognizeEngine").select_option("auto")
                page.wait_for_timeout(600)

            options_after = canvas.locator("#edRoot").evaluate(GEOMETRY_JS)["selects"]
            result["behavior"]["selects_after"] = options_after
            check("切换往返后两个下拉的选项数、选中值均未变",
                  options_after == wide["selects"],
                  {"before": wide["selects"], "after": options_after})
            browser.close()

        failures = [item for item in result["checks"] if not item["ok"]]
        result["passed"] = len(result["checks"]) - len(failures)
        result["total"] = len(result["checks"])
        result["basket_top"] = {
            "w1920": result["geometry"]["w1920"]["basket"]["top"],
            "w1000": result["geometry"]["w1000"]["basket"]["top"],
        }
        result["head_height"] = {
            "w1920": result["geometry"]["w1920"]["headHeight"],
            "w1000": result["geometry"]["w1000"]["headHeight"],
        }
        (work / "probe.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print("BASKET_TOP " + json.dumps(result["basket_top"], ensure_ascii=False))
        print("HEAD_HEIGHT " + json.dumps(result["head_height"], ensure_ascii=False))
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
        shutil.rmtree(staged_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
