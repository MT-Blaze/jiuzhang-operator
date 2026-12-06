# -*- coding: utf-8 -*-
"""参考地区三级级联的真机探针：键盘 / 点击全列表 / 三格占位文案（2026-12-06）。

用法：.venv/Scripts/python.exe tests/region_cascade_probe.py [tag]

隔离：临时数据目录 + 独立端口 + 插件源码副本，不碰本机 data/。真浏览器路径：

1. 三格占位文案必须是短句（选择省份 / 选择市/州 / 选择区县），不许再出现
   「这个省下面…」「这一级没…」这类半截话；
2. 点省份框 → 立刻摊开全部省级候选（level0 两条 + level1 34 条）；
3. 打「hlj」按空格 → 直接选中黑龙江；打「dq」按空格 → 选中大庆；
4. 选黑龙江后点市框 → 只列黑龙江的 13 个地市；选大庆后点区县框 → 只列大庆的 9 个县区；
5. 失焦自动选第一条（与输入法同一条路）；
6. 候选为空时按空格 / 失焦不选空值；
7. 选北京 → 第二格直接是 16 个区，第三格锁住；
8. 县级全列表只渲染前 200 条并提示「继续输入缩小范围」；
9. Esc 收列表、↓ 移动、回车选中；
10. 2026-12-06 第二轮：空格选中**当前高亮项**（↓ 两次 → 第 3 项，省 / 市 / 区县三格一致）；
11. 排序与学校同一套两档：无输入按频次降序再按拼音升序；输入 da / dq 的实际顺序；
12. 选中大庆 5 次后大庆排第一；哈尔滨 10 次后输入大庆，大庆仍第一（精确优先）。

产物：.system_generated/region_cascade_ux/<tag>/probe.toml + 截图。
"""

from __future__ import annotations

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
TOKEN = "region-cascade-probe-token"
CANVAS = "#wsPanel_plugin_org_jiuzhang_editor .ws-plugin-frame"
PANEL = "#wsContextSlot .ws-context-frame"
PROVINCE = "#epMetaRegion"
CITY = "#epMetaRegionCity"
COUNTY = "#epMetaRegionCounty"
MENU = "ul.ep-pick-menu:visible"
ITEM = ".ep-pick-item"
NAME = ".ep-pick-name"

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
    "source": {"paper_title": "地区级联探针卷", "question_no": "1",
               "year": 2024, "exam_type": "一模"},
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


def find_engine_db(data_dir: Path) -> Path | None:
    banks = data_dir / "banks"
    candidates = sorted(banks.glob("*.db")) if banks.is_dir() else []
    v2 = [path for path in candidates if path.name.endswith(".v2.db")]
    return (v2 or candidates or [None])[0]


def region_id(data_dir: Path, name: str, level: int) -> int | None:
    db = find_engine_db(data_dir)
    if db is None:
        return None
    con = sqlite3.connect(str(db), timeout=10.0)
    try:
        row = con.execute(
            "SELECT id FROM dim_regions WHERE name = ? AND level = ?", (name, level)
        ).fetchone()
        return int(row[0]) if row else None
    finally:
        con.close()


def region_names(data_dir: Path, sql: str, params: tuple = ()) -> list[str]:
    db = find_engine_db(data_dir)
    if db is None:
        return []
    con = sqlite3.connect(str(db), timeout=10.0)
    try:
        return [str(row[0]) for row in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    tag = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y%m%d-%H%M%S")
    work = ROOT / ".system_generated" / "region_cascade_ux" / tag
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
        status, seeded = http_post(base + "/api/pending/batches",
                                   {"questions": [{"question": DOC}], "origin": "probe.region"})
        batch_id = str(seeded.get("batch_id") or "")
        check("待审批次已种好", status == 201 and bool(batch_id),
              {"status": status, "batch": batch_id})

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("console", lambda message: result["console_errors"].append(message.text)
                    if message.type in {"error", "warning"} else None)
            page.on("pageerror", lambda error: result["page_errors"].append(str(error)))
            page.goto(base + "/workspace", wait_until="networkidle")
            item = page.locator(".ws-plugin-item", has_text="录题工作台").first
            expect(item).to_be_visible(timeout=15000)
            item.click()
            canvas = page.frame_locator(CANVAS)
            expect(canvas.locator("#edRoot")).to_be_visible(timeout=20000)
            panel = page.frame_locator(PANEL)
            expect(panel.locator("#epRoot")).to_be_visible(timeout=20000)
            row = canvas.locator('.ed-batch-row[data-batch="%s"]' % batch_id)
            expect(row).to_be_visible(timeout=20000)
            row.click()
            expect(canvas.locator("#edCols")).to_be_visible(timeout=20000)

            province = panel.locator(PROVINCE)
            city = panel.locator(CITY)
            county = panel.locator(COUNTY)
            expect(province).to_be_visible(timeout=20000)
            expect(county).to_be_visible(timeout=20000)

            def menu_item_names() -> list[str]:
                return panel.locator(MENU + " " + ITEM + " " + NAME).all_inner_texts()

            def menu_count() -> int:
                return panel.locator(MENU + " " + ITEM).count()

            def open_and_names(target) -> list[str]:
                target.click()
                expect(panel.locator(MENU)).to_be_visible(timeout=10000)
                page.wait_for_timeout(150)
                names = menu_item_names()
                return names if names else ["<rendered %d>" % menu_count()]

            def close_menu() -> None:
                if panel.locator(MENU).count():
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(100)

            expected_provinces = region_names(
                data_dir,
                "SELECT name FROM dim_regions WHERE level <= 1 ORDER BY level, sort_order, name")
            expected_cities = region_names(
                data_dir,
                "SELECT c.name FROM dim_regions c JOIN dim_regions p ON p.id = c.parent_id"
                " WHERE c.level = 2 AND p.name = ? ORDER BY c.sort_order, c.name", ("黑龙江",))
            expected_counties = region_names(
                data_dir,
                "SELECT c.name FROM dim_regions c JOIN dim_regions p ON p.id = c.parent_id"
                " WHERE c.level = 3 AND p.name = ? ORDER BY c.sort_order, c.name", ("大庆",))
            expected_city_pinyin = region_names(
                data_dir,
                "SELECT c.name FROM dim_regions c JOIN dim_regions p ON p.id = c.parent_id"
                " WHERE c.level = 2 AND p.name = ? ORDER BY c.pinyin ASC, c.name ASC",
                ("黑龙江",))
            expected_beijing = region_names(
                data_dir,
                "SELECT c.name FROM dim_regions c JOIN dim_regions p ON p.id = c.parent_id"
                " WHERE p.name = ? ORDER BY c.sort_order, c.name", ("北京",))
            result["metrics"].update({
                "expected_provinces": len(expected_provinces),
                "expected_hlj_cities": len(expected_cities),
                "expected_daqing_counties": len(expected_counties),
                "expected_beijing_children": len(expected_beijing),
            })

            # ---------- 1. 三格占位文案 ----------
            placeholders = {
                "province": province.get_attribute("placeholder") or "",
                "city": city.get_attribute("placeholder") or "",
                "county": county.get_attribute("placeholder") or "",
            }
            check("三格占位是短句：选择省份 / 选择市/州 / 选择区县",
                  placeholders["province"] == "选择省份"
                  and placeholders["city"] == "选择市/州"
                  and placeholders["county"] == "选择区县",
                  placeholders)
            check("占位文案里不再有半截话（这个省下面… / 这一级没…）",
                  all("这个省" not in value and "这一级" not in value
                      for value in placeholders.values()),
                  placeholders)
            fits = panel.locator("#epRoot").evaluate("""() => {
              var nodes = [document.getElementById('epMetaRegion'),
                           document.getElementById('epMetaRegionCity'),
                           document.getElementById('epMetaRegionCounty')];
              return nodes.map(function (node) {
                var cs = getComputedStyle(node);
                var ps = getComputedStyle(node, '::placeholder');
                var context = document.createElement('canvas').getContext('2d');
                var size = ps.fontSize && ps.fontSize !== 'normal' ? ps.fontSize : cs.fontSize;
                context.font = size + ' ' + (ps.fontFamily || cs.fontFamily);
                var copy = node.getAttribute('placeholder') || '';
                return {
                  text: copy,
                  need: Math.ceil(context.measureText(copy).width),
                  client: node.clientWidth,
                  pad: [cs.paddingLeft, cs.paddingRight].join('/'),
                  box: [Math.round(node.getBoundingClientRect().width),
                        Math.round(node.getBoundingClientRect().height)].join('x'),
                  room: Math.floor(node.clientWidth - parseFloat(cs.paddingLeft)
                                   - parseFloat(cs.paddingRight) - 2)
                };
              });
            }""")
            check("三格占位在格子里放得下（不被省略号截成半句）",
                  all(row["need"] <= row["room"] for row in fits), {"fits": fits})

            # ---------- 2. 县级全列表：上限 200 + 提示 ----------
            county.click()
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            page.wait_for_timeout(250)
            county_rendered = menu_count()
            more = panel.locator(MENU + " .ep-pick-more")
            more_text = more.inner_text() if more.count() else ""
            cap_box = panel.locator(MENU).bounding_box() or {}
            inside = (cap_box.get("x", 0) >= 0
                      and cap_box.get("x", 0) + cap_box.get("width", 0) <= 1440)
            check("县级全列表只渲染前 200 条并提示继续输入缩小范围",
                  county_rendered == 200 and "继续输入缩小范围" in more_text and inside,
                  {"rendered": county_rendered, "more": more_text,
                   "menu": [cap_box.get("x"), cap_box.get("width")], "inside": inside})
            page.screenshot(path=str(shots / "00-county-cap.png"))
            result["shots"].append(str(shots / "00-county-cap.png"))
            if more.count():
                more.scroll_into_view_if_needed()
                page.wait_for_timeout(150)
                page.screenshot(path=str(shots / "00b-county-more.png"))
                result["shots"].append(str(shots / "00b-county-more.png"))
            close_menu()

            # ---------- 3. 点省份框 → 全列表 ----------
            province_names = open_and_names(province)
            check("点省份框立刻摊开全部省级候选（含 level0 两条）",
                  len(province_names) == len(expected_provinces)
                  and "黑龙江" in province_names and "北京" in province_names,
                  {"rendered": len(province_names), "expected": len(expected_provinces),
                   "head": province_names[:5]})
            page.screenshot(path=str(shots / "01-province-all.png"))
            result["shots"].append(str(shots / "01-province-all.png"))
            close_menu()

            # ---------- 4. 打 hlj 按空格 → 黑龙江 ----------
            province.fill("hlj")
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            province.press("Space")
            page.wait_for_timeout(250)
            check("打 hlj 按空格直接选中第一个候选（黑龙江）",
                  province.input_value() == "黑龙江",
                  {"value": province.input_value()})

            # ---------- 5. 选黑龙江后点市框 → 13 条 ----------
            city.click()
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            page.wait_for_timeout(200)
            city_names = menu_item_names()
            check("选黑龙江后点开市框只列黑龙江的 13 个地市",
                  len(city_names) == len(expected_cities)
                  and sorted(city_names) == sorted(expected_cities),
                  {"rendered": len(city_names), "expected": len(expected_cities),
                   "head": city_names[:5]})
            page.screenshot(path=str(shots / "02-hlj-cities.png"))
            result["shots"].append(str(shots / "02-hlj-cities.png"))

            # ---------- 5b. 排序：无输入 / da / dq（2026-12-06） ----------
            no_input_order = menu_item_names()
            result["metrics"]["city_order_no_input"] = no_input_order
            check("无输入时按频次降序、其次按拼音升序（全 0 次 → 拼音升序）",
                  no_input_order == expected_city_pinyin,
                  {"actual": no_input_order, "expected": expected_city_pinyin})

            city.fill("da")
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            page.wait_for_timeout(200)
            da_order = menu_item_names()
            city.press("Escape")
            page.wait_for_timeout(120)
            result["metrics"]["city_order_da"] = da_order
            check("输入 da：0 档（拼音前缀）大庆、大兴安岭在前，1 档牡丹江（全拼含 da 子串）殿后",
                  da_order == ["大庆", "大兴安岭", "牡丹江"], {"order": da_order})

            city.fill("dq")
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            page.wait_for_timeout(200)
            dq_order = menu_item_names()
            city.press("Escape")
            page.wait_for_timeout(120)
            result["metrics"]["city_order_dq"] = dq_order
            check("输入 dq：只剩大庆（首字母完全相等）",
                  dq_order == ["大庆"], {"order": dq_order})
            city.fill("")
            close_menu()

            # ---------- 5c. 频次：大庆 5 次 → 排第一 ----------
            for _ in range(5):
                city.fill("dq")
                expect(panel.locator(MENU)).to_be_visible(timeout=10000)
                city.press("Space")
                page.wait_for_timeout(180)
            check("连选 5 次大庆：输入框稳定落在「大庆」",
                  city.input_value() == "大庆", {"value": city.input_value()})
            city.fill("")
            page.wait_for_timeout(120)
            city.click()
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            page.wait_for_timeout(250)
            after_five = menu_item_names()
            result["metrics"]["city_order_after_daqing_5"] = after_five
            check("选大庆 5 次后重新打开列表：大庆排第一",
                  bool(after_five) and after_five[0] == "大庆"
                  and len(after_five) == len(expected_cities),
                  {"order": after_five})
            page.screenshot(path=str(shots / "05-city-rank-daqing5.png"))
            result["shots"].append(str(shots / "05-city-rank-daqing5.png"))
            city.press("Escape")
            page.wait_for_timeout(120)

            # ---------- 5d. 精确优先：哈尔滨 10 次后输入「大庆」 ----------
            for _ in range(10):
                city.fill("haerbin")
                expect(panel.locator(MENU)).to_be_visible(timeout=10000)
                city.press("Space")
                page.wait_for_timeout(180)
            check("连选 10 次哈尔滨：输入框稳定落在「哈尔滨」",
                  city.input_value() == "哈尔滨", {"value": city.input_value()})
            city.fill("")
            page.wait_for_timeout(120)
            city.click()
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            page.wait_for_timeout(250)
            freq_order = menu_item_names()
            result["metrics"]["city_order_after_haerbin_10"] = freq_order
            check("哈尔滨 10 次后无输入列表：哈尔滨第一、大庆第二（频次降序）",
                  len(freq_order) >= 2 and freq_order[0] == "哈尔滨"
                  and freq_order[1] == "大庆", {"order": freq_order})
            city.press("Escape")
            page.wait_for_timeout(120)
            city.fill("大庆")
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            page.wait_for_timeout(250)
            exact_order = menu_item_names()
            result["metrics"]["city_order_exact_daqing"] = exact_order
            check("输入「大庆」时大庆第一（哈尔滨 10 次频次更高也压不过精确命中）",
                  bool(exact_order) and exact_order[0] == "大庆",
                  {"order": exact_order})
            page.screenshot(path=str(shots / "05b-city-exact-daqing.png"))
            result["shots"].append(str(shots / "05b-city-exact-daqing.png"))
            city.press("Escape")
            page.wait_for_timeout(120)
            city.fill("")
            close_menu()

            # ---------- 6. 打 dq 按空格 → 大庆 ----------
            city.fill("dq")
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            city.press("Space")
            page.wait_for_timeout(250)
            check("打 dq 按空格直接选中第一个候选（大庆）",
                  city.input_value() == "大庆",
                  {"value": city.input_value()})

            # ---------- 7. 选大庆后点区县框 → 9 条 ----------
            county_names = open_and_names(county)
            check("选大庆后点开区县框只列大庆的 9 个县区",
                  len(county_names) == len(expected_counties)
                  and sorted(county_names) == sorted(expected_counties),
                  {"rendered": len(county_names), "expected": len(expected_counties),
                   "head": county_names[:5]})
            page.screenshot(path=str(shots / "03-daqing-counties.png"))
            result["shots"].append(str(shots / "03-daqing-counties.png"))
            close_menu()

            # ---------- 8. 失焦自动选第一条 ----------
            city.fill("")
            province.fill("")
            province.fill("hlj")
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            panel.locator("#epMetaGrade").click()
            page.wait_for_timeout(400)
            check("输入 hlj 后直接点走（失焦）也自动选中黑龙江",
                  province.input_value() == "黑龙江",
                  {"value": province.input_value()})

            # ---------- 9. 空候选：空格 / 失焦都不选空值 ----------
            city.fill("")
            province.fill("")
            province.fill("qqqq")
            expect(panel.locator(MENU + " .ep-pick-empty")).to_be_visible(timeout=10000)
            province.press("Space")
            page.wait_for_timeout(200)
            blank_after_space = {"province": province.input_value(), "city": city.input_value()}
            panel.locator("#epMetaGrade").click()
            page.wait_for_timeout(300)
            blank_after_blur = {"province": province.input_value(), "city": city.input_value()}
            check("候选为空时按空格 / 失焦都不选空值（市格仍为空）",
                  blank_after_space["city"] == "" and blank_after_blur["city"] == "",
                  {"space": blank_after_space, "blur": blank_after_blur})

            # ---------- 10. 选北京：第二格直接是区，第三格锁住 ----------
            city.fill("")
            province.fill("")
            province.fill("北京")
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            province.press("Space")
            page.wait_for_timeout(300)
            city.click()
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            page.wait_for_timeout(200)
            beijing_names = menu_item_names()
            third_locked = county.is_disabled()
            third_placeholder = county.get_attribute("placeholder") or ""
            check("选北京后第二格直接是 16 个区，第三格锁住且文案是短句",
                  province.input_value() == "北京"
                  and len(beijing_names) == len(expected_beijing)
                  and third_locked
                  and third_placeholder == "该省下无区县",
                  {"province": province.input_value(), "districts": len(beijing_names),
                   "locked": third_locked, "county_placeholder": third_placeholder})
            page.screenshot(path=str(shots / "04-beijing-districts.png"))
            result["shots"].append(str(shots / "04-beijing-districts.png"))

            # ---------- 11. 没选上级直接点下级：按父链回填 ----------
            close_menu()
            province.fill("")
            city.fill("")
            page.wait_for_timeout(150)
            # 省被清空时市候选还留着上一次的（北京 16 区）：点中「东城区」应把省补回北京。
            city.click()
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            page.wait_for_timeout(150)
            district = panel.locator(MENU + " " + ITEM, has_text="东城区").first
            if district.count():
                district.click()
            page.wait_for_timeout(300)
            adopt = {"province": province.input_value(), "city": city.input_value(),
                     "county_locked": county.is_disabled()}
            check("没选省直接点直辖市的区：省补回北京、区落在第二格、第三格锁住",
                  adopt["province"] == "北京" and adopt["city"] == "东城区"
                  and adopt["county_locked"], adopt)

            # 省 / 市都空着时点县区：父链把黑龙江 → 大庆 → 肇州县 一次补齐。
            city.fill("")
            province.fill("黑龙江")
            province.press("Space")
            page.wait_for_timeout(300)
            county.fill("肇州")
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            county.press("Space")
            page.wait_for_timeout(300)
            backfill = {"province": province.input_value(), "city": city.input_value(),
                        "county": county.input_value()}
            check("没选市直接点县区：父链补齐黑龙江 / 大庆 / 肇州县",
                  backfill["province"] == "黑龙江" and backfill["city"] == "大庆"
                  and backfill["county"] == "肇州县", backfill)

            # ---------- 12. 键盘：↓ 移动、回车选中、Esc 关闭 ----------
            close_menu()
            county.fill("")
            city.fill("")
            province.fill("")
            province.click()
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            first_active = province.get_attribute("aria-activedescendant") or ""
            province.press("ArrowDown")
            page.wait_for_timeout(120)
            moved_active = province.get_attribute("aria-activedescendant") or ""
            province.press("Escape")
            page.wait_for_timeout(150)
            closed = not panel.locator(MENU).count()
            province.click()
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            province.press("ArrowDown")
            province.press("Enter")
            page.wait_for_timeout(250)
            picked = province.input_value()
            check("键盘：↓ 移动高亮、回车选中、Esc 关闭列表",
                  first_active != moved_active and closed and bool(picked),
                  {"active_before": first_active, "active_after": moved_active,
                   "closed": closed, "enter_value": picked})

            # ---------- 13. 空格选中当前高亮项：↓ 两次 → 第 3 项（三格一致） ----------
            def active_name() -> str:
                node = panel.locator(MENU + " " + ITEM + "[data-active='true'] " + NAME)
                return node.first.inner_text() if node.count() else ""

            close_menu()
            province.fill("")
            city.fill("")
            page.wait_for_timeout(200)
            province.click()
            # 焦点一移开，上一个框的 blur 要等一拍才收菜单：先等干净，再断言只剩一张。
            page.wait_for_timeout(260)
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            page.wait_for_timeout(150)
            province_names = menu_item_names()
            province.press("ArrowDown")
            page.wait_for_timeout(100)
            province.press("ArrowDown")
            page.wait_for_timeout(150)
            province_highlight = active_name()
            shot = shots / "06-space-highlight-third.png"
            page.screenshot(path=str(shot))
            result["shots"].append(str(shot))
            check("省格：↓ 两次后高亮的是第 3 项",
                  len(province_names) >= 3 and province_highlight == province_names[2],
                  {"highlighted": province_highlight, "third": province_names[:3]})
            province.press("Space")
            page.wait_for_timeout(250)
            check("省格：空格选中当前高亮项（第 3 项），不再永远选第一项",
                  province.input_value() == province_highlight
                  and province_highlight != province_names[0],
                  {"value": province.input_value(), "highlighted": province_highlight,
                   "first": province_names[0]})
            shot = shots / "07-space-picked-third.png"
            page.screenshot(path=str(shot))
            result["shots"].append(str(shot))

            province.fill("")
            city.fill("")
            page.wait_for_timeout(150)
            province.fill("hlj")
            page.wait_for_timeout(200)
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            province.press("Space")
            page.wait_for_timeout(300)
            city.click()
            page.wait_for_timeout(260)
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            page.wait_for_timeout(150)
            city_names = menu_item_names()
            city.press("ArrowDown")
            page.wait_for_timeout(100)
            city.press("ArrowDown")
            page.wait_for_timeout(150)
            city_highlight = active_name()
            city.press("Space")
            page.wait_for_timeout(250)
            check("市格：空格选中 ↓ 两次后的第 3 项",
                  len(city_names) >= 3 and city.input_value() == city_highlight
                  and city_highlight == city_names[2],
                  {"value": city.input_value(), "highlighted": city_highlight,
                   "third": city_names[:3]})

            city.fill("")
            page.wait_for_timeout(150)
            city.fill("dq")
            page.wait_for_timeout(200)
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            city.press("Space")
            page.wait_for_timeout(300)
            county.click()
            page.wait_for_timeout(260)
            expect(panel.locator(MENU)).to_be_visible(timeout=10000)
            page.wait_for_timeout(150)
            county_names = menu_item_names()
            county.press("ArrowDown")
            page.wait_for_timeout(100)
            county.press("ArrowDown")
            page.wait_for_timeout(150)
            county_highlight = active_name()
            shot = shots / "08-space-county-highlight.png"
            page.screenshot(path=str(shot))
            result["shots"].append(str(shot))
            county.press("Space")
            page.wait_for_timeout(250)
            check("区县格：空格选中 ↓ 两次后的第 3 项",
                  len(county_names) >= 3 and county.input_value() == county_highlight
                  and county_highlight == county_names[2],
                  {"value": county.input_value(), "highlighted": county_highlight,
                   "third": county_names[:3]})

            browser.close()

        passed = sum(1 for item in checks if item["ok"])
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
    for item in checks:
        print(("PASS " if item["ok"] else "FAIL ") + item["name"])
    print("verdict: %d/%d" % (result["verdict"]["passed"], result["verdict"]["total"]))
    print("probe:", work / "probe.toml")
    for shot in result["shots"]:
        print("shot:", shot)
    return 0 if result["verdict"]["passed"] == result["verdict"]["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
