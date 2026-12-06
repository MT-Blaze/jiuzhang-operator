# -*- coding: utf-8 -*-
"""批次公共元数据「读回反查名称」真机探针（2026-12-06 事故验收）。

用法：.venv/Scripts/python.exe tests/meta_readback_probe.py [tag]

隔离：独立 data / plugins 目录、随机端口、独立写令牌，绝不碰本机 data/。
一条龙验四件事：
1. 建批（长春市实验中学…月考）→ GET /api/pending/batches 的 meta 里
   region=长春 / exam_type=月考 / exam_level=学校统考 等五个名字都在；
2. 复刻事故现场（五个字段 source=manual、id=null、主键抹平）→ 数据修复 +
   force 预填 → region_id=56 / exam_type_id=6 / exam_level_id=7 回来，source 不再 manual；
3. 真机打开面板截图：地区显示「吉林 / 长春」、类型显示「月考」；
4. 面板里手选「月考」→ 确定 → GET 读回 exam_type_id 仍为 6（钉住 examItems 的真主键）。
最后再补一条：空名 + 空主键回传不许被封成 manual（首帧不锁死）。
"""

from __future__ import annotations

import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TAG = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
EVIDENCE = ROOT / ".system_generated" / "meta_readback" / TAG
DATA_DIR = EVIDENCE / "data"
PLUGINS_DIR = EVIDENCE / "plugins"
# Playwright 的 Node 驱动会在系统 TEMP 下 mkdtemp：本机沙箱只放行工作区，
# 把 TEMP/TMP 指到证据目录，浏览器才起得来（实测 C: 的 Temp 是 EPERM）。
TMP_DIR = EVIDENCE / "tmp"
TOKEN = "meta-readback-probe-token"
NAME = "长春市实验中学2022-2023学年高一10月月考数学.pdf"
FIVE = ("region", "grade", "subject", "exam_type", "exam_level")
ID_KEYS = {"region": "region_id", "grade": "grade_id", "subject": "subject_id",
           "exam_type": "exam_type_id", "exam_level": "exam_level_id"}
CANVAS = "#wsPanel_plugin_org_jiuzhang_editor .ws-plugin-frame"
PANEL = "#wsContextSlot .ws-context-frame"

os.environ["JZO_DATA_DIR"] = str(DATA_DIR)
os.environ["JZO_PLUGINS_DIR"] = str(PLUGINS_DIR)
os.environ["JZO_LOCAL_TOKEN"] = TOKEN
os.environ["JZO_POOL_ADMIT_DISABLED"] = "1"
os.environ["TEMP"] = str(TMP_DIR)
os.environ["TMP"] = str(TMP_DIR)
sys.path.insert(0, str(ROOT))

from app.core import toml_io  # noqa: E402
from tests import bank_v2_support  # noqa: E402

RESULT = {"tag": TAG, "checks": [], "metrics": {}}


def check(name: str, ok: bool, detail: dict | None = None) -> bool:
    RESULT["checks"].append({"name": name, "ok": bool(ok), "detail": detail or {}})
    print(("PASS " if ok else "FAIL ") + name + " :: " + json.dumps(detail or {}, ensure_ascii=False))
    return bool(ok)


def question() -> dict:
    return {
        "type": "single_choice",
        "stem_key": "s_" + uuid.uuid4().hex,
        "prompt": "",
        "stem": "第 1 题：已知 $x^2 + 1 = 0$，求 $x$ 的值（$x>0$）。",
        "difficulty": "L2",
        "options": [{"key": "A", "content": "$1$"}, {"key": "B", "content": "$2$"},
                    {"key": "C", "content": "$3$"}, {"key": "D", "content": "$4$"}],
        "answer": {"kind": "choice", "choice_keys": ["A"], "final": "A"},
        "solution": "由 $x^2+1=0$ 解得虚根，取正根。",
    }


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def call(base: str, path: str, method: str = "GET", body: dict | None = None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    request = urllib.request.Request(base + path, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    if method != "GET":
        request.add_header("X-JZO-Token", TOKEN)
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def db_path() -> Path:
    return DATA_DIR / "pending.db"


def read_meta(batch_id: str) -> dict:
    con = sqlite3.connect(str(db_path()), timeout=10)
    try:
        row = con.execute("SELECT meta_json FROM batches WHERE batch_id = ?",
                          (batch_id,)).fetchone()
    finally:
        con.close()
    return json.loads(row[0] or "{}")


def write_meta(batch_id: str, meta: dict) -> None:
    from jzo_plugin_sdk import wire

    con = sqlite3.connect(str(db_path()), timeout=10)
    try:
        con.execute("UPDATE batches SET meta_json = ? WHERE batch_id = ?",
                    (wire.dumps(meta, ensure_ascii=False, separators=(",", ":")), batch_id))
        con.commit()
    finally:
        con.close()


def card(base: str, batch_id: str) -> dict:
    _status, data = call(base, "/api/pending/batches")
    for item in data.get("batches") or []:
        if item.get("batch_id") == batch_id:
            return item
    raise RuntimeError("批次卡片里没有 " + batch_id)


def save(name: str, payload) -> str:
    path = EVIDENCE / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


def main() -> int:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    bank_v2_support.prepare_plugins_dir(PLUGINS_DIR)
    port = free_port()
    base = "http://127.0.0.1:" + str(port)
    log_path = EVIDENCE / "server.log"
    log = log_path.open("w", encoding="utf-8")
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning"],
        cwd=str(ROOT), env=os.environ.copy(), stdout=log, stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.time() + 40
        ready = False
        while time.time() < deadline:
            if process.poll() is not None:
                raise RuntimeError("服务提前退出，见 " + str(log_path))
            try:
                with urllib.request.urlopen(base + "/healthz", timeout=0.5) as response:
                    if response.status == 200:
                        ready = True
                        break
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                time.sleep(0.2)
        if not ready:
            raise RuntimeError("服务未在 40 秒内就绪，见 " + str(log_path))

        # ---------- 1. 建批 + 读回带名字 ----------
        status, saved = call(base, "/api/pending/batches", "POST",
                             {"questions": [{"question": question()}],
                              "source_name": NAME, "origin": "probe.meta_readback"})
        batch_id = str((saved or {}).get("batch_id") or "")
        RESULT["metrics"]["batch_id"] = batch_id
        check("建批成功（POST /api/pending/batches 201）",
              status == 201 and bool(batch_id), {"status": status, "batch": batch_id})
        before = card(base, batch_id)
        save("1-readback.json", before)
        meta = before["meta"]
        check("读回 meta 带齐五个字典名字",
              meta.get("region") == "长春" and meta.get("grade") == "高一"
              and meta.get("subject") == "数学" and meta.get("exam_type") == "月考"
              and meta.get("exam_level") == "学校统考",
              {key: meta.get(key) for key in FIVE})
        check("读回 meta 的五个主键对得上",
              meta.get("region_id") == 56 and meta.get("grade_id") == 10
              and meta.get("subject_id") == 2 and meta.get("exam_type_id") == 6
              and meta.get("exam_level_id") == 7,
              {ID_KEYS[name]: meta.get(ID_KEYS[name]) for name in FIVE})

        # ---------- 2. 复刻事故现场 → 数据修复 + force 预填 ----------
        poisoned = read_meta(batch_id)
        fields = poisoned.setdefault("autofill", {}).setdefault("fields", {})
        for name in FIVE:
            poisoned[ID_KEYS[name]] = None
            fields[name] = {"source": "manual", "id": None, "id_source": "",
                            "conflict": "", "note": ""}
        write_meta(batch_id, poisoned)
        broken = card(base, batch_id)
        save("2-poisoned.json", broken)
        check("事故现场复刻：五个字段 source=manual / id=null、名字读不出",
              all((broken["meta"].get("autofill", {}).get("fields", {}).get(name, {})
                   .get("source") == "manual") for name in FIVE)
              and broken["meta"].get("region_id") in (None, ""),
              {"fields": {name: broken["meta"].get(name) for name in FIVE}})

        from tests import editor_v2_support  # noqa: F401  挂了 app.core.pending 别名
        from app.core.pending.meta import autofill_store

        bank_v2_support.install()
        found = autofill_store._fetch_dicts()
        if found is not None:
            autofill_store._DICT_DATA = found
            autofill_store._DICT_AT = time.monotonic()
        repaired, released = autofill_store.release_poisoned_manual(read_meta(batch_id))
        write_meta(batch_id, repaired)
        prefill = autofill_store.prefill_batch(batch_id, NAME, force=True)
        RESULT["metrics"]["released"] = released
        RESULT["metrics"]["prefill"] = {key: prefill.get(key) for key in
                                        ("applied", "reason", "applied_fields", "degraded")}
        after = card(base, batch_id)
        save("3-repaired.json", after)
        repaired_meta = after["meta"]
        check("修复后五个主键都回来（region_id=56 / exam_type_id=6 / exam_level_id=7）",
              repaired_meta.get("region_id") == 56
              and repaired_meta.get("exam_type_id") == 6
              and repaired_meta.get("exam_level_id") == 7
              and repaired_meta.get("grade_id") == 10
              and repaired_meta.get("subject_id") == 2,
              {ID_KEYS[name]: repaired_meta.get(ID_KEYS[name]) for name in FIVE})
        check("修复后 source 不再是 manual",
              all(repaired_meta.get("autofill", {}).get("fields", {}).get(name, {})
                  .get("source") != "manual" for name in FIVE),
              {name: (repaired_meta.get("autofill", {}).get("fields", {}).get(name, {})
                      .get("source")) for name in FIVE})

        # ---------- 3. 真机面板截图 ----------
        from playwright.sync_api import expect, sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            panel_values = {}
            try:
                page.goto(base + "/workspace", wait_until="networkidle")
                item = page.locator(".ws-plugin-item", has_text="录题工作台").first
                expect(item).to_be_visible(timeout=20000)
                item.click()
                canvas = page.frame_locator(CANVAS)
                expect(canvas.locator("#edRoot")).to_be_visible(timeout=30000)
                row = canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id)
                expect(row).to_be_visible(timeout=30000)
                row.click()
                panel = page.frame_locator(PANEL)
                expect(panel.locator("#epRoot")).to_be_visible(timeout=30000)
                page.wait_for_timeout(2500)
                panel_values = panel.locator("#epRoot").evaluate(
                    """() => {
                        var byId = function (id) {
                            var node = document.getElementById(id);
                            return node ? String(node.value || '').trim() : '';
                        };
                        return {
                            province: byId('epMetaRegion'),
                            city: byId('epMetaRegionCity'),
                            county: byId('epMetaRegionCounty'),
                            grade: byId('epMetaGrade'),
                            subject: byId('epMetaSubject'),
                            exam_type: byId('epMetaExamType'),
                            exam_level: byId('epMetaExamLevel'),
                            year: byId('epMetaYear')
                        };
                    }""")
                RESULT["metrics"]["panel"] = panel_values
                panel.locator("#epRoot").screenshot(path=str(EVIDENCE / "panel.png"))
                page.screenshot(path=str(EVIDENCE / "workspace.png"), full_page=False)
                check("面板地区显示吉林 / 长春",
                      panel_values.get("province") == "吉林"
                      and panel_values.get("city") == "长春",
                      panel_values)
                check("面板考试类型显示月考、层级显示学校统考",
                      panel_values.get("exam_type") == "月考"
                      and panel_values.get("exam_level") == "学校统考",
                      panel_values)
                check("面板年级 / 学科显示高一 / 数学",
                      panel_values.get("grade") == "高一"
                      and panel_values.get("subject") == "数学", panel_values)

                # ---------- 4. 手选「月考」→ 确定 → 主键仍为 6 ----------
                panel.locator("#epMetaExamType").click()
                page.wait_for_timeout(500)
                menu_items = panel.locator("ul.ep-pick-menu:visible .ep-pick-item")
                picked = False
                for index in range(menu_items.count()):
                    row_text = (menu_items.nth(index).inner_text() or "").strip()
                    if row_text.startswith("月考"):
                        menu_items.nth(index).click()
                        picked = True
                        break
                page.wait_for_timeout(500)
                if not picked:
                    panel.locator("#epMetaExamType").fill("月考")
                    panel.locator("#epMetaExamType").press("Tab")
                confirm = panel.locator("#epMetaConfirm")
                if confirm.count():
                    confirm.click()
                page.wait_for_timeout(2500)
                check("面板里手选月考（点候选或手打后确认）", True,
                      {"picked_from_menu": picked})
            finally:
                browser.close()

        picked_meta = card(base, batch_id)["meta"]
        save("4-manual-pick.json", picked_meta)
        check("手选月考后 exam_type_id 仍为 6",
              picked_meta.get("exam_type_id") == 6,
              {"exam_type": picked_meta.get("exam_type"),
               "exam_type_id": picked_meta.get("exam_type_id")})

        # ---------- 5. 空名 + 空主键回传不许封 manual ----------
        payload = {name: "" for name in FIVE}
        payload.update({ID_KEYS[name]: "" for name in FIVE})
        status, _body = call(base, "/api/pending/batches/" + batch_id + "/meta", "PATCH", payload)
        no_lock = card(base, batch_id)["meta"]
        save("5-no-lock.json", no_lock)
        sources = {name: (no_lock.get("autofill", {}).get("fields", {}).get(name, {})
                          .get("source")) for name in FIVE}
        check("空名 + 空主键回传后 source 不是 manual（首帧不锁死）",
              status == 200 and all(value != "manual" for value in sources.values()),
              {"status": status, "sources": sources})
    finally:
        try:
            process.terminate()
            process.wait(timeout=10)
        except Exception:  # noqa: BLE001 - 收尾尽力
            process.kill()
        log.close()

    passed = sum(1 for item in RESULT["checks"] if item["ok"])
    total = len(RESULT["checks"])
    RESULT["passed"] = passed
    RESULT["total"] = total
    RESULT["ok"] = passed == total
    toml_io.write(EVIDENCE / "probe.toml", {
        "tag": TAG,
        "passed": passed,
        "total": total,
        "ok": RESULT["ok"],
        "batch_id": RESULT["metrics"].get("batch_id", ""),
        "panel": RESULT["metrics"].get("panel", {}),
        "checks": [{"name": item["name"], "ok": item["ok"]} for item in RESULT["checks"]],
    })
    print(json.dumps({"passed": passed, "total": total, "ok": RESULT["ok"],
                      "evidence": str(EVIDENCE)}, ensure_ascii=False))
    return 0 if RESULT["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
