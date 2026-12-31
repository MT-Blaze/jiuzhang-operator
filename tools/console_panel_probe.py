import sys
import urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(Path(__file__).resolve().parent))
from probe_paths import resolve_plugin_state_file  # noqa: E402
BASE = "http://127.0.0.1:8765/static/workspace.html"
ORIGIN = "http://127.0.0.1:8765"
TOKEN = "dev-token-2026"
JS_RAIL = """
() => Array.from(document.querySelectorAll('#wsPluginList .ws-plugin-row'))
  .map(r => r.getAttribute('data-key'))
"""
def rail_order(tree, plugins):
    def plugin_id(key):
        return str(key or "").split(":", 1)[1]
    visible = {p.get("id") for p in plugins
               if p.get("enabled") is not False and p.get("show_in_sidebar") is not False}
    out = []
    for node in tree:
        key = str(node.get("id", ""))
        if key.startswith("folder:"):
            kids = [k for k in node.get("children", []) if plugin_id(k) in visible]
            if kids:
                out.append(key)
                out.extend(kids)
        elif plugin_id(key) in visible:
            out.append(key)
    return out
def api_get(path):
    with urllib.request.urlopen(ORIGIN + path, timeout=15) as resp:
        return wire.loads(resp.read().decode("utf-8"))
def run(tag: str) -> dict:
    out = Path(".system_generated") / "console_panel_probe" / tag
    out.mkdir(parents=True, exist_ok=True)
    checks = []
    def check(name, passed, detail=""):
        checks.append({"name": name, "passed": bool(passed), "detail": str(detail)[:500]})
    errors = []
    prompt_answer = {"text": ""}
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept(prompt_answer["text"]))
        page.goto(BASE)
        page.wait_for_timeout(2500)
        def snap(name):
            page.screenshot(path=str(out / ("%s.png" % name)))
        for _ in range(4):
            if page.locator("#wsPluginList .ws-plugin-folder-head").count() == 0:
                break
            page.locator("#wsPluginList .ws-plugin-folder-head").first.click(button="right")
            page.wait_for_timeout(300)
            page.get_by_role("menuitem", name="解散文件夹").click()
            page.wait_for_timeout(1200)
        page.locator("#wsConsoleBtn").click()
        page.wait_for_timeout(1800)
        console_tab = page.evaluate(
            "() => { const c = document.getElementById('wsPanelConsole');"
            " return c ? !c.hidden : false; }" )
        check("01 点【设置与控制台】入口打开控制台页签", console_tab, console_tab)
        frame = page.frame_locator("#wsConsoleFrame")
        frame.locator("#stNavPlugin").click()
        page.wait_for_timeout(600)
        cards = frame.locator("#mgList .mg-card")
        cards.first.wait_for(timeout=8000, state="visible")
        snap("01-console-open")
        for named in [p["id"] for p in api_get("/api/plugins")["plugins"] if p.get("nickname")]:
            prompt_answer["text"] = ""
            frame.locator('#mgList .mg-card[data-id="%s"] .mg-rename' % named).first.click()
            page.wait_for_timeout(1500)
        before = api_get("/api/plugins")
        rail_before = page.evaluate(JS_RAIL)
        rows = frame.locator("#mgList .mg-card")
        card_ids = [rows.nth(i).get_attribute("data-id") for i in range(rows.count())]
        rail_ids = [str(k).replace("plugin:", "", 1)
                    for k in rail_before if not str(k).startswith("folder:")]
        card_index = next((i for i, cid in enumerate(card_ids) if cid in rail_ids), None)
        check("02 控制台首卡与左栏首行同插件",
              card_index is not None and card_ids[card_index] == rail_ids[0],
              (card_ids[:3], rail_ids[:2]))
        card_index = card_index or 0
        first_id = card_ids[card_index]
        big0 = rows.nth(card_index).locator(".mg-card-name").inner_text()
        small0 = rows.nth(card_index).locator(".mg-card-official").inner_text()
        check("03 小字写着官方原名与版本", "官方原名：" in small0 and "v" in small0, small0)
        check("04 未起昵称时大字回落官方原名", big0 and big0 in small0, (big0, small0))
        labels = []
        for i in range(rows.count()):
            for b in rows.nth(i).locator("button").all_inner_texts():
                labels.append(b)
        check("05 全表按钮里没有「恢复默认名」那类按钮",
              not any("恢复默认" in b or "默认名" in b for b in labels), sorted(set(labels)))
        check("06 卡片平铺：一卡一插件，无折叠容器",
              rows.count() == len([p for p in before["plugins"]]) and
              frame.locator("#mgList details").count() == 0, rows.count())
        prompt_answer["text"] = "探针别名"
        rows.nth(card_index).locator(".mg-rename").click()
        page.wait_for_timeout(1500)
        big_after = frame.locator("#mgList .mg-card").nth(card_index).locator(".mg-card-name").inner_text()
        small_after = frame.locator("#mgList .mg-card").nth(card_index).locator(".mg-card-official").inner_text()
        check("07 改完昵称大字立即变、小字仍是官方原名",
              big_after == "探针别名" and "官方原名：" in small_after, (big_after, small_after))
        rail_title = page.locator("#wsPluginList .ws-plugin-item-name").first.inner_text()
        check("08 左栏同一行也跟着改名（prefs.changed 实时对齐，不刷新浏览器）",
              rail_title == "探针别名", rail_title)
        snap("02-renamed")
        page.locator("#wsPluginList .ws-plugin-row").first.click(button="right")
        page.wait_for_timeout(250)
        page.get_by_role("menuitem", name="新建文件夹").click()
        page.wait_for_timeout(300)
        prompt_answer["text"] = "探针组"
        page.locator(".ws-dialog input.ws-dialog-field").fill("探针组")
        page.get_by_role("button", name="确定").click()
        page.wait_for_timeout(1500)
        tree = api_get("/api/plugins")["sidebar"]
        folders = [n for n in tree if str(n.get("id", "")).startswith("folder:")]
        tag_text = frame.locator("#mgList .mg-card").nth(card_index).locator(".mg-tag-folder").inner_text()
        check("09 卡片尾部小标签显示所属文件夹",
              len(folders) == 1 and "探针组" in tag_text, (folders, tag_text))
        untagged = [
            frame.locator("#mgList .mg-card").nth(i).locator(".mg-tag-folder").inner_text()
            for i in range(rows.count()) if i != card_index
        ][:2]
        check("10 没分组的明写「未分组」", any("未分组" in t for t in untagged), untagged)
        snap("03-folder-tag")
        rail_keys = page.evaluate(JS_RAIL)
        flat_rail = []
        for n in tree:
            if n.get("kind") == "folder":
                flat_rail.extend(n.get("children", []))
            else:
                flat_rail.append(n.get("id"))
        card_ids = ["plugin:" + cards.nth(i).get_attribute("data-id")
                    for i in range(rows.count())]
        enabled_cards = [k for k in card_ids if k in flat_rail]
        check("11 控制台「已启用」段与左栏树逐条同序",
              enabled_cards == [k for k in flat_rail if k in card_ids],
              list(zip(enabled_cards, flat_rail))[:4])
        body_now = api_get("/api/plugins")
        expect_rail = rail_order(body_now["sidebar"], body_now["plugins"])
        check("12 控制台读的是同一棵后端树（左栏行序 == 树序）",
              rail_keys == expect_rail, list(zip(rail_keys, expect_rail))[:5])
        headless_ids = {p["id"] for p in before["plugins"] if p.get("headless")}
        victim = None
        for i in range(rows.count()):
            cid = rows.nth(i).get_attribute("data-id")
            if cid != first_id and cid not in headless_ids:
                victim, victim_id = rows.nth(i), cid
                break
        if victim is None:
            check("13 停用卡沉到「已停用」段", False, "找不到可停用的普通插件卡")
            browser.close()
            return
        victim_id = victim.get_attribute("data-id")
        victim.locator(".mg-toggle").click()
        page.wait_for_timeout(1800)
        cards2 = frame.locator("#mgList .mg-card")
        order2 = [cards2.nth(i).get_attribute("data-id") for i in range(cards2.count())]
        off_state = cards2.nth(order2.index(victim_id)).get_attribute("data-state")
        sub = cards2.nth(order2.index(victim_id)).locator(".mg-card-sub").inner_text()
        check("13 停用卡沉到「已停用」段", off_state == "disabled"
              and order2.index(victim_id) > order2.index(first_id), (order2[:4], off_state))
        check("14 停用卡写明相对时间", "停用时间：" in sub and "前" in sub or "刚刚" in sub, sub)
        snap("04-disabled")
        again = cards2.nth(order2.index(victim_id)).locator(".mg-card-sub").inner_text()
        page.wait_for_timeout(3000)
        later = frame.locator('#mgList .mg-card[data-id="%s"]' % victim_id).locator(".mg-card-sub").inner_text()
        check("15 相对时间只在渲染那一瞬算一次（3 秒后原样不动）", again == later, (again, later))
        frame.locator('#mgList .mg-card[data-id="%s"] .mg-toggle' % victim_id).click()
        page.wait_for_timeout(1800)
        frame.locator("#stNavPlugin").click()
        page.wait_for_timeout(600)
        prompt_answer["text"] = ""
        frame.locator('#mgList .mg-card[data-id="%s"] .mg-rename' % first_id).click()
        page.wait_for_timeout(1500)
        page.locator("#wsPluginList .ws-plugin-folder-head").first.click(button="right")
        page.wait_for_timeout(250)
        page.get_by_role("menuitem", name="解散文件夹").click()
        page.wait_for_timeout(1200)
        restored = api_get("/api/plugins")
        state_file = resolve_plugin_state_file(Path(__file__).resolve().parents[1] / "data")
        try:
            raw_state = toml_io.load(state_file)
        except (OSError, ValueError):
            raw_state = None
        state_clean = (
            isinstance(raw_state, dict)
            and not raw_state.get("nicknames")
            and not [n for n in raw_state.get("sidebar", [])
                     if str(n.get("id", "")).startswith("folder:")] )
        check("16 探针自造的偏好全部还原（含隔离工作区状态文件）",
              not [p for p in restored["plugins"] if p.get("nickname")]
              and not [n for n in restored["sidebar"] if str(n.get("id", "")).startswith("folder:")]
              and state_clean,
              {"api_nicknames": [p.get("nickname") for p in restored["plugins"] if p.get("nickname")],
               "state_file": str(state_file),
               "state": raw_state})
        browser.close()
    report = {
        "tag": tag,
        "passed": sum(1 for c in checks if c["passed"]),
        "total": len(checks),
        "pageerrors": errors,
        "checks": checks, }
    (out / "probe.toml").write_text(toml_io.dumps(report), encoding="utf-8")
    report["probe_json"] = str(out / "probe.toml")
    return report
if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    tag = sys.argv[1] if len(sys.argv) > 1 else "run"
    rep = run(tag)
    print("probe_json:", rep["probe_json"])
    print("passed: %d/%d  pageerrors: %d" % (rep["passed"], rep["total"], len(rep["pageerrors"])))
    for c in rep["checks"]:
        print("%s %-52s %s" % ("PASS" if c["passed"] else "FAIL", c["name"], c["detail"]))
    if rep["pageerrors"]:
        print("PAGE ERRORS:", wire.dumps(rep["pageerrors"], ensure_ascii=False)[:600])
