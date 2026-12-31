# -*- coding: utf-8 -*-
r"""真机探针：点开审核台不得卡死（2026-12-29 现场 B-425「一点就卡」回归）。

现场：录题工作台批次列表里鼠标悬停 B-425 点进审核，Firefox 主线程被 JS 占满
（「此网页拖慢了您的 Firefox」）。服务端空闲、接口毫秒级，卡在前端 `renderAll`
里的 `core_rich.splitInlineSubitems`：答案/解析行以 `(3)` / `（2）` 这类小问标记
结尾时，`SUBITEM_SPACES.indexOf(source.charAt(after))` 在 `after` 越过串尾后拿到
空串——`" \t\u3000".indexOf("") === 0`，循环永不结束。

现场 B-425 第 18 题答案原样是 `(1) ；(2)证明见详解；(3)`，第 15 题行尾同样是
`；(3)`。本探针在隔离数据目录里用同样的答案/解析形状种两题，真浏览器点开该批：
- 12 秒内必须进入审核台（`#edCols` 可见），超时即判失败（修复前会无限卡死）；
- 答案 `(3)` 必须保留并单独成行（`<br>` 数量 2）；
- 解析行尾 `（2）` 同样成行（`.ed-subitem` 至少两行）；
- 页面仍可 evaluate（主线程空闲），且无 console error / page error。

产物：.system_generated/batch_open_freeze/<tag>/probe.toml + shots/。
用法：.venv\Scripts\python.exe tests\batch_open_freeze_probe.py [tag]
"""

from __future__ import annotations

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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core import toml_io, wire  # noqa: E402
from app.core.config import plugin_source_root  # noqa: E402

from playwright.sync_api import expect, sync_playwright  # noqa: E402

EDITOR_ID = "org.jiuzhang.editor"
BANK_ID = "org.jiuzhang.bank-engine"
TOKEN = "batch-open-freeze-probe-token"
CANVAS = "#wsPanel_plugin_org_jiuzhang_editor .ws-plugin-frame"
SOURCE_NAME = "2026-2027成都市第十二中学高一上期中数学（卡死回归）.pdf"
# 第 18 题答案原样（行尾就是 (3)）：触发答案块 appendAnswer → splitInlineSubitems。
Q1 = {
    "schema_version": "2.0",
    "type": "solution",
    "stem": "已知函数 $f(x)=x^2-2x$，求单调区间。",
    "answer": {"kind": "text", "content": "(1) ；(2)证明见详解；(3)", "final": "(1) ；(2)证明见详解；(3)"},
    "solution": "由题意得 $f(x)=(x-1)^2-1$。",
    "difficulty": "L2",
    "grade": "高一",
    "source": {"paper_title": "卡死回归卷", "question_no": "18", "year": 2026, "exam_type": "期中"},
}
# 解析行尾就是 （2）：触发分析块 analysisText → splitInlineSubitems。
Q2 = {
    "schema_version": "2.0",
    "type": "solution",
    "stem": "求证：对任意实数 $x$ 有 $x^2\\geqslant 0$。",
    "answer": {"kind": "text", "content": "证明见解析", "final": "证明见解析"},
    "solution": "由配方法得（1）甲；（2）",
    "difficulty": "L2",
    "grade": "高一",
    "source": {"paper_title": "卡死回归卷", "question_no": "19", "year": 2026, "exam_type": "期中"},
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


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    tag = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
    work = ROOT / ".system_generated" / "batch_open_freeze" / tag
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
        status, body = http_post(base + "/api/pending/batches", {
            "questions": [{"question": Q1}, {"question": Q2}], "source_name": SOURCE_NAME})
        batch_id = str(body.get("batch_id") or "")
        if status != 201 or not batch_id:
            raise RuntimeError("种批次失败 %s: %s" % (status, body))
        result["metrics"]["batch_id"] = batch_id
        check("隔离库种好含行尾小问标记的 2 题批次", status == 201 and bool(batch_id),
              {"status": status, "batch_id": batch_id})

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("console", lambda message: result["console_errors"].append(message.text)
                    if message.type == "error" else None)
            page.on("pageerror", lambda error: result["page_errors"].append(str(error)))
            page.goto(base + "/workspace", wait_until="networkidle")
            item = page.locator(".ws-plugin-item", has_text="录题工作台").first
            expect(item).to_be_visible(timeout=15000)
            item.click()
            canvas = page.frame_locator(CANVAS)
            expect(canvas.locator("#edRoot")).to_be_visible(timeout=20000)
            page.wait_for_timeout(1200)
            frame = None
            for candidate in page.frames:
                try:
                    if candidate.evaluate(
                            "(want) => Boolean(window.__jzoEditorV2)"
                            " && window.__jzoEditorV2.state.slot === want", "stage.center"):
                        frame = candidate
                        break
                except Exception:  # noqa: BLE001 - 跨域 / 已卸载的 frame 跳过
                    continue
            if frame is None:
                raise RuntimeError("找不到画布帧")
            row = canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id)
            expect(row).to_be_visible(timeout=20000)

            started = time.time()
            froze = False
            detail = None
            try:
                row.click(timeout=5000)
                expect(canvas.locator("#edCols")).to_be_visible(timeout=12000)
            except Exception as error:  # noqa: BLE001 - 超时即卡死
                froze = True
                detail = str(error)[:400]
            elapsed = round(time.time() - started, 2)
            result["metrics"]["open_seconds"] = elapsed
            result["metrics"]["open_error"] = detail
            check("点开批次 12 秒内进入审核台（不得卡死）", not froze and elapsed < 12,
                  {"seconds": elapsed, "frozen": froze, "error": detail})

            state = {}
            if not froze:
                state = frame.evaluate(
                    "() => ({mode: window.__jzoEditorV2.state.mode,"
                    " items: window.__jzoEditorV2.state.items.length})")
            check("审核台已切进 review 且两题都在", state.get("mode") == "review"
                  and state.get("items") == 2, state)

            answer = {}
            analysis_lines = 0
            if not froze:
                answer = frame.evaluate(
                    """() => {
                        const blocks = Array.from(document.querySelectorAll('#edRenderBody .ed-q-block'));
                        const value = blocks[0] ? blocks[0].querySelector('.ed-q-answer-value') : null;
                        const ana = blocks[1] ? blocks[1].querySelector('.ed-q-analysis') : null;
                        return {
                            answerText: value ? String(value.textContent || '') : '',
                            answerBrs: value ? value.querySelectorAll('br').length : -1,
                            analysisLines: ana ? Array.from(ana.querySelectorAll('.ed-line'))
                                .map((n) => String(n.textContent || '')) : [],
                        };
                    }""")
                analysis_lines = len(answer.get("analysisLines") or [])
            check("答案行尾 (3) 保留且单独成行（3 段 → 2 个 <br>）",
                  answer.get("answerBrs") == 2 and answer.get("answerText", "").endswith("(3)"),
                  {"answerText": answer.get("answerText"), "answerBrs": answer.get("answerBrs")})
            lines = [str(line) for line in (answer.get("analysisLines") or [])]
            check("解析行尾 （2） 同样切行（两行 .ed-line）",
                  analysis_lines == 2 and bool(lines) and lines[0].startswith("由配方法得")
                  and bool(re.match(r"^[(（]2[)）]", lines[-1])),
                  answer.get("analysisLines"))

            responsive = None
            if not froze:
                try:
                    responsive = page.evaluate("() => 1 + 1")
                except Exception as error:  # noqa: BLE001 - evaluate 失败即主线程仍被占用
                    responsive = "ERR:" + str(error)[:120]
            check("点击后主线程仍可响应 evaluate", responsive == 2, {"value": responsive})
            check("无 console error / page error",
                  not result["console_errors"] and not result["page_errors"],
                  {"console": len(result["console_errors"]), "page": len(result["page_errors"])})

            shot = shots / "review-open.png"
            try:
                page.screenshot(path=str(shot), timeout=8000)
                result["shots"].append(str(shot))
            except Exception as error:  # noqa: BLE001 - 卡死时截图也会超时
                result["metrics"]["screenshot_error"] = str(error)[:200]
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
