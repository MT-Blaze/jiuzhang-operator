# -*- coding: utf-8 -*-
"""真机探针：录题工作台源码栏【查找和替换】+ 纯文本红 $ 着色。

隔离实例（独立 data/plugins 目录 + 临时端口 + 隔离令牌），不碰 65496 或本机 data/。
种子一个含 2 道题的待审批次，真人路径走：
- 源码卡片首行题号旁【查找和替换】按钮 → 打开紧凑面板（占文档流、不遮卡片）；
- 源码栏覆盖层：每个 $ 红色（rgb(217, 45, 32)）、无语法高亮类名、与 textarea 同步且仍可输入；
- 查找下一个定位并选中命中、Esc 收起并还焦触发按钮；
- 全部替换（字面 \\left → \\leqslant）跨题写回 item.source、标 dirty、显示计数；
- 点【保存】入库后重开页面：未保存项源码仍是替换后内容，主库题目同样持久化。

产物：.system_generated/find_replace/<tag>/probe.toml + shots/。
用法：.venv\\Scripts\\python.exe tests\\find_replace_probe.py [tag]
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from app.core import toml_io, wire  # noqa: E402
from app.core.config import plugin_source_root  # noqa: E402
from playwright.sync_api import expect, sync_playwright  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "find-replace-probe-token"
CANVAS = "#wsPanel_plugin_org_jiuzhang_editor .ws-plugin-frame"
EDITOR_ID = "org.jiuzhang.editor"
BANK_ID = "org.jiuzhang.bank-engine"
RED = "rgb(217, 45, 32)"
REPLACEMENT = "\\leqslant"


def _base_doc(kind, stem, **extra):
    doc = {
        "schema_version": "2.0",
        "type": kind,
        "stem": stem,
        "difficulty": "L1",
        "grade": "高一",
        "extensions": {"org.jiuzhang.editor": {"module_code": "set_logic"}},
        "source": {"paper_title": "查找替换探针卷", "question_no": extra.pop("question_no", "1"),
                   "year": 2026, "exam_type": "一模"},
    }
    doc.update(extra)
    return doc


Q1 = _base_doc(
    "single_choice",
    "探针一 \\left( x \\right) $x$ abc $y$",
    options=[
        {"key": "A", "content": "\\left 选项 $x$"},
        {"key": "B", "content": "ABC"},
        {"key": "C", "content": "丙"},
        {"key": "D", "content": "丁"},
    ],
    answer={"kind": "choice", "choice_keys": ["B"], "final": "B"},
    solution="探针解析一 \\left $x$ abc",
    question_no="1",
)
Q2 = _base_doc(
    "solution",
    "探针二 \\left( y \\right) $y$ ABC",
    answer={"kind": "text", "content": "证明见解析", "final": "证明见解析"},
    solution="探针解析二 \\left $y$",
    question_no="2",
)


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


def http_json(url: str, payload: dict | None = None, token: str = "", method: str | None = None) -> tuple[int, dict | list]:
    body = None
    headers = {}
    if payload is not None:
        body = wire.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["X-JZO-Token"] = token
    request = urllib.request.Request(
        url, data=body, method=method or ("POST" if body else "GET"), headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read().decode("utf-8") or "{}"
            return response.status, wire.loads(raw)
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", "replace")
        error.close()
        try:
            return error.code, wire.loads(raw or "{}")
        except wire.JSONDecodeError:
            return error.code, {"raw": raw}


def open_editor(page):
    canvas = page.frame_locator(CANVAS)
    try:
        expect(canvas.locator("#edRoot")).to_be_visible(timeout=4000)
        return canvas
    except Exception:  # noqa: BLE001
        item = page.locator(".ws-plugin-item", has_text="录题工作台").first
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
    work = ROOT / ".system_generated" / "find_replace" / tag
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
        cwd=str(ROOT), env=env, stdout=log_handle, stderr=subprocess.STDOUT, text=True)

    checks: list[dict] = []
    result: dict = {"tag": tag, "base": base, "checks": checks, "metrics": {},
                    "shots": [], "console_errors": [], "page_errors": []}

    def check(name: str, ok: bool, detail=None) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    try:
        wait_health(base, process, log_path)
        status, body = http_json(base + "/api/pending/batches", {
            "questions": [{"question": Q1}, {"question": Q2}],
            "origin": "probe.find_replace",
            "source_name": "查找替换探针卷.pdf",
        }, TOKEN)
        batch_id = str(body.get("batch_id") or "") if isinstance(body, dict) else ""
        if status != 201 or not batch_id:
            raise RuntimeError("种批次失败 %s: %s" % (status, body))
        result["metrics"]["batch_id"] = batch_id

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1500, "height": 940})
            page.on("console", lambda message: result["console_errors"].append(message.text)
                    if message.type == "error" else None)
            page.on("pageerror", lambda error: result["page_errors"].append(str(error)))
            page.goto(base + "/workspace", wait_until="networkidle")
            canvas = open_editor(page)
            expect(canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id)).to_be_visible(timeout=20000)
            canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id).click()
            expect(canvas.locator("#edCols")).to_be_visible(timeout=20000)
            expect(canvas.locator("#edSourceBody .ed-src-cell")).to_have_count(2, timeout=20000)
            page.wait_for_timeout(500)

            frame = None
            for candidate in page.frames:
                try:
                    if candidate.evaluate(
                            "(want) => Boolean(window.__jzoEditorV2)"
                            " && window.__jzoEditorV2.state.slot === want", "stage.center"):
                        frame = candidate
                        break
                except Exception:  # noqa: BLE001
                    continue
            if frame is None:
                raise RuntimeError("找不到画布帧")

            # ---------- 1. 卡片首行题号旁按钮 ----------
            buttons = frame.evaluate("""() => Array.from(
                document.querySelectorAll('#edSourceBody .ed-src-cell')).map((cell) => {
                var no = cell.querySelector('.ed-src-card-no');
                var btn = cell.querySelector('.ed-src-card-find');
                if (!no || !btn) return {missing: true, no: Boolean(no), btn: Boolean(btn)};
                var nr = no.getBoundingClientRect();
                var br = btn.getBoundingClientRect();
                return {text: String(btn.textContent || ''), label: String(no.textContent || ''),
                        sameRow: Math.abs((nr.top + nr.height / 2) - (br.top + br.height / 2)) < 6,
                        gap: +(br.left - nr.right).toFixed(2),
                        action: btn.getAttribute('data-card-action') || ''};
            })""")
            check("每题源码卡片首行、题号旁都有【查找和替换】按钮",
                  len(buttons) == 2 and all(
                      not b.get("missing") and b.get("text") == "查找和替换"
                      and b.get("sameRow") and -0.5 <= b.get("gap", 999) <= 12
                      and b.get("action") == "find_replace" for b in buttons), buttons)

            # ---------- 2. 源码栏红 $ 覆盖层 ----------
            highlight = frame.evaluate("""() => {
                var area = document.querySelector('#edSourceBody .ed-src-area[data-field="stem"]');
                if (!area) return {missing: true};
                var wrap = area.closest('.ed-src-wrap');
                var pre = wrap ? wrap.querySelector('.ed-src-highlight') : null;
                if (!pre) return {missing: true};
                var dollars = Array.prototype.slice.call(pre.querySelectorAll('.ed-src-dollar'));
                var spans = Array.prototype.slice.call(pre.querySelectorAll('span'));
                var cs = getComputedStyle(area);
                var ps = getComputedStyle(pre);
                var ds = dollars.length ? getComputedStyle(dollars[0]) : null;
                return {
                    hasOverlay: wrap.classList.contains('has-overlay'),
                    text: area.value,
                    sameText: pre.textContent === area.value,
                    dollars: dollars.length,
                    dollarChars: (area.value.match(/\\$/g) || []).length,
                    otherSpans: spans.length - dollars.length,
                    dollarColor: ds ? ds.color : '',
                    allDollar: dollars.every((node) => node.textContent === '$'
                        && node.className === 'ed-src-dollar'),
                    mathNodes: document.querySelectorAll('#edSourceBody .ed-src-math, #edSourceBody .ed-src-math-block').length,
                    areaColor: cs.color, caretColor: cs.caretColor, preColor: ps.color,
                    lineEqual: ps.lineHeight === cs.lineHeight,
                    paddingEqual: ps.padding === cs.padding,
                    fontEqual: ps.fontFamily === cs.fontFamily && ps.fontSize === cs.fontSize,
                    borderEqual: ps.borderTopWidth === cs.borderTopWidth
                        && ps.borderTopStyle === cs.borderTopStyle,
                    preH: pre.scrollHeight, areaH: area.scrollHeight,
                };
            }""")
            result["metrics"]["highlight"] = highlight
            check("源码栏覆盖层只给每个 $ 上红色，无语法高亮类名",
                  not highlight.get("missing") and highlight.get("hasOverlay")
                  and highlight.get("sameText") and highlight.get("dollars") == highlight.get("dollarChars")
                  and highlight.get("dollars", 0) >= 4 and highlight.get("otherSpans") == 0
                  and highlight.get("allDollar") and highlight.get("dollarColor") == RED
                  and highlight.get("mathNodes") == 0,
                  {k: highlight.get(k) for k in ("hasOverlay", "sameText", "dollars", "dollarChars",
                                                "otherSpans", "dollarColor", "mathNodes")})
            check("源码栏 textarea 文字透明、光标可见，覆盖层字体/行高/内边距/边框对齐",
                  "rgba(0, 0, 0, 0)" == highlight.get("areaColor")
                  and highlight.get("caretColor") not in ("rgba(0, 0, 0, 0)", "transparent", "")
                  and highlight.get("preColor") == "rgb(42, 36, 29)"
                  and highlight.get("lineEqual") and highlight.get("paddingEqual")
                  and highlight.get("fontEqual") and highlight.get("borderEqual")
                  and abs((highlight.get("preH") or 0) - (highlight.get("areaH") or 0)) <= 4,
                  {k: highlight.get(k) for k in ("areaColor", "caretColor", "preColor", "lineEqual",
                                                "paddingEqual", "fontEqual", "borderEqual", "preH", "areaH")})

            # ---------- 3. 仍可编辑：真实键盘输入，覆盖层随 value 同步 ----------
            stem = canvas.locator('#edSourceBody .ed-src-cell').first.locator('.ed-src-area[data-field="stem"]')
            stem.click()
            frame.evaluate("""() => {
                var area = document.querySelector('#edSourceBody .ed-src-area[data-field="stem"]');
                area.focus();
                area.setSelectionRange(area.value.length, area.value.length);
            }""")
            page.keyboard.type(" $t$")
            edited = frame.evaluate("""() => {
                var area = document.querySelector('#edSourceBody .ed-src-area[data-field="stem"]');
                var pre = area.closest('.ed-src-wrap').querySelector('.ed-src-highlight');
                var item = window.__jzoEditorV2.state.items[0];
                return {value: area.value, source: item.source,
                        sameText: pre.textContent === area.value,
                        dollars: pre.querySelectorAll('.ed-src-dollar').length,
                        dollarChars: (area.value.match(/\\$/g) || []).length,
                        caretAtEnd: area.selectionStart === area.value.length
                            && area.selectionEnd === area.value.length};
            }""")
            result["metrics"]["edited"] = {
                "tail": edited["value"][-12:], "sameText": edited["sameText"],
                "dollars": edited["dollars"], "caretAtEnd": edited["caretAtEnd"],
            }
            check("源码栏仍可正常输入（真实键盘），覆盖层与 item.source 同步",
                  edited["value"].endswith(" $t$") and "$t$" in edited["source"]
                  and edited["sameText"] and edited["dollars"] == edited["dollarChars"]
                  and edited["caretAtEnd"], result["metrics"]["edited"])

            # ---------- 4. 打开面板：紧凑、占文档流不遮卡片 ----------
            canvas.locator('#edSourceBody .ed-src-cell').first.locator('.ed-src-card-find').click()
            layout = frame.evaluate("""() => {
                var panel = document.querySelector('.ed-find-panel');
                if (!panel) return {missing: true};
                var body = document.getElementById('edSourceBody');
                var col = document.getElementById('edPaneSource');
                var pr = panel.getBoundingClientRect();
                var br = body.getBoundingClientRect();
                var cr = col.getBoundingClientRect();
                return {hidden: panel.hidden, display: getComputedStyle(panel).display,
                        panel: {left: +pr.left.toFixed(1), right: +pr.right.toFixed(1),
                                top: +pr.top.toFixed(1), bottom: +pr.bottom.toFixed(1),
                                width: +pr.width.toFixed(1), height: +pr.height.toFixed(1)},
                        bodyTop: +br.top.toFixed(1), colBottom: +cr.bottom.toFixed(1),
                        colRight: +cr.right.toFixed(1),
                        flowBelow: pr.bottom <= br.top + 1,
                        inside: pr.left >= cr.left - 1 && pr.right <= cr.right + 1,
                        compact: pr.height > 36 && pr.height <= 120,
                        hasInputs: Boolean(panel.querySelector('[data-find="query"]')
                            && panel.querySelector('[data-find="replace"]')
                            && panel.querySelector('[data-find="case"]'))};
            }""")
            result["metrics"]["panel_layout"] = layout
            check("点【查找和替换】打开紧凑面板，占源码栏文档流不遮卡片",
                  not layout.get("missing") and layout.get("hidden") is False
                  and layout.get("display") == "flex" and layout.get("flowBelow")
                  and layout.get("inside") and layout.get("compact") and layout.get("hasInputs"),
                  {k: layout.get(k) for k in ("hidden", "display", "flowBelow", "inside", "compact",
                                              "hasInputs", "panel")})

            query_input = canvas.locator('.ed-find-panel [data-find="query"]')
            replace_input = canvas.locator('.ed-find-panel [data-find="replace"]')
            query_input.fill("\\left")
            before_sources = frame.evaluate("() => window.__jzoEditorV2.state.items.map((it) => it.source)")
            total_left = sum(source.count("\\left") for source in before_sources)
            status_text = canvas.locator(".ed-find-status").inner_text()
            check("输入查找内容后统计匹配数", status_text == "共 %d 处匹配" % total_left,
                  {"status": status_text, "expected": total_left, "occ": total_left})

            # ---------- 5. 查找下一个 + Esc 收起还焦 ----------
            canvas.locator('.ed-find-panel [data-find-action="next"]').click()
            next_info = frame.evaluate("""() => {
                var active = document.activeElement;
                var panelStatus = document.querySelector('.ed-find-status');
                return {isArea: Boolean(active && active.matches && active.matches('.ed-src-area')),
                        field: active && active.getAttribute ? active.getAttribute('data-field') : '',
                        selected: active && active.value ? active.value.slice(active.selectionStart, active.selectionEnd) : '',
                        status: panelStatus ? panelStatus.textContent : ''};
            }""")
            check("【查找下一个】定位并选中命中处，显示第 k / N 处",
                  next_info["isArea"] and next_info["selected"] == "\\left"
                  and re.match(r"^第 1 / %d 处匹配$" % total_left, next_info["status"] or "") is not None,
                  next_info)
            page.keyboard.press("Escape")
            escaped = frame.evaluate("""() => {
                var panel = document.querySelector('.ed-find-panel');
                var active = document.activeElement;
                return {hidden: panel ? panel.hidden : null,
                        focusBack: Boolean(active && active.classList
                            && active.classList.contains('ed-src-card-find'))};
            }""")
            check("Esc 收起面板并把焦点还给触发按钮", escaped["hidden"] is True and escaped["focusBack"], escaped)

            # ---------- 6. 全部替换 ----------
            canvas.locator('#edSourceBody .ed-src-cell').first.locator('.ed-src-card-find').click()
            query_input.fill("\\left")
            replace_input.fill(REPLACEMENT)
            canvas.locator('.ed-find-panel [data-find-action="replaceAll"]').click()
            replaced = frame.evaluate("""() => {
                var state = window.__jzoEditorV2.state;
                var dirtyEl = document.getElementById('edDirty');
                var sources = state.items.map((it) => it.source);
                var panelStatus = document.querySelector('.ed-find-status');
                var firstStem = document.querySelector('#edSourceBody .ed-src-area[data-field="stem"]');
                var pre = firstStem ? firstStem.closest('.ed-src-wrap').querySelector('.ed-src-highlight') : null;
                return {sources: sources, dirty: state.items.map((it) => Boolean(it.dirty)),
                        dirtyText: dirtyEl ? dirtyEl.textContent : '',
                        dirtyFlag: dirtyEl ? dirtyEl.getAttribute('data-dirty') : '',
                        status: panelStatus ? panelStatus.textContent : '',
                        stemValue: firstStem ? firstStem.value : '',
                        overlaySame: Boolean(pre && firstStem && pre.textContent === firstStem.value),
                        overlayDollars: pre ? pre.querySelectorAll('.ed-src-dollar').length : -1,
                        sourceLeft: sources.join('\\n').split('\\\\left').length - 1,
                        sourceNew: sources.join('\\n').split('\\\\leqslant').length - 1};
            }""")
            metrics = result["metrics"]
            metrics["total_left_before"] = total_left
            metrics["replaced"] = {
                "status": replaced["status"], "dirty": replaced["dirty"],
                "dirtyText": replaced["dirtyText"], "dirtyFlag": replaced["dirtyFlag"],
                "sourceLeft": replaced["sourceLeft"], "sourceNew": replaced["sourceNew"],
                "stemTail": replaced["stemValue"][-40:], "overlaySame": replaced["overlaySame"],
            }
            check("【全部替换】跨题字面写回 item.source、标 dirty 并显示计数",
                  replaced["sourceLeft"] == 0 and replaced["sourceNew"] == total_left
                  and all(replaced["dirty"]) and replaced["dirtyText"] == "有未保存改动"
                  and replaced["dirtyFlag"] == "true"
                  and replaced["status"] == "已替换 %d 处" % total_left
                  and "\\leqslant" in replaced["stemValue"] and replaced["overlaySame"],
                  metrics["replaced"])
            check("替换后源码栏红 $ 覆盖层仍与 textarea 同步",
                  replaced["overlaySame"] and replaced["overlayDollars"]
                  == replaced["stemValue"].count("$"), {
                      "same": replaced["overlaySame"],
                      "dollars": replaced["overlayDollars"],
                      "chars": replaced["stemValue"].count("$"),
                  })

            shot_panel = shots / "find-replace-panel.png"
            page.screenshot(path=str(shot_panel), timeout=8000)
            result["shots"].append(str(shot_panel))

            # ---------- 7. 保存并重开仍在 ----------
            # 等辅助栏实例就位（进审核台自动展开的右栏），再从画布点题头【保存】。
            sidebar_frame = None
            deadline = time.time() + 15
            while time.time() < deadline and sidebar_frame is None:
                for candidate in page.frames:
                    try:
                        if candidate.evaluate(
                                "(want) => Boolean(window.__jzoEditorV2)"
                                " && window.__jzoEditorV2.state.slot === want", "sidebar.right"):
                            sidebar_frame = candidate
                            break
                    except Exception:  # noqa: BLE001
                        continue
                if sidebar_frame is None:
                    page.wait_for_timeout(300)
            check("进审核台辅助栏实例已就位（保存链路可用）", sidebar_frame is not None)

            save_btn = canvas.locator('#edRenderBody .ed-q-meta-act[data-act="approve"]').first
            expect(save_btn).to_be_visible(timeout=10000)
            save_btn.click()
            saved_detail = None
            deadline = time.time() + 20
            while time.time() < deadline:
                status_code, detail = http_json(
                    base + "/api/pending/batches/%s/questions" % batch_id, token=TOKEN)
                items = detail.get("items") if isinstance(detail, dict) else None
                if status_code == 200 and isinstance(items, list) and len(items) < 2:
                    saved_detail = detail
                    break
                page.wait_for_timeout(400)
            bank_status, bank = http_json(
                base + "/api/bank/plugins/%s/questions?page_size=50" % BANK_ID, token=TOKEN)
            bank_raw = json.dumps(bank, ensure_ascii=False)
            check("点【保存】后已审题离开待审池并带替换结果写入主库",
                  saved_detail is not None and bank_status == 200 and "leqslant" in bank_raw
                  and "\\\\left" not in bank_raw,
                  {"pending_items": len(saved_detail.get("items") or []) if saved_detail else None,
                   "bank_status": bank_status, "bank_has_new": "leqslant" in bank_raw})

            # 重开页面：未审完的那题仍在待审池，源码是替换后的值；主库仍保留已存题。
            page.reload(wait_until="networkidle")
            canvas = open_editor(page)
            expect(canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id)).to_be_visible(timeout=20000)
            canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id).click()
            expect(canvas.locator("#edCols")).to_be_visible(timeout=20000)
            expect(canvas.locator("#edSourceBody .ed-src-cell")).to_have_count(1, timeout=20000)
            page.wait_for_timeout(400)
            reopened = None
            for candidate in page.frames:
                try:
                    value = candidate.evaluate("""() => {
                        if (!window.__jzoEditorV2) return null;
                        var state = window.__jzoEditorV2.state;
                        if (state.slot !== 'stage.center') return null;
                        return {sources: state.items.map((it) => it.source)};
                    }""")
                    if value:
                        reopened = value
                        break
                except Exception:  # noqa: BLE001
                    continue
            bank_status2, bank2 = http_json(
                base + "/api/bank/plugins/%s/questions?page_size=50" % BANK_ID, token=TOKEN)
            bank_raw2 = json.dumps(bank2, ensure_ascii=False)
            check("重开页面后替换结果仍在（待审余题 + 主库已存题）",
                  reopened is not None and len(reopened.get("sources") or []) == 1
                  and "leqslant" in reopened["sources"][0]
                  and "\\left" not in reopened["sources"][0]
                  and bank_status2 == 200 and "leqslant" in bank_raw2,
                  {"reopened": [s[-60:] for s in (reopened or {}).get("sources") or []],
                   "bank_has_new": "leqslant" in bank_raw2,
                   "bank_status": bank_status2})

            shot_reopen = shots / "reopened.png"
            page.screenshot(path=str(shot_reopen), timeout=8000)
            result["shots"].append(str(shot_reopen))

            check("无 console error / page error",
                  not result["console_errors"] and not result["page_errors"],
                  {"console": result["console_errors"][:3], "page": result["page_errors"][:3]})
            browser.close()

        passed = sum(1 for entry in checks if entry["ok"])
        result["verdict"] = {"passed": passed, "total": len(checks)}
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
    print("verdict: %d/%d" % (result.get("verdict", {}).get("passed", 0),
                              result.get("verdict", {}).get("total", len(checks))))
    print("probe:", work / "probe.toml")
    return 0 if result.get("verdict", {}).get("passed") == result.get("verdict", {}).get("total") else 1


if __name__ == "__main__":
    raise SystemExit(main())
