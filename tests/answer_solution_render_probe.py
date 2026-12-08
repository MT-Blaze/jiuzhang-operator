# -*- coding: utf-8 -*-
"""答案 / 解析分块渲染真机探针：数据侧两个字段、渲染侧两块标题。

用法：`.venv\\Scripts\\python.exe tests\\answer_solution_render_probe.py <tag>`

隔离：独立 JZO_DATA_DIR / JZO_PLUGINS_DIR + 随机端口 + 一次性令牌，不碰仓库 data/。
题目一律经 `POST /api/pending/batches` 注入（与老师导入同一条链），再真人点进审核面，
读画布真实 DOM（.ed-q-label / .ed-q-answer / .ed-q-analysis）并留同题截图。

判据（每道题一条）：
  - 答案与解析都有 → 两块标题依次是「答案」「解析」；
  - 只有答案 → 只出现「答案」，解析块整块不存在；
  - 只有解析 → 只出现「解析」，答案块整块不存在；
  - 两个都空 → 一块都不出现（不许留空标题、不许留「答案：」）；
  - 答案很长（解答题一段话）→ 仍只算答案，不被当成解析。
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
    """Chromium 起 profile 要先 mkdtemp；系统 TEMP 被安全软件钉住会 EPERM（同 option_indent 探针）。"""
    temp_dir = ROOT / ".system_generated" / "answer_solution" / "_tmp"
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
TOKEN = "answer-solution-probe-token"
OUT_ROOT = ROOT / ".system_generated" / "answer_solution"

READ_JS = r"""() => {
  const text = (n) => (n ? n.innerText : "").trim();
  const blockOf = (marker) => [...document.querySelectorAll('#edRenderBody .ed-q-block')]
    .find((b) => text(b.querySelector('.ed-q-stem')).indexOf(marker) >= 0) || null;
  const probe = (marker) => {
    const block = blockOf(marker);
    if (!block) return {marker: marker, missing: true};
    return {
      marker: marker,
      labels: [...block.querySelectorAll('.ed-q-label')].map((n) => n.textContent.trim()),
      answerBlocks: [...block.querySelectorAll('.ed-q-answer')].map(text),
      analysisBlocks: [...block.querySelectorAll('.ed-q-analysis')].map(text),
      text: text(block),
    };
  };
  return {
    markers: MARKERS.map(probe),
    blocks: [...document.querySelectorAll('#edRenderBody .ed-q-block')].map((block) => ({
      stem: text(block.querySelector('.ed-q-stem')),
      labels: [...block.querySelectorAll('.ed-q-label')].map((n) => n.textContent.trim()),
      answerBlocks: [...block.querySelectorAll('.ed-q-answer')].map(text),
      analysisBlocks: [...block.querySelectorAll('.ed-q-analysis')].map(text),
    })),
  };
}"""


def question(stem: str, **extra) -> dict:
    doc = {"type": "solution", "stem": stem, "difficulty": "L2",
           "source": {"paper_title": "答案解析渲染探针卷", "question_no": "1",
                      "year": 2024, "exam_type": "一模"}}
    doc.update(extra)
    return doc


MARKERS = ["【都对】", "【只有答案】", "【只有解析】", "【都没有】", "【长答案】"]

LONG_ANSWER = ("（1）当 $a = 0$ 时，原不等式化为 $x \\geqslant 0$，此时解集为 $\\{x \\mid x \\geqslant 0\\}$；"
               "（2）当 $a > 0$ 时，由 $(ax + 1)(x - 1) < 0$ 得 $-\\dfrac{1}{a} < x < 1$；"
               "（3）当 $a < 0$ 时，需按 $-1$、$0$ 与 $a$ 的大小关系分类讨论，"
               "所得解集依次为 $\\{x \\mid x \\ne 1\\}$、$\\{x \\mid x < 1\\}$ 与 $\\left\\{x \\mid -\\dfrac{1}{a} < x < 1\\right\\}$。"
               "综上，实数 $a$ 的取值范围是 $\\left\\{ a \\mid a \\geqslant \\dfrac{1}{3} \\right\\}$。")


def documents():
    return [
        # 1. 答案 + 解析：选择题，答案只有一个字母，解析是一段过程。
        question("【都对】已知集合 $A=\\{1,2,3\\}$，则下列结论正确的是（　　）。",
                 type="single_choice",
                 options=[{"key": "A", "content": "$1 \\notin A$"},
                          {"key": "B", "content": "$3 \\in A$"},
                          {"key": "C", "content": "$A = \\varnothing$"},
                          {"key": "D", "content": "$4 \\in A$"}],
                 answer={"kind": "choice", "choice_keys": ["B"], "final": "B"},
                 solution="由 $3 \\in A$ 直接可得 B 正确。\n\n其余三项都与 $A=\\{1,2,3\\}$ 矛盾。"),
        # 2. 只有答案：填空题，没有 solution 键。
        question("【只有答案】已知 $a>0$，则 $a+\\dfrac{1}{a}$ 的最小值为\\fillin",
                 type="fill_blank",
                 answer={"kind": "expression", "content": "2", "final": "2"}),
        # 3. 只有解析：没有 answer 键，只有解题过程。
        question("【只有解析】求函数 $y=x^2-2x+3$ 的最小值。",
                 solution="配方得 $y=(x-1)^2+2$。\n\n所以当 $x=1$ 时取最小值 $2$。"),
        # 4. 两个都空：answer 与 solution 两个键都不在。
        question("【都没有】判断函数 $y=x$ 的奇偶性。"),
        # 5. 答案很长：解答题的一段话答案 + 一段解析，答案不许被当成解析。
        question("【长答案】已知函数 $f(x)=ax^2+(1-a)x+a-2$，讨论 $a$ 的取值。",
                 answer={"kind": "text", "content": LONG_ANSWER, "final": LONG_ANSWER},
                 solution="按 $a=0$、$a>0$、$a<0$ 三档分类即可，过程见答案。"),
    ]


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


def judge(rows: list[dict]) -> list[dict]:
    """判据只认渲染出来的 DOM：标题串与两块各自在不在。"""
    by_marker = {row.get("marker"): row for row in rows}
    checks = []

    def check(name: str, ok: bool, detail: dict) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    both = by_marker.get("【都对】", {})
    check("both_has_two_labels",
          both.get("labels") == ["答案", "解析"],
          {"labels": both.get("labels")})
    check("both_blocks_are_separate",
          len(both.get("answerBlocks") or []) == 1
          and len(both.get("analysisBlocks") or []) == 1,
          {"answer": both.get("answerBlocks"), "analysis": both.get("analysisBlocks")})
    check("both_answer_block_is_answer_only",
          bool(both.get("answerBlocks")) and "答案：" not in both.get("answerBlocks")[0]
          and "由 $3" not in (both.get("answerBlocks")[0] if both.get("answerBlocks") else ""),
          {"answer": both.get("answerBlocks")})

    only_answer = by_marker.get("【只有答案】", {})
    check("answer_only_one_label",
          only_answer.get("labels") == ["答案"],
          {"labels": only_answer.get("labels")})
    check("answer_only_no_analysis_block",
          not only_answer.get("analysisBlocks"),
          {"analysis": only_answer.get("analysisBlocks")})

    only_solution = by_marker.get("【只有解析】", {})
    check("solution_only_one_label",
          only_solution.get("labels") == ["解析"],
          {"labels": only_solution.get("labels")})
    check("solution_only_no_answer_block",
          not only_solution.get("answerBlocks"),
          {"answer": only_solution.get("answerBlocks")})

    neither = by_marker.get("【都没有】", {})
    check("neither_has_no_label",
          neither.get("labels") == [],
          {"labels": neither.get("labels")})
    check("neither_has_no_blocks",
          not neither.get("answerBlocks") and not neither.get("analysisBlocks"),
          {"answer": neither.get("answerBlocks"), "analysis": neither.get("analysisBlocks")})
    check("neither_has_no_answer_colon",
          "答案：" not in (neither.get("text") or ""),
          {"text": neither.get("text")})

    long = by_marker.get("【长答案】", {})
    long_answer = (long.get("answerBlocks") or [""])[0]
    long_analysis = (long.get("analysisBlocks") or [""])[0]
    # 公式在 innerText 里被 MathJax 的 SVG 拆成多行，判据只认纯文字标记。
    check("long_answer_stays_in_answer_block",
          long.get("labels") == ["答案", "解析"]
          and len(long.get("answerBlocks") or []) == 1
          and "（3）当" in long_answer and "综上，实数" in long_answer
          and "（3）当" not in long_analysis,
          {"labels": long.get("labels"), "answer_len": len(long_answer)})
    return checks


def judge_real(row: dict, doc: dict) -> list[dict]:
    """真题那一块：答案原样进答案块，解析首句进解析块，两边不串门。"""
    answer_text = str(((doc.get("answer") or {}).get("final")
                        or (doc.get("answer") or {}).get("content") or "")).strip()
    solution_text = str(doc.get("solution") or "").strip()
    head = re.sub(r"\$[^$]*\$", "", solution_text.splitlines()[0] if solution_text else "")[:10]
    labels = row.get("labels") or []
    answer_block = (row.get("answerBlocks") or [""])[0]
    analysis_block = (row.get("analysisBlocks") or [""])[0]
    checks = [
        {"name": "real_doc_has_two_labels", "ok": labels == ["答案", "解析"],
         "detail": {"labels": labels}},
        {"name": "real_answer_is_its_own_block",
         "ok": bool(answer_text) and answer_text in answer_block
         and (not head or head not in answer_block),
         "detail": {"answer": answer_block, "expected": answer_text}},
        {"name": "real_solution_is_its_own_block",
         "ok": bool(head) and head in analysis_block,
         "detail": {"analysis_head": analysis_block[:80], "expected_head": head}},
    ]
    return checks


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    tag = sys.argv[1] if len(sys.argv) > 1 else time.strftime("as%H%M%S")
    # 可选：--doc <doc_json 文件> 追加一道**真题**（answer / solution 原样），
    # 用来出「同一道真题改前改后」的对照，不改探针自带的五组判据。
    real_doc = None
    if "--doc" in sys.argv:
        raw = Path(sys.argv[sys.argv.index("--doc") + 1]).read_text(encoding="utf-8")
        real_doc = wire.loads(raw)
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
        docs = documents()
        if real_doc is not None:
            keep = ("type", "stem", "options", "answer", "solution", "difficulty", "source")
            docs.append({key: real_doc[key] for key in keep if key in real_doc})
        report["real_doc_id"] = str(real_doc.get("id") or "") if real_doc else ""
        status, body = request(base + "/api/pending/batches", {"questions": docs})
        batch = str(body.get("batch_id") or "")
        report["seed"] = {"status": status, "batch_id": batch, "body": body}
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(base + "/workspace", wait_until="networkidle")
            page.locator(".ws-plugin-item", has_text="录题工作台").first.click()
            canvas = frame_with(page, "#edRoot")
            if canvas is None:
                raise RuntimeError("画布帧没出来")
            card = canvas.get_by_label(re.compile("点开审核")).first
            card.wait_for(state="visible", timeout=20000)
            card.click()
            canvas.wait_for_selector(".ed-q-block", timeout=25000)
            page.wait_for_timeout(1500)
            rows = canvas.evaluate(READ_JS.replace("MARKERS", wire.dumps(MARKERS, ensure_ascii=False)))
            report["render"] = rows["markers"]
            checks = judge(rows["markers"])
            if real_doc is not None and rows.get("blocks"):
                report["real"] = rows["blocks"][-1]
                checks += judge_real(rows["blocks"][-1], real_doc)
            report["checks"] = checks
            shots = []
            blocks = canvas.query_selector_all(".ed-q-block")
            for index, block in enumerate(blocks):
                path = out / f"{tag}-q{index + 1}.png"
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
    checks = report.get("checks") or []
    passed = sum(1 for item in checks if item.get("ok"))
    report["passed"], report["total"] = passed, len(checks)
    print(wire.dumps(report, ensure_ascii=False, indent=1)[:30000])
    print(f"PROBE passed={passed}/{len(checks)}")
    return 0 if (passed == len(checks) and not report.get("error")) else 1


if __name__ == "__main__":
    sys.exit(main())
