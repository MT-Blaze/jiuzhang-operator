# -*- coding: utf-8 -*-
"""本地 VLM 记号归一真机探针（#MINICPM-NOTATION）：两座起真 llama-server 验归一。

用法：``.venv/Scripts/python.exe tools/vlm_notation_probe.py [seat]``
默认 ``notation``＝先面壁 minicpm（题图 question＋公式 formula），再书生
intern（只验公式围栏剥离，本卡硬验收）。

安全上限：JZO_DATA_DIR 隔离到 .system_generated/；全程 127.0.0.1 回环；
单次推理/起服等待 ≤180s；总时长 ≤20 分钟；小合成图避免 RDNA1 大图 hang；
finally 必 stop() 并复验端口关闭；不 taskkill /IM。
产物：.system_generated/vlm-notation-fix/<tag>/probe.toml＋*.png＋probe.log。
"""

from __future__ import annotations

import os
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAG = "notation"
if len(sys.argv) > 1:
    TAG = sys.argv[1].strip() or TAG
EVIDENCE = (ROOT / ".system_generated" / "vlm-notation-fix"
            / (time.strftime("%Y%m%d-%H%M%S") + "-" + TAG))
os.environ["JZO_DATA_DIR"] = str(EVIDENCE / "data")
sys.path.insert(0, str(ROOT))

from app.core import toml_io  # noqa: E402
from app.core.ingest import vlm_weights  # noqa: E402
from app.core.ingest.recognize import vlm_local, vlm_service  # noqa: E402

WAIT_CAP = 180.0
TOTAL_CAP = 20 * 60
STARTED = time.monotonic()
LOG_LINES: list[str] = []


def log(message: str) -> None:
    line = "%s %s" % (time.strftime("%H:%M:%S"), message)
    print(line, flush=True)
    LOG_LINES.append(line)


def budget_left() -> float:
    return TOTAL_CAP - (time.monotonic() - STARTED)


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def wait_port_closed(port: int, seconds: float = 30.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not port_open(port):
            return True
        time.sleep(0.5)
    return False


def _font(size: int):
    from PIL import ImageFont

    for name in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simsun.ttc"):
        try:
            return ImageFont.truetype(name, size), name
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size), "default"
    except TypeError:
        return ImageFont.load_default(), "default"


def make_png(lines: list[str], width: int, height: int, size: int,
             path: Path) -> dict:
    from io import BytesIO

    from PIL import Image, ImageDraw

    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    font, font_name = _font(size)
    top = max(8, (height - len(lines) * (size + 10)) // 2)
    for index, line in enumerate(lines):
        draw.text((20, top + index * (size + 10)), line, fill="black", font=font)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    path.write_bytes(buffer.getvalue())
    return {"path": str(path), "bytes": path.stat().st_size, "font": font_name}


def capture_raw(call, *args, **kwargs) -> tuple[str, dict]:
    """包一层 _chat 只取 raw 文本；识别仍走 recognize_image 原链。"""
    holder: dict = {}
    original = vlm_local._chat

    def spy(*inner_args, **inner_kwargs):
        outcome = original(*inner_args, **inner_kwargs)
        holder["raw"] = str(outcome.get("text") or "")
        return outcome

    vlm_local._chat = spy
    try:
        outcome = call(*args, **kwargs)
    finally:
        vlm_local._chat = original
    return holder.get("raw", ""), outcome


def run_question(png: bytes, ready: dict) -> dict:
    started = time.monotonic()
    raw, outcome = capture_raw(vlm_local.recognize_image, png, ready,
                               kind="question", wait=WAIT_CAP)
    raw_question = vlm_local._question_json(raw) or {}
    normalized = outcome.get("question") if isinstance(
        outcome.get("question"), dict) else {}
    raw_stem = str(raw_question.get("stem") or "")
    normalized_stem = str(normalized.get("stem") or "")
    return {
        "ok": bool(outcome.get("ok")),
        "detail": str(outcome.get("detail") or "")[:300],
        "raw_excerpt": raw[:2000],
        "raw_stem": raw_stem[:600],
        "raw_solution": str(raw_question.get("solution") or "")[:600],
        "normalized_stem": normalized_stem[:600],
        "normalized_solution": str(normalized.get("solution") or "")[:600],
        "normalized_options": [
            {"key": str(row.get("key") or ""),
             "content": str(row.get("content") or "")[:200]}
            for row in normalized.get("options") or [] if isinstance(row, dict)],
        "answer": str(normalized.get("answer") or "")[:200],
        "dollar_before": raw_stem.count("$"),
        "dollar_after": normalized_stem.count("$"),
        "wrapped_added": max(0, normalized_stem.count("$") - raw_stem.count("$")),
        "elapsed_s": round(time.monotonic() - started, 2),
    }


def run_formula(png: bytes, ready: dict) -> dict:
    started = time.monotonic()
    raw, outcome = capture_raw(vlm_local.recognize_image, png, ready,
                               kind="formula", wait=WAIT_CAP)
    latex = str(outcome.get("latex") or "")
    return {
        "ok": bool(outcome.get("ok")),
        "detail": str(outcome.get("detail") or "")[:300],
        "raw_excerpt": raw[:1000],
        "latex": latex[:600],
        "raw_had_fence": "```" in raw,
        "fence_removed": ("```" in raw and "```" not in latex),
        "raw_had_dollar": "$" in raw,
        "elapsed_s": round(time.monotonic() - started, 2),
    }


def run_seat(seat: str, report: dict) -> None:
    info: dict = {"weights_ready": vlm_weights.weights_ready(seat),
                  "label": vlm_weights.SEATS[seat].get("label", seat)}
    report["seats"][seat] = info
    log("座=%s weights_ready=%s" % (seat, info["weights_ready"]))
    if not info["weights_ready"]:
        info["skipped"] = "本座权重不在，未验"
        return
    if budget_left() < 90:
        info["skipped"] = "总时长预算不足 90s，未验"
        log("预算不足，跳过 %s" % seat)
        return
    log("① ensure_ready(%s)（上限 %ds）" % (seat, int(WAIT_CAP)))
    ready = vlm_service.ensure_ready(seat)
    if not ready.get("ok"):
        info["start"] = {"ok": False, "detail": str(ready.get("detail"))[:400]}
        log("起服失败：%s" % ready.get("detail"))
        return
    port = int(str(ready["base_url"]).rsplit(":", 1)[-1])
    info["start"] = {
        "ok": True, "pid": vlm_service._PROC.pid if vlm_service._PROC else 0,
        "port": port, "base_url": ready["base_url"],
    }
    log("实例就绪 pid=%s port=%d" % (info["start"]["pid"], port))
    try:
        if seat == "minicpm":
            log("② 面壁题图 recognize_image(kind=question)")
            q_png = (EVIDENCE / "minicpm_question.png").read_bytes()
            info["question"] = run_question(q_png, ready)
            log("题图 ok=%s 裸$=%d→%d stem=%r %.1fs" % (
                info["question"]["ok"], info["question"]["dollar_before"],
                info["question"]["dollar_after"],
                info["question"]["normalized_stem"][:80],
                info["question"]["elapsed_s"]))
        log("③ %s 公式小图 recognize_image(kind=formula)" % seat)
        f_png = (EVIDENCE / "formula.png").read_bytes()
        info["formula"] = run_formula(f_png, ready)
        log("公式 ok=%s 围栏=%s 剥离=%s latex=%r %.1fs" % (
            info["formula"]["ok"], info["formula"]["raw_had_fence"],
            info["formula"]["fence_removed"], info["formula"]["latex"][:80],
            info["formula"]["elapsed_s"]))
    finally:
        stopped = vlm_service.stop()
        closed = wait_port_closed(port, 30)
        info["stop"] = {
            "ok": bool(stopped.get("ok")), "port": port,
            "port_closed": closed,
            "detail": str(stopped.get("detail") or "")[:200],
        }
        log("停服 %s 端口关闭=%s" % (seat, closed))


def main() -> int:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    report: dict = {
        "meta": {"card": "#MINICPM-NOTATION", "tag": TAG,
                 "started": time.strftime("%Y-%m-%d %H:%M:%S%z"),
                 "evidence_dir": str(EVIDENCE), "wait_cap_s": WAIT_CAP,
                 "total_cap_s": TOTAL_CAP, "python": sys.executable},
        "images": {}, "seats": {}, "final": {}, "verdict": {},
    }
    report["images"]["question"] = make_png(
        ["已知 f(x)=x^2+1，", "求 f(1)="], 560, 180, 30,
        EVIDENCE / "minicpm_question.png")
    report["images"]["formula"] = make_png(
        ["x = 1"], 240, 96, 40, EVIDENCE / "formula.png")
    vlm_service.START_TIMEOUT = int(WAIT_CAP)

    try:
        for seat in ("minicpm", "intern"):
            run_seat(seat, report)
            if budget_left() < 30:
                report["verdict"] = {"passed": 0, "total": 4,
                                     "notes": "总时长预算耗尽，后续座未验"}
                break
    finally:
        port_before = vlm_service._PORT
        stopped = vlm_service.stop()
        closed = not (port_before and port_open(port_before))
        report["final"] = {
            "stop": {"ok": bool(stopped.get("ok")),
                     "detail": str(stopped.get("detail") or "")[:200]},
            "port_before": port_before,
            "port_open_after": not closed,
            "active_pid_after": (vlm_service._PROC.pid
                                 if vlm_service._PROC is not None else 0),
            "elapsed_total_s": round(time.monotonic() - STARTED, 2),
            "budget_left_s": round(budget_left(), 2),
        }
        log("finally stop ok=%s 端口关闭=%s 总耗时 %.1fs" % (
            stopped.get("ok"), closed, report["final"]["elapsed_total_s"]))
        (EVIDENCE / "probe.log").write_text("\n".join(LOG_LINES) + "\n",
                                            encoding="utf-8")

    if not report["verdict"]:
        q = (report["seats"].get("minicpm") or {}).get("question") or {}
        mf = (report["seats"].get("minicpm") or {}).get("formula") or {}
        inf = (report["seats"].get("intern") or {}).get("formula") or {}
        checks = {
            "minicpm_question_delimited": bool(q.get("ok")) and bool(
                q.get("normalized_stem")) and "$" in str(q.get("normalized_stem")),
            "minicpm_formula_no_fence": bool(mf.get("ok")) and "```" not in str(
                mf.get("latex")),
            "intern_formula_no_fence": bool(inf.get("ok")) and "```" not in str(
                inf.get("latex")),
            "ports_closed": all(
                not (info.get("stop") or {}).get("port") or
                (info.get("stop") or {}).get("port_closed")
                for info in report["seats"].values()
                if isinstance(info, dict)),
        }
        report["verdict"] = {
            "checks": checks,
            "passed": sum(1 for value in checks.values() if value),
            "total": len(checks),
            "notes": ("面壁题图裸$=%d→%d；书生围栏原始=%s 剥离=%s；面壁原始带$=%s"
                      % (int(q.get("dollar_before") or 0),
                         int(q.get("dollar_after") or 0),
                         bool(inf.get("raw_had_fence")),
                         bool(inf.get("fence_removed")),
                         bool(q.get("dollar_before")))),
        }
    toml_io.write(EVIDENCE / "probe.toml", report)
    print("EVIDENCE=%s" % EVIDENCE, flush=True)
    return 0 if report["verdict"].get("passed", 0) >= 3 else 1


if __name__ == "__main__":
    sys.exit(main())
