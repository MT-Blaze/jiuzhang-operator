# -*- coding: utf-8 -*-
r"""真机探针：切批时上一批排队的自动同步，绝不许写进新批（2026-12-06 现场事故）。

现场：B-002 建批时 region_id=71（大庆）是对的，另一个客户端整页启动后立即 PATCH，
用上一批的 44（抚顺）覆盖了它，mark_manual 记成 source=manual 从此锁死。第一道修法在
dist/ui_std_name.js：切批时 clearTimeout(metaSyncTimer)、applyMetaSync / applyNameSync
在 metaLoading 或 metaBatchId 不匹配时直接不发。

2026-12-07 回归（路径 0）：metaBatchId 只在 loadBatchMeta 成功时赋值，而「列表选中」与
「同一批再点一次」这两条路根本不走 loadBatchMeta —— 守卫于是把这一批**自己的**同步也
当成上一批的静默丢掉（点开列表里已选中的那一批，卷名/年级/地区/学校/层级全存不上，
面板还会被重画成空）。修法是补「认领」：applyListSelection 与 syncBatchContext 早退分支
都调 claimBatchMeta(这一批)，把 meta 所有权明确交给面板当前摆着的那一批；守卫条件本身
一个字节都没放宽。

本探针在真浏览器里跑四条路径（隔离数据目录 + 独立端口，不碰本机 data/）：
0. **方案 B（2026-12-29）**：批次列表态不认领任何批次——辅助栏批次公共元数据所有字段
   显示为空、批次号不显示，列表里改层级/年级不发 PATCH、旧批 meta 与题面不动；
   点开 A 那一行进入审核台后才显示并同步 A 的 meta，再换学校/地区/年级/层级，
   断言 PATCH 真的发出去、服务端 meta_json 与题面 grade 真的落库。
1. 打开 A（哈尔滨 66）→ 把面板帧的 panel.batchId 强行切到 B 后立即 applyMetaSync
   （等价于「用户已切批、面板值还是上一批」那一拍）→ B 的 region_id 必须还是 71 / source=school，
   且不许有任何一条 PATCH 写到 B；
2. 打开 A → queueMetaSync() 后立刻切到 B（400ms 定时器还挂着）→ 同样不许串批；
3. 对照组：从列表正常打开 B 后改年份 → 这一次同步必须真的落库（守卫不许把正常保存也拦掉）。

**判别力说明（本轮修正）**：路径 1 与 2 的 applyMetaSync / queueMetaSync 必须打在**辅助栏帧**
（slot=sidebar.right）上——从前用「第一个挂 __jzoEditorV2 的帧」定位，可能打到画布帧，那两拍
在空 panel 上自然什么都不发，摘掉守卫也全绿（上一版 docstring 已如实记录）。现在按 state.slot
精确定位两个帧；路径 1 还会先把层级输入框填成合法档位（只改 DOM 值、不触发事件），
保证「考试层级必填」闸门先放行，跨批守卫是唯一还能拦下那一拍的东西。

产物：.system_generated/meta_batch_switch/<tag>/probe.toml + 截图。
用法：.venv\\Scripts\\python.exe tests\\meta_batch_switch_probe.py [tag]
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import sqlite3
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
TOKEN = "meta-batch-switch-probe-token"
CANVAS = "#wsPanel_plugin_org_jiuzhang_editor .ws-plugin-frame"
PANEL = "#wsContextSlot .ws-context-frame"
CITY = "#epMetaRegionCity"
PROVINCE = "#epMetaRegion"
YEAR = "#epMetaYear"
GRADE = "#epMetaGrade"
LEVEL = "#epMetaExamLevel"
SCHOOL = "#epMetaBody"
SCHOOL_FULL = "#epMetaBodyFull"
MENU = "ul.ep-pick-menu:visible"

NAME_A = "哈尔滨市2024届高三第一次模拟考试.pdf"          # 66 哈尔滨，无学校
NAME_B = "大庆铁人2022-2023学年度高一上学期第一次月考试题+答案.pdf"  # 71 大庆 + 学校
# 回归路径：面板首帧接管的是 batch_list 的第一张卡（A，升序最旧）。学校换成同城的哈三中，
# 地区跟着学校落到「黑龙江 / 哈尔滨」——地区值不变，正好把后面的 A=66 隔离判据留住。
SCHOOL_PICK = "哈三中"
SCHOOL_PICK_FULL = "哈尔滨市第三中学校"
SCHOOL_PICK_ID = "sch_b84fa1fe44d"                    # dim_schools 258（黑龙江哈尔滨）
CITY_PICK = "哈尔滨"
CITY_PICK_ID = 66
DOC = {
    "schema_version": "2.0",
    "type": "single_choice",
    "stem": "探针用题：已知函数 $f(x)=x^2+1$，求其最小值（  ）",
    "options": [{"key": "A", "content": "$0$"}, {"key": "B", "content": "$1$"}],
    "answer": {"kind": "choice", "choice_keys": ["B"], "final": "B"},
    "solution": "解析：配方得 $f(x)=(x-1)^2+1$，最小值为 $1$。",
    "difficulty": "L1",
    "grade": "高一",
    "tags": ["二次函数"],
    "source": {"paper_title": "切批探针卷", "question_no": "1", "year": 2024, "exam_type": "一模"},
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


def meta_of(data_dir: Path, batch_id: str) -> dict:
    con = sqlite3.connect(str(data_dir / "pending.db"), timeout=10.0)
    try:
        row = con.execute("SELECT meta_json FROM batches WHERE batch_id = ?", (batch_id,)).fetchone()
    finally:
        con.close()
    return json.loads(row[0] or "{}") if row else {}


def doc_grades(data_dir: Path, batch_id: str) -> list[str]:
    """这一批池子里每道题的根字段 grade：公共元数据同步是否真写进了题面。"""
    con = sqlite3.connect(str(data_dir / "pending.db"), timeout=10.0)
    try:
        rows = con.execute(
            "SELECT doc_json FROM pending_questions WHERE batch_id = ? ORDER BY seq ASC",
            (batch_id,)).fetchall()
    finally:
        con.close()
    grades = []
    for (raw,) in rows:
        try:
            document = json.loads(raw or "{}")
        except ValueError:
            document = {}
        grades.append(str((document or {}).get("grade") or ""))
    return grades


def region_state(meta: dict) -> dict:
    fields = (meta.get("autofill") or {}).get("fields") or {}
    trace = fields.get("region") if isinstance(fields.get("region"), dict) else {}
    return {"region_id": meta.get("region_id"), "source": trace.get("source")}


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    tag = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
    work = ROOT / ".system_generated" / "meta_batch_switch" / tag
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
        batch_a = str(http_post(base + "/api/pending/batches",
                                {"questions": [{"question": DOC}], "source_name": NAME_A})[1]
                      .get("batch_id") or "")
        batch_b = str(http_post(base + "/api/pending/batches",
                                {"questions": [{"question": DOC}], "source_name": NAME_B})[1]
                      .get("batch_id") or "")
        before_a = region_state(meta_of(data_dir, batch_a))
        before_b = region_state(meta_of(data_dir, batch_b))
        result["metrics"]["batches"] = {"a": batch_a, "b": batch_b}
        check("种好两批：A=哈尔滨 66（最旧，面板首帧接管它）、B=大庆 71",
              batch_a and batch_b and before_a["region_id"] == 66
              and before_b["region_id"] == 71,
              {"a": batch_a, "b": batch_b, "before_a": before_a, "before_b": before_b})

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("console", lambda message: result["console_errors"].append(message.text)
                    if message.type in {"error", "warning"} else None)
            page.on("pageerror", lambda error: result["page_errors"].append(str(error)))
            # 服务端真收到的写请求：PATCH /api/pending/batches/<id>/meta（宿主代发）。
            patch_calls: list[dict] = []

            def note_patch(request) -> None:
                if request.method == "PATCH" and "/api/pending/batches/" in request.url:
                    patch_calls.append({"url": request.url,
                                        "body": request.post_data or ""})

            page.on("request", note_patch)
            page.goto(base + "/workspace", wait_until="networkidle")
            item = page.locator(".ws-plugin-item", has_text="录题工作台").first
            expect(item).to_be_visible(timeout=15000)
            item.click()
            canvas = page.frame_locator(CANVAS)
            expect(canvas.locator("#edRoot")).to_be_visible(timeout=20000)
            panel = page.frame_locator(PANEL)
            expect(panel.locator("#epRoot")).to_be_visible(timeout=20000)
            city = panel.locator(CITY)
            # 首帧要把批次列表画完再点：列表行先渲染、后进 list 模式（2026-12-06 实测）。
            page.wait_for_timeout(1200)

            # 两帧都挂了同一个调试面：画布与辅助栏各一份内存状态，必须按 slot 精确定位，
            # 否则 applyMetaSync 会打在空 panel 的画布帧上，「守卫在不在」都测不出来。
            def find_frame(slot: str):
                for candidate in page.frames:
                    try:
                        if candidate.evaluate(
                                "(want) => Boolean(window.__jzoEditorV2)"
                                " && window.__jzoEditorV2.state.slot === want", slot):
                            return candidate
                    except Exception:  # noqa: BLE001 - 跨域 / 已卸载的 frame 跳过
                        continue
                raise RuntimeError("找不到 slot=%s 的插件帧" % slot)

            frame = find_frame("stage.center")
            panel_frame = find_frame("sidebar.right")
            result["metrics"]["slots"] = {
                "canvas": frame.evaluate("() => window.__jzoEditorV2.state.slot"),
                "panel": panel_frame.evaluate("() => window.__jzoEditorV2.state.slot"),
            }
            check("画布帧与辅助栏帧都按 slot 精确拿到（不再打到空 panel 上）",
                  result["metrics"]["slots"]["canvas"] == "stage.center"
                  and result["metrics"]["slots"]["panel"] == "sidebar.right",
                  result["metrics"]["slots"])

            def open_batch(batch_id: str, city_name: str) -> None:
                # 启动时可能已经自动开了一批（mode=review），先退回批次列表再点。
                frame.evaluate("() => { if (window.__jzoEditorV2.state.mode !== 'list')"
                               " { window.__jzoEditorV2.backToList(); } }")
                row = canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id)
                expect(row).to_be_visible(timeout=20000)
                row.click()
                expect(city).to_have_value(city_name, timeout=20000)
                # 值到了还要等面板落定：紧跟着仍可能有静默补写把字段清一帧重画。
                page.wait_for_timeout(900)

            # ---------- 路径 0（方案 B）：批次列表态公共元数据全空、不认领任何批次 ----------
            # 2026-12-29 用户拍板方案 B：没进审核台时，辅助栏「批次公共元数据」所有字段
            # 显示为空、批次号不显示；列表里改字段不许认领或回写任何一批。
            list_state = {}
            for _ in range(80):
                try:
                    list_state = panel_frame.evaluate(
                        """() => {
                            var idEl = document.getElementById('epBatchId');
                            return {
                                view: window.__jzoEditorV2.panel.view,
                                batchId: window.__jzoEditorV2.panel.batchId,
                                batchCard: window.__jzoEditorV2.panel.batchCard,
                                metaKeys: Object.keys(window.__jzoEditorV2.panel.batchMeta || {}).length,
                                schools: (window.__jzoEditorV2.panel.schools || []).length,
                                batchIdText: idEl ? String(idEl.textContent || '') : '',
                                batchIdHidden: idEl ? Boolean(idEl.hidden) : false
                            };
                        }""")
                except Exception:  # noqa: BLE001 - 帧还没装载完
                    list_state = {}
                if list_state.get("view") == "list":
                    break
                page.wait_for_timeout(100)
            check("列表态不认领任何批次：batchId 为空、无卡片 / meta / 学校",
                  list_state.get("view") == "list" and list_state.get("batchId") == ""
                  and list_state.get("batchCard") is None and list_state.get("metaKeys") == 0
                  and list_state.get("schools") == 0,
                  list_state)
            check("列表态批次号不显示",
                  list_state.get("batchIdText") == "" and list_state.get("batchIdHidden") is True,
                  {"text": list_state.get("batchIdText"), "hidden": list_state.get("batchIdHidden")})
            level = panel.locator(LEVEL)
            grade = panel.locator(GRADE)
            empty_fields = {
                "name": panel.locator("#epSrcName").input_value(),
                "grade": grade.input_value(),
                "level": level.input_value(),
                "province": panel.locator(PROVINCE).input_value(),
                "city": city.input_value(),
                "school": panel.locator(SCHOOL).input_value(),
                "year": panel.locator(YEAR).input_value(),
            }
            check("列表态批次公共元数据所有字段显示为空",
                  all(value == "" for value in empty_fields.values()), empty_fields)

            # 0a. 列表态尝试改字段：不许触发任何一批的 PATCH，也不许认领批次。
            patch_calls.clear()
            before_a_meta = meta_of(data_dir, batch_a)
            before_a_grades = doc_grades(data_dir, batch_a)
            level.click()
            level.fill("省内统考")
            level.press("Enter")
            grade.click()
            grade.fill("高二")
            grade.press("Enter")
            page.wait_for_timeout(1500)
            list_patches = [call for call in patch_calls if call["url"].endswith("/meta")]
            after_a_meta = meta_of(data_dir, batch_a)
            result["metrics"]["path0a"] = {
                "patches": len(list_patches),
                "before_level": before_a_meta.get("exam_level"),
                "after_level": after_a_meta.get("exam_level"),
                "after_grades": doc_grades(data_dir, batch_a),
            }
            check("列表态改字段不发任何 PATCH、旧批 meta 与题面一个字节都不动",
                  not list_patches
                  and after_a_meta.get("exam_level") == before_a_meta.get("exam_level")
                  and doc_grades(data_dir, batch_a) == before_a_grades,
                  result["metrics"]["path0a"])
            check("列表态改完仍不认领批次（未把值写回任何一批）",
                  panel_frame.evaluate("() => window.__jzoEditorV2.panel.batchId") == "",
                  {"panel_batch": panel_frame.evaluate("() => window.__jzoEditorV2.panel.batchId")})

            # 0b. 点开 A 那一行进入审核台：从这一刻起才显示并同步 A 的 meta。
            row_a = canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_a)
            expect(row_a).to_be_visible(timeout=20000)
            row_a.click()
            expect(canvas.locator("#edCols")).to_be_visible(timeout=20000)
            expect(city).to_have_value("哈尔滨", timeout=20000)
            page.wait_for_timeout(900)
            now_batch = panel_frame.evaluate("() => window.__jzoEditorV2.panel.batchId")
            batch_id_text = panel_frame.evaluate(
                "() => { var node = document.getElementById('epBatchId');"
                " return node ? String(node.textContent || '') : ''; }")
            check("进入审核台后正常显示这一批（panel.batchId=A、批次号显示）",
                  now_batch == batch_a and batch_id_text == batch_a,
                  {"panel_batch": now_batch, "batch_id_text": batch_id_text, "a": batch_a})

            # 换学校：同城的哈三中。学校一落，地区跟着学校落到「黑龙江 / 哈尔滨」。
            change = panel.locator("#epBodySchoolChange")
            if change.is_visible():
                change.click()
            school = panel.locator(SCHOOL)
            school.click()
            school.fill(SCHOOL_PICK)
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            panel.locator(MENU + " .ep-pick-item", has_text=SCHOOL_PICK_FULL).first.click()
            expect(panel.locator(SCHOOL_FULL)).to_have_value(SCHOOL_PICK_FULL, timeout=10000)
            page.wait_for_timeout(500)
            # 地区：显式重选 黑龙江 / 哈尔滨（级联走字典，PATCH 里落 region_id=66）。
            province = panel.locator(PROVINCE)
            province.click()
            province.fill("黑龙江")
            province.press("Enter")
            page.wait_for_timeout(400)
            city.click()
            city.fill(CITY_PICK)
            city.press("Enter")
            page.wait_for_timeout(500)
            # 年级：高二 → 高三。
            grade.click()
            grade.fill("高三")
            grade.press("Enter")
            page.wait_for_timeout(300)
            # 层级最后填：换学校可能把层级带回「学校统考」，这里明确改回「省内统考」。
            level.click()
            level.fill("省内统考")
            level.press("Enter")
            page.wait_for_timeout(2500)

            target_calls = [call for call in patch_calls
                            if ("/api/pending/batches/%s/meta" % batch_a) in call["url"]]
            bodies = []
            for call in target_calls:
                try:
                    bodies.append(wire.loads(call["body"]))
                except (ValueError, wire.JSONDecodeError):
                    bodies.append({"raw": call["body"]})
            last = bodies[-1] if bodies else {}
            result["metrics"]["path0_patches"] = target_calls[-3:]
            result["metrics"]["path0_last_patch"] = last
            after_a = meta_of(data_dir, batch_a)
            after_a_grades = doc_grades(data_dir, batch_a)
            result["metrics"]["path0_after"] = {
                "region": after_a.get("region"),
                "region_id": after_a.get("region_id"),
                "exam_level": after_a.get("exam_level"),
                "exam_level_id": after_a.get("exam_level_id"),
                "school_ids": after_a.get("school_ids"),
                "school_id": after_a.get("school_id"),
                "doc_grades": after_a_grades,
            }
            check("服务端真收到这一批的 PATCH（年级/地区/学校/层级四格齐全）",
                  bool(target_calls) and last.get("grade") == "高三"
                  and last.get("exam_level") == "省内统考"
                  and int(last.get("region_id") or 0) == CITY_PICK_ID
                  and (last.get("school_id") == SCHOOL_PICK_ID
                       or SCHOOL_PICK_ID in (last.get("school_ids") or [])),
                  {"patches": len(target_calls), "last": last})
            check("DB 真落库：年级进题面，地区/学校/层级进 meta_json",
                  after_a_grades == ["高三"]
                  and int(after_a.get("region_id") or 0) == CITY_PICK_ID
                  and after_a.get("exam_level") == "省内统考"
                  and (after_a.get("school_id") == SCHOOL_PICK_ID
                       or SCHOOL_PICK_ID in (after_a.get("school_ids") or [])),
                  result["metrics"]["path0_after"])
            shot = shots / "00-regression-same-batch.png"
            page.screenshot(path=str(shot))
            result["shots"].append(str(shot))

            open_batch(batch_a, "哈尔滨")

            # 路径 1：白盒复刻现场那一刻——**面板帧**的 panel.batchId 已经切到 B，面板上的
            # 值还是 A 的（metaBatchId 仍是 A）。没有守卫时这一拍就会把 A 的地区写进 B。
            # 先把层级填成合法档位（只改 DOM 值、不触发事件、不发 PATCH）：否则「考试层级
            # 必填」闸门会先一步把同步拦下，这一拍就测不出跨批守卫还在不在。
            panel_frame.evaluate(
                "() => { document.getElementById('epMetaExamLevel').value = '省内统考'; }")
            patch_calls.clear()
            panel_frame.evaluate(
                "(bid) => { window.__jzoEditorV2.panel.batchId = bid;"
                " return window.__jzoEditorV2.applyMetaSync({silent: false}); }", batch_b)
            page.wait_for_timeout(1500)
            after = region_state(meta_of(data_dir, batch_b))
            cross = [call for call in patch_calls
                     if ("/api/pending/batches/%s/meta" % batch_b) in call["url"]]
            result["metrics"]["path1"] = {"meta": after, "cross_writes": len(cross)}
            check("切批途中 applyMetaSync 不发：B 的地区仍是 71/school，且没有一条 PATCH 写到 B",
                  after["region_id"] == 71 and not cross,
                  result["metrics"]["path1"])
            shot = shots / "01-guard-meta-loading.png"
            page.screenshot(path=str(shot))
            result["shots"].append(str(shot))

            # 路径 2：上一批排队的定时同步（clearTimeout 守卫）
            open_batch(batch_a, "哈尔滨")
            panel_frame.evaluate(
                "(bid) => { window.__jzoEditorV2.queueMetaSync();"
                " window.__jzoEditorV2.loadBatchMeta(bid); }", batch_b)
            page.wait_for_timeout(1800)
            after = region_state(meta_of(data_dir, batch_b))
            result["metrics"]["path2"] = after
            check("切批清掉上一批的队列：B 的地区仍是 71/school",
                  after["region_id"] == 71, {"after": after})
            shot = shots / "02-guard-timer.png"
            page.screenshot(path=str(shot))
            result["shots"].append(str(shot))

            # 路径 3（对照）：从列表正常打开 B 后改年份，这一次同步必须真的落库
            open_batch(batch_b, "大庆")
            page.wait_for_timeout(400)
            year = panel.locator(YEAR)
            year.fill("2023")
            year.press("Tab")
            page.wait_for_timeout(1500)
            after_meta = meta_of(data_dir, batch_b)
            result["metrics"]["path3"] = {"year": after_meta.get("year"),
                                          **region_state(after_meta)}
            check("对照组：正常保存照旧落库（year=2023，地区不动）",
                  after_meta.get("year") == 2023
                  and after_meta.get("region_id") == 71,
                  {"year": after_meta.get("year"),
                   "region": region_state(after_meta)})

            # 路径 1/2 那一拍要是漏进 A（或把 A 的字段串出去），地区会最先变；
            # 路径 0 改的是 A 自己的学校 / 年级 / 层级，地区一直留在哈尔滨 66。
            final_a = region_state(meta_of(data_dir, batch_a))
            check("A 批地区自始至终是哈尔滨 66（跨批拍一次都没写进来）",
                  final_a["region_id"] == 66, {"a": final_a})
            shot = shots / "03-final.png"
            page.screenshot(path=str(shot))
            result["shots"].append(str(shot))
            browser.close()

        passed = sum(1 for entry in checks if entry["ok"])
        result["verdict"] = {"passed": passed, "total": len(checks)}
        result["metrics"]["console_errors"] = len(result["console_errors"])
        result["metrics"]["page_errors"] = len(result["page_errors"])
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
    print("verdict: %d/%d" % (result["verdict"]["passed"], result["verdict"]["total"]))
    print("probe:", work / "probe.toml")
    return 0 if result["verdict"]["passed"] == result["verdict"]["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
