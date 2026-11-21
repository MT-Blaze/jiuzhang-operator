# -*- coding: utf-8 -*-
"""本地 VLM 死实例粘性修复真机探针（#VLM-STICKY）：起真实 llama-server 后点杀验证重起链。

用法：``.venv/Scripts/python.exe tools/vlm_sticky_probe.py [seat]``（默认最小座 intern）

安全上限：JZO_DATA_DIR 隔离到 .system_generated/；只对已知子 PID 点杀
（taskkill /PID <pid> /T /F，严禁 /IM）；单次等待 ≤180s；总时长 ≤20 分钟；
全程 127.0.0.1 回环，出网零；finally 必 stop() 并复验端口关闭。
产物：.system_generated/vlm-sticky-fix/<tag>/probe.toml＋baseline.png＋probe.log。
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAG = "intern"
if len(sys.argv) > 1:
    TAG = sys.argv[1].strip() or TAG
EVIDENCE = (ROOT / ".system_generated" / "vlm-sticky-fix"
            / (time.strftime("%Y%m%d-%H%M%S") + "-" + TAG))
os.environ["JZO_DATA_DIR"] = str(EVIDENCE / "data")
sys.path.insert(0, str(ROOT))

from app.core import toml_io  # noqa: E402
from app.core.ingest.recognize import vlm_local, vlm_service  # noqa: E402
from app.core.ingest import vlm_weights  # noqa: E402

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


def make_png() -> bytes:
    from io import BytesIO

    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (240, 96), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.load_default(size=40)
    except TypeError:
        font = ImageFont.load_default()
    draw.text((24, 24), "x=1", fill="black", font=font)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def induce_bad_image(base_url: str, token: str) -> dict:
    """故意发非图片 data URL，看 llama-server 实际状态码与文案（只记录，不假定）。"""
    import base64
    import urllib.error
    import urllib.request

    from app.core import wire

    bogus = base64.b64encode(b"not-a-png").decode("ascii")
    payload = {
        "model": "local-vlm",
        "messages": [{"role": "user", "content": [
            {"type": "image_url",
             "image_url": {"url": "data:image/png;base64," + bogus}},
            {"type": "text", "text": "转写图中的公式"},
        ]}],
        "temperature": 0.1,
        "max_tokens": 64,
    }
    request = urllib.request.Request(
        base_url.rstrip("/") + "/v1/chat/completions",
        data=wire.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + token},
        method="POST")
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = response.read(2048).decode("utf-8", errors="replace")
            return {"attempted": True, "status": int(response.status),
                    "body": body[:600], "elapsed_s": round(time.monotonic() - started, 2)}
    except urllib.error.HTTPError as exc:
        try:
            body = (exc.read() or b"")[:2048].decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001 - 错误体读不到不影响记录状态码
            body = ""
        return {"attempted": True, "status": int(exc.code), "body": body[:600],
                "mtmd_body": vlm_local.is_mtmd_failure(exc.code, body),
                "elapsed_s": round(time.monotonic() - started, 2)}
    except Exception as exc:  # noqa: BLE001 - 探针如实记录
        return {"attempted": True, "status": 0,
                "body": ("%s: %s" % (type(exc).__name__, exc))[:600],
                "elapsed_s": round(time.monotonic() - started, 2)}


def main() -> int:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    report: dict = {
        "meta": {"card": "#VLM-STICKY", "tag": TAG,
                 "started": time.strftime("%Y-%m-%d %H:%M:%S%z"),
                 "evidence_dir": str(EVIDENCE), "wait_cap_s": WAIT_CAP,
                 "total_cap_s": TOTAL_CAP, "python": sys.executable},
        "seat": {}, "baseline": {}, "kill": {}, "recover": {},
        "mtmd": {}, "final": {}, "verdict": {},
    }
    seat = TAG
    if seat not in vlm_weights.SEATS:
        log("未知座 %s，可用：%s" % (seat, ", ".join(vlm_weights.SEATS)))
        return 2
    report["seat"] = {
        "key": seat,
        "label": vlm_weights.SEATS[seat].get("label", seat),
        "weights_ready": vlm_weights.weights_ready(seat),
    }
    log("座=%s weights_ready=%s" % (seat, report["seat"]["weights_ready"]))
    if not report["seat"]["weights_ready"]:
        report["verdict"] = {"passed": 0, "total": 1, "notes": "本座权重不在，未验"}
        toml_io.write(EVIDENCE / "probe.toml", report)
        return 2

    vlm_service.START_TIMEOUT = int(WAIT_CAP)
    png = make_png()
    (EVIDENCE / "baseline.png").write_bytes(png)
    report["baseline"]["png_bytes"] = len(png)

    try:
        log("① ensure_ready 起真实例（上限 %ds）" % int(WAIT_CAP))
        ready = vlm_service.ensure_ready(seat)
        if not ready.get("ok"):
            report["baseline"] = {"ok": False, "detail": str(ready.get("detail"))[:300]}
            log("起服失败：%s" % ready.get("detail"))
            return 1
        pid = vlm_service._PROC.pid
        port = int(ready["base_url"].rsplit(":", 1)[-1])
        report["baseline"].update({
            "ok": True, "pid": pid, "port": port, "base_url": ready["base_url"],
            "token_len": len(str(ready.get("token") or "")),
            "seat": ready.get("seat"),
        })
        log("实例就绪 pid=%d port=%d token_len=%d"
            % (pid, port, report["baseline"]["token_len"]))

        log("② 合成图基线 recognize（kind=formula，单次 ≤%ds）" % int(WAIT_CAP))
        started = time.monotonic()
        baseline = vlm_local.recognize_image(
            png, ready, kind="formula", wait=WAIT_CAP)
        report["baseline"].update({
            "recognize_ok": bool(baseline.get("ok")),
            "latex": str(baseline.get("latex") or "")[:120],
            "detail": str(baseline.get("detail") or "")[:300],
            "elapsed_s": round(time.monotonic() - started, 2),
        })
        log("基线 ok=%s latex=%r %.1fs" % (
            baseline.get("ok"), report["baseline"]["latex"],
            report["baseline"]["elapsed_s"]))
        if not baseline.get("ok"):
            report["verdict"] = {"passed": 0, "total": 1,
                                 "notes": "基线就失败，重起链未验证"}
            return 1

        log("③ 外部崩溃：只点杀已知子 PID %d（/T /F，不碰 _PROC）" % pid)
        kill = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True, text=True, timeout=60)
        closed = wait_port_closed(port, 30)
        report["kill"] = {
            "command": "taskkill /PID %d /T /F" % pid,
            "rc": kill.returncode,
            "stdout": (kill.stdout or "").strip()[:300],
            "stderr": (kill.stderr or "").strip()[:300],
            "port": port, "port_closed": closed,
        }
        log("点杀 rc=%d 端口关闭=%s" % (kill.returncode, closed))

        log("④ 旧 endpoint 再 recognize：期望连接被拒→自动停旧起新→同题重试成功")
        started = time.monotonic()
        recovered = vlm_local.recognize_image_recovering(
            png, ready, kind="formula", budget={"left": 1}, wait=WAIT_CAP)
        new_ep = recovered.get("endpoint") if isinstance(
            recovered.get("endpoint"), dict) else {}
        new_pid = vlm_service._PROC.pid if vlm_service._PROC is not None else 0
        report["recover"] = {
            "ok": bool(recovered.get("ok")),
            "restarted": bool(recovered.get("restarted")),
            "fail_kind_first": str(recovered.get("fail_kind") or ""),
            "detail": str(recovered.get("detail") or "")[:400],
            "latex": str(recovered.get("latex") or "")[:120],
            "old_base_url": ready["base_url"],
            "new_base_url": str(new_ep.get("base_url") or ""),
            "port_changed": bool(new_ep.get("base_url")
                                 and new_ep["base_url"] != ready["base_url"]),
            "token_changed": bool(new_ep.get("token")
                                  and new_ep["token"] != ready.get("token")),
            "new_pid": new_pid,
            "elapsed_s": round(time.monotonic() - started, 2),
        }
        log("恢复 ok=%s restarted=%s 新端口=%s 端口变了=%s 令牌变了=%s %.1fs" % (
            report["recover"]["ok"], report["recover"]["restarted"],
            report["recover"]["new_base_url"], report["recover"]["port_changed"],
            report["recover"]["token_changed"], report["recover"]["elapsed_s"]))

        active = vlm_service.endpoint() or {}
        if report["recover"]["ok"] and active:
            log("⑤ 尝试诱发真 mtmd-500：发给新实例非图片 data URL")
            report["mtmd"] = induce_bad_image(active["base_url"], active["token"])
            log("诱发结果 status=%s mtmd=%s body=%r" % (
                report["mtmd"].get("status"), report["mtmd"].get("mtmd_body"),
                str(report["mtmd"].get("body"))[:160]))
        else:
            report["mtmd"] = {"attempted": False,
                              "note": "恢复未成功，跳过诱发"}
            log("⑤ 跳过：恢复未成功")

        passed = sum(1 for key in ("ok", "restarted", "port_changed", "token_changed")
                     if report["recover"].get(key))
        report["verdict"] = {
            "passed": passed, "total": 4,
            "notes": "基线 ok=%s；点杀端口关闭=%s；恢复 ok=%s；mtmd 诱发=%s"
                     % (baseline.get("ok"), closed, recovered.get("ok"),
                        "已记录实际状态码" if report["mtmd"].get("attempted")
                        else "未诱发"),
        }
    finally:
        log("⑥ finally stop() 并复验端口关闭")
        port_before = vlm_service._PORT
        stopped = vlm_service.stop()
        report["final"] = {
            "stop": stopped,
            "port_before": port_before,
            "port_open_after": bool(port_before and port_open(port_before)),
            "active_pid_after": (vlm_service._PROC.pid
                                 if vlm_service._PROC is not None else 0),
            "elapsed_total_s": round(time.monotonic() - STARTED, 2),
            "budget_left_s": round(budget_left(), 2),
        }
        log("stop ok=%s port_closed=%s 总耗时 %.1fs" % (
            stopped.get("ok"), stopped.get("port_closed"),
            report["final"]["elapsed_total_s"]))
        (EVIDENCE / "probe.log").write_text("\n".join(LOG_LINES) + "\n",
                                            encoding="utf-8")
        toml_io.write(EVIDENCE / "probe.toml", report)
        print("EVIDENCE=%s" % EVIDENCE, flush=True)

    return 0 if report["verdict"].get("passed", 0) >= 3 else 1


if __name__ == "__main__":
    sys.exit(main())
