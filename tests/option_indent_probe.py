# -*- coding: utf-8 -*-
"""选项缩进实测探针：把「容器 → 列表 → 项」三层逐层量成像素，并留同题截图。

用法：`.venv\\Scripts\\python.exe tests\\option_indent_probe.py <tag>`

隔离：独立 JZO_DATA_DIR / JZO_PLUGINS_DIR + 随机端口 + 一次性令牌，不碰仓库 data/。
题目一律经 `POST /api/pending/batches` 注入（与老师导入同一条链），再真人点进审核面。
只测量、不改产品代码；改前改后各跑一次，tag 不同，题目与视口完全相同。
"""
from __future__ import annotations

import sys as _sys
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

from app.core import toml_io, wire  # noqa: E402

import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402
from pathlib import Path  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
from app.core.config import plugin_source_root  # noqa: E402


def _use_workspace_temp() -> Path:
    """Chromium 起 profile 要先 mkdtemp；系统 TEMP 被安全软件钉住会 EPERM（editor_probe 同坑）。"""
    temp_dir = ROOT / ".system_generated" / "option_indent" / "_tmp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    for key in ("TEMP", "TMP"):
        os.environ[key] = str(temp_dir)
    import tempfile
    tempfile.tempdir = str(temp_dir)
    return temp_dir


_use_workspace_temp()

PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
EDITOR_ID = "org.jiuzhang.editor"
BANK_ID = "org.jiuzhang.bank-engine"
TOKEN = "option-indent-probe-token"
OUT_ROOT = ROOT / ".system_generated" / "option_indent"

MEASURE_JS = r"""() => {
  const num = (v) => Math.round(v * 100) / 100;
  const rect = (n) => {
    const b = n.getBoundingClientRect();
    return {left: num(b.left), top: num(b.top), right: num(b.right),
            bottom: num(b.bottom), width: num(b.width), height: num(b.height)};
  };
  const body = document.getElementById('edRenderBody');
  if (!body) return {error: 'no #edRenderBody'};
  const bodyBox = rect(body);
  const blocks = [...body.querySelectorAll('.ed-q-block')].map((block, index) => {
    const cs = (n) => getComputedStyle(n);
    const blockCs = cs(block);
    const blockBox = rect(block);
    const stem = block.querySelector('.ed-q-stem');
    const list = block.querySelector('.ed-choices');
    const paneStyle = cs(block.parentElement);
    const out = {
      index: index,
      paneLeft: num(rect(block.parentElement).left),
      panePaddingLeft: paneStyle.paddingLeft,
      bodyLeft: bodyBox.left,
      block: {
        left: blockBox.left, width: blockBox.width,
        paddingLeft: blockCs.paddingLeft, paddingRight: blockCs.paddingRight,
        fontSize: blockCs.fontSize,
      },
      stem: stem ? {left: rect(stem).left, fontSize: cs(stem).fontSize} : null,
      list: null,
    };
    if (!list) return out;
    const listCs = cs(list);
    const listBox = rect(list);
    const items = [...list.children];
    const first = items[0];
    const key = first ? first.querySelector('.ed-choice-key') : null;
    const text = first ? first.querySelector('.ed-choice-text') : null;
    const itemCs = first ? cs(first) : null;
    const keyCs = key ? cs(key) : null;
    const rows = {};
    items.forEach((li, i) => {
      const r = rect(li);
      const clue = String(Math.round(r.top));
      rows[clue] = (rows[clue] || []);
      rows[clue].push({i: i, left: r.left, top: r.top,
                       key: (li.querySelector('.ed-choice-key') || {}).textContent || '',
                       textLeft: (li.querySelector('.ed-choice-text') || li).getBoundingClientRect().left});
    });
    out.list = {
      left: listBox.left, width: listBox.width,
      paddingLeft: listCs.paddingLeft,
      fontSize: listCs.fontSize,
      cols: list.getAttribute('data-cols'),
      columnGap: listCs.columnGap,
      gridColumns: listCs.gridTemplateColumns,
      itemCount: items.length,
      itemPaddingLeft: itemCs ? itemCs.paddingLeft : null,
      itemGap: itemCs ? itemCs.gap : null,
      keyLeft: key ? rect(key).left : null,
      keyWidth: key ? rect(key).width : null,
      keyMinWidth: keyCs ? keyCs.minWidth : null,
      keyFontSize: keyCs ? keyCs.fontSize : null,
      keyText: key ? key.textContent : null,
      textLeft: text ? rect(text).left : null,
      rows: Object.keys(rows).sort((a, b) => Number(a) - Number(b))
        .map((k) => ({top: Number(k), cells: rows[k]})),
      keys: items.map((li) => {
        const k = li.querySelector('.ed-choice-key');
        const r = k ? rect(k) : null;
        return k ? {text: k.textContent, left: r.left, width: r.width} : null;
      }),
      // 三层账：从题卡左边缘 / 从题干左缘 / 从列表边框左缘 分别到 A. 的距离
      fromBlockEdgeToKey: key ? num(rect(key).left - blockBox.left) : null,
      fromContentEdgeToKey: key ? num(rect(key).left - blockBox.left - parseFloat(blockCs.paddingLeft)) : null,
      fromListEdgeToKey: key ? num(rect(key).left - listBox.left) : null,
      fromBodyEdgeToKey: key ? num(rect(key).left - bodyBox.left) : null,
      fromStemEdgeToKey: key && stem ? num(rect(key).left - rect(stem).left) : null,
    };
    return out;
  });
  return {
    body: {left: bodyBox.left, width: bodyBox.width,
           paddingLeft: getComputedStyle(body).paddingLeft,
           paddingRight: getComputedStyle(body).paddingRight,
           fontFamily: getComputedStyle(body).fontFamily,
           baseFontSize: getComputedStyle(document.body).fontSize},
    blocks: blocks,
  };
}"""


def question(stem: str, opts: list[tuple[str, str]]) -> dict:
    return {"type": "single_choice", "stem": stem, "difficulty": "L2",
            "options": [{"key": k, "content": c} for k, c in opts],
            "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
            "solution": "由题意直接可得。", "tags": ["基础"],
            "source": {"paper_title": "选项缩进探针卷", "question_no": "1",
                       "year": 2024, "exam_type": "一模"}}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def request(url: str, payload: object = None) -> tuple[int, dict]:
    data = None if payload is None else wire.dumps(payload, ensure_ascii=False).encode()
    req = urllib.request.Request(url, data=data, method="GET" if data is None else "POST",
                                 headers={"Content-Type": "application/json",
                                          "X-JZO-Token": TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return int(getattr(r, "status", 200)), wire.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        e.close()
        try:
            return e.code, wire.loads(body or "{}")
        except wire.JSONDecodeError:
            return e.code, {"raw": body[:300]}


def wait_health(base: str, proc, log: Path) -> None:
    end = time.time() + 90
    while time.time() < end:
        if proc.poll() is not None:
            raise RuntimeError("服务早退：" + log.read_text(encoding="utf-8", errors="replace")[-1500:])
        try:
            with urllib.request.urlopen(base + "/healthz", timeout=0.6) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("服务未就绪")


def frame_with(page, sel: str, timeout: float = 30):
    end = time.time() + timeout
    while time.time() < end:
        for frame in page.frames:
            try:
                st = frame.evaluate(
                    "s => {const n=document.querySelector(s); if(!n) return null;"
                    "const b=n.getBoundingClientRect(); const c=getComputedStyle(n);"
                    "return {hidden:n.hidden===true, display:c.display, "
                    "visibility:c.visibility, w:b.width, h:b.height};}", sel)
            except Exception:
                continue
            if st and st.get("hidden") is False and st.get("w", 0) > 0 and st.get("h", 0) > 0 \
                    and st.get("display") != "none" and st.get("visibility") != "hidden":
                return frame
        time.sleep(0.2)
    return None


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    tag = sys.argv[1] if len(sys.argv) > 1 else time.strftime("oi%H%M%S")
    out = OUT_ROOT / tag
    if out.exists():
        shutil.rmtree(out)
    data_dir, plugins_dir = out / "data", out / "plugins"
    data_dir.mkdir(parents=True)
    plugins_dir.mkdir(parents=True)
    for pid in (EDITOR_ID, BANK_ID):
        shutil.copytree(PLUGIN_SOURCE_DIR / pid, plugins_dir / pid)
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.pop("JZO_LOCAL_TOKEN", None)
    env.update(JZO_DATA_DIR=str(data_dir), JZO_PLUGINS_DIR=str(plugins_dir),
               JZO_LOCAL_TOKEN=TOKEN, JZO_RESTART_DISABLED="1")
    log_path = out / "server.log"
    handle = log_path.open("w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen([str(ROOT / ".venv" / "Scripts" / "python.exe"), "-m", "uvicorn",
                             "app.main:app", "--host", "127.0.0.1", "--port", str(port),
                             "--log-level", "warning", "--no-server-header"],
                            cwd=str(ROOT), env=env, stdout=handle, stderr=subprocess.STDOUT, text=True)
    report: dict = {"tag": tag, "base": base}
    try:
        wait_health(base, proc, log_path)
        docs = [
            question("已知集合 $A=\\{1, \\frac{1}{2}, 2\\}$，则 $A$ 中元素的个数是（　　）。",
                     [("A", "$\\{1, \\frac{1}{2}\\}$"), ("B", "$\\{2\\}$"),
                      ("C", "$\\{1, 2\\}$"), ("D", "$\\{\\}$")]),
            question("若 $x+y=3$，$xy=2$，则 $x^2+y^2$ 的值是（　　）。",
                     [("A", "$5$"), ("B", "$6$"), ("C", "$7$"), ("D", "$8$")]),
            # 第三题专门把列数压到 2 列：验证第二列起点在改缩进前后仍与第一列各自对齐。
            question("下列集合中，与集合 $\\{x\\mid x^2=1\\}$ 相等的是（　　）。",
                     [("A", "$\\{x\\mid x=1\\}$"), ("B", "$\\{x\\mid x=-1\\}$"),
                      ("C", "$\\{-1,\\ 1\\}$"), ("D", "$\\{1,\\ 1\\}$")]),
        ]
        status, body = request(base + "/api/pending/batches", {"questions": docs})
        batch = str(body.get("batch_id") or "")
        report["seed"] = {"status": status, "batch_id": batch}
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(base + "/workspace", wait_until="networkidle")
            page.locator(".ws-plugin-item", has_text="录题工作台").first.click()
            canvas = frame_with(page, "#edRoot")
            if canvas is None:
                raise RuntimeError("画布帧没出来")
            card = canvas.get_by_label(re.compile("点开审核")).first
            card.wait_for(state="visible", timeout=20000)
            card.click()
            canvas.wait_for_selector(".ed-choices", timeout=25000)
            page.wait_for_timeout(1200)
            data = canvas.evaluate(MEASURE_JS)
            report["measure"] = data
            shots = []
            for i, block in enumerate(canvas.query_selector_all(".ed-q-block")):
                path = out / f"{tag}-q{i + 1}.png"
                block.screenshot(path=str(path))
                shots.append(path.name)
            pane = canvas.locator("#edRenderBody")
            page_shot = out / f"{tag}-pane.png"
            pane.screenshot(path=str(page_shot))
            shots.append(page_shot.name)
            report["shots"] = shots
            browser.close()
    except Exception as exc:
        import traceback
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["trace"] = traceback.format_exc().splitlines()[-6:]
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except Exception:
            proc.kill()
        handle.close()
        (out / f"{tag}-measure.toml").write_text(
            toml_io.dumps(report, default=str), encoding="utf-8")
    # 控制台摘要：三层账目逐层打印
    print(wire.dumps(report, ensure_ascii=False, indent=1)[:20000])
    return 1 if report.get("error") else 0


if __name__ == "__main__":
    sys.exit(main())
