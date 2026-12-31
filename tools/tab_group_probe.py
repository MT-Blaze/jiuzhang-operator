import io
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(Path(__file__).resolve().parent))
from probe_paths import resolve_plugin_state_file  # noqa: E402
ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8765/static/workspace.html"
ORIGIN = "http://127.0.0.1:8765"
TOKEN = "dev-token-2026"
FIXTURE_ID = "org.example.stage-weight"
FIXTURE_ZIP = ROOT / "examples" / "stage_weight_probe_plugin.zip"
FIXTURE_TABS = 2              # 夹具 singleton=false，开两页
FILLER_PREFIX = "org.example.tabfill"
MIN_PLUGIN_TABS = 14
STATE_FILE = resolve_plugin_state_file(ROOT / "data")
NOISE = ("ERR_FAILED", "Failed to load resource")
JS_BAR = """
() => {
  const page = document.querySelector('.ws-page');
  const bar = document.getElementById('wsTabs');
  const top = bar ? Array.from(bar.querySelectorAll(':scope > .ws-tab, :scope > .ws-tab-group')) : [];
  const groups = bar ? Array.from(bar.querySelectorAll(':scope > .ws-tab-group')) : [];
  // 挤爆态成员页签收进下拉，顶层只剩组名页签；120px 定宽管的是栏上这一条，
  // 所以量「栏上第一个没进下拉的页签（平铺页或组名页签）」，别只认顶层 .ws-tab。
  const first = bar ? bar.querySelector('.ws-tab:not(.ws-tab-in-group)') : null;
  const left = document.querySelector('.ws-tab-scroll-btn');
  const right = Array.from(document.querySelectorAll('.ws-tab-scroll-btn')).pop();
  const side = document.querySelector('.ws-sidebar');
  return {
    many: page ? page.classList.contains('ws-tabs-many') : null,
    immersive: page ? page.getAttribute('data-immersive') : null,
    side: page ? page.getAttribute('data-side') : null,
    rail: page ? page.getAttribute('data-immersive-rail') : null,
    fullscreen: Boolean(document.fullscreenElement),
    topCount: top.length,
    groupCount: groups.length,
    firstWidth: first ? Math.round(first.getBoundingClientRect().width) : null,
    scrollLeft: bar ? Math.round(bar.scrollLeft) : null,
    arrows: left && right ? [left.hidden === false, right.hidden === false] : null,
    sidebarWidth: side ? Math.round(side.getBoundingClientRect().width) : null,
    sidebarPos: side ? getComputedStyle(side).position : null,
  };
}
"""
JS_REGIONS = """
() => {
  const vis = (sel) => {
    const n = document.querySelector(sel);
    if (!n) return false;
    const r = n.getBoundingClientRect();
    return r.width > 40 && r.height > 40;
  };
  return {
    context: vis('.ws-context'),
    dock: vis('.ws-dock'),
  };
}
"""
JS_TABS = "() => window.JzoStage.tabs()"
def is_noise(text):
    return any(n in text for n in NOISE)
def api_get(path):
    with urllib.request.urlopen(ORIGIN + path, timeout=15) as resp:
        return wire.loads(resp.read().decode("utf-8"))
def api_send(path, body, method="POST"):
    req = urllib.request.Request(
        ORIGIN + path,
        data=wire.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-JZO-Token": TOKEN},
        method=method, )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return wire.loads(resp.read().decode("utf-8"))
def api_upload(path, blob):
    req = urllib.request.Request(
        ORIGIN + path,
        data=blob,
        headers={"Content-Type": "application/zip", "X-JZO-Token": TOKEN},
        method="POST", )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return wire.loads(resp.read().decode("utf-8"))
def api_delete(path):
    req = urllib.request.Request(ORIGIN + path, headers={"X-JZO-Token": TOKEN}, method="DELETE")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return wire.loads(resp.read().decode("utf-8"))
def filler_zip_bytes(seq: int):
    plugin_id = "%s-%02d" % (FILLER_PREFIX, seq)
    buf = io.BytesIO()
    with zipfile.ZipFile(FIXTURE_ZIP) as src, \
            zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as dst:
        for name in src.namelist():
            data = src.read(name)
            relative = name.split("/", 1)[1]
            if relative == "plugin.toml":
                meta = wire.loads(data.decode("utf-8"))
                meta["id"] = plugin_id
                meta["name"] = "补位夹具 %02d" % seq
                meta["description"] = "军令 #16 模块三补位夹具：只为把画布页签数推过 10，供溢出与分组判据取证。"
                data = wire.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8")
            dst.writestr("%s/%s" % (plugin_id, relative), data)
    return plugin_id, buf.getvalue()
def install_fillers(need: int):
    installed, detail = [], []
    for seq in range(1, need + 1):
        plugin_id, blob = filler_zip_bytes(seq)
        try:
            resp = api_upload("/api/plugins/install?replace=true", blob)
            ok = resp.get("installed") is True
        except Exception as exc:  # noqa: BLE001 - 少装一个就是一条红判据，别抛出去
            detail.append((plugin_id, repr(exc)))
            continue
        if ok:
            installed.append(plugin_id)
        detail.append((plugin_id, ok))
    return installed, detail
def run(tag: str) -> dict:
    out = Path(".system_generated") / "tab_group_probe" / tag
    out.mkdir(parents=True, exist_ok=True)
    checks = []
    errors = []
    state_backup = STATE_FILE.read_bytes() if STATE_FILE.exists() else None
    STATE_FILE.write_text(toml_io.dumps({"disabled": []}), encoding="utf-8")
    def strip_probe_folders(tree):
        flat, dirty = [], False
        for node in tree or []:
            key = str(node.get("id", ""))
            if node.get("kind") == "folder" and (
                    key.startswith("folder:probe-")
                    or str(node.get("name", "")).startswith("探针组")):
                dirty = True
                flat.extend({"kind": "plugin", "id": kid} for kid in node.get("children", []))
            else:
                flat.append(node)
        return flat, dirty
    live_tree = api_get("/api/plugins").get("sidebar") or []
    flat_tree, tree_dirty = strip_probe_folders(live_tree)
    if tree_dirty:
        api_send("/api/plugins/sidebar", {"sidebar": flat_tree})
        print("开局清场：摊平了上一轮残留的探针文件夹 %d 个"
              % len([n for n in live_tree if n.get("kind") == "folder"
                     and str(n.get("id", "")).startswith("folder:probe-")]))
    def check(name, passed, detail=""):
        checks.append({"name": name, "passed": bool(passed), "detail": str(detail)[:500]})
    try:
        subprocess.run([sys.executable, str(ROOT / "examples" / "build_stage_weight_probe_plugin.py")],
                       check=True, capture_output=True)
        install = api_upload("/api/plugins/install?replace=true", FIXTURE_ZIP.read_bytes())
        installed = install.get("installed") is True
        detail = install.get("plugin", {}).get("id")
    except Exception as exc:  # noqa: BLE001 - 夹具装不上就是一条红判据，别抛出去
        installed, detail = False, repr(exc)
    check("00 取证夹具插件安装成功", installed, detail)
    try:
        repo_ids = [p["id"] for p in api_get("/api/plugins")["plugins"]
                    if p.get("enabled") is not False and not p["id"].startswith(FILLER_PREFIX)]
    except Exception as exc:  # noqa: BLE001
        repo_ids, installed = [], False
        detail = repr(exc)
    need = max(0, MIN_PLUGIN_TABS - len(repo_ids) - FIXTURE_TABS)
    filler_ids, fill_detail = install_fillers(need) if need else ([], [])
    check("00b 补位夹具装够（页签数须越过 10 这条线）",
          installed and len(repo_ids) + len(filler_ids) + FIXTURE_TABS >= MIN_PLUGIN_TABS,
          (len(repo_ids), len(filler_ids), fill_detail[:3]))
    def drive(pw):
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE)
        page.wait_for_timeout(2600)
        def snap(name):
            page.screenshot(path=str(out / ("%s.png" % name)))
        def bar():
            return page.evaluate(JS_BAR)
        def open_plugin(plugin_id, index=None):
            script = "() => {" \
                "return fetch('/api/plugins').then(r => r.json()).then(data => {" \
                "const p = data.plugins.filter(x => x.id === '%s')[0];" \
                "if (!p) return null;" \
                "const t = window.JzoStage.openPlugin(p);" \
                "return t ? t.key : null;});}" % plugin_id
            key = page.evaluate(script)
            page.wait_for_timeout(1800 if index is None else 1200)
            return key
        live_plugins = api_get("/api/plugins")["plugins"]
        ids = [p["id"] for p in live_plugins if p.get("enabled") is not False]
        filler_present = [i for i in ids if i.startswith(FILLER_PREFIX)]
        heavy_ids = [i for i in ids if i != FIXTURE_ID and i not in filler_present]
        headless_ids = {p["id"] for p in live_plugins if p.get("headless")}
        openable_ids = [i for i in heavy_ids if i not in headless_ids]
        opened = [open_plugin(openable_ids[i]) for i in range(3)]
        state = bar()
        check("01 未挤爆时页签逐个平铺（无分组页签）",
              state["groupCount"] == 0 and state["topCount"] >= 3
              and state["many"] is False and all(opened), state)
        snap("01-flat")
        first_key = page.evaluate("() => window.JzoStage.tabs()[1].key")
        sel = '#wsTabs > .ws-tab[data-tab="%s"]' % first_key
        page.locator(sel).dblclick()
        page.wait_for_timeout(900)
        state = bar()
        regions = page.evaluate(JS_REGIONS)
        check("02 双击页签进入真全屏（document.fullscreenElement 在场）",
              state["fullscreen"] is True, state["fullscreen"])
        check("03 沉浸中底座状态位 data-immersive=on", state["immersive"] == "on", state["immersive"])
        check("04 沉浸中左侧导航栏收起（宽度 0）", state["sidebarWidth"] == 0, state["sidebarWidth"])
        check("05 沉浸中右栏与输出日志仍在场",
              regions["context"] and regions["dock"], regions)
        snap("02-immersive")
        page.locator("#wsOpenSidebar").click()
        page.wait_for_timeout(700)
        state = bar()
        check("06 全屏中点画布【入口】把浮层唤出（position:fixed、非零宽、仍在全屏）",
              state["rail"] == "on" and state["sidebarPos"] == "fixed"
              and state["sidebarWidth"] >= 200 and state["fullscreen"] is True, state)
        snap("03-immersive-rail")
        page.locator("#wsOpenSidebar").click()
        page.wait_for_timeout(700)
        state = bar()
        check("06b 再点一次把浮层收回（左栏让位、全屏不退）",
              state["rail"] is None and state["sidebarWidth"] == 0
              and state["fullscreen"] is True, state)
        page.locator(sel).dblclick()
        page.wait_for_timeout(900)
        state = bar()
        check("07 再次双击同页签退出沉浸（属性与全屏一起退）",
              state["immersive"] is None and state["fullscreen"] is False, state)
        page.locator(sel).dblclick()
        page.wait_for_timeout(800)
        entered = bar()
        page.keyboard.press("Escape")
        page.wait_for_timeout(900)
        state = bar()
        check("08 Esc 也退出沉浸（不留半吊子状态）",
              entered["immersive"] == "on" and state["immersive"] is None
              and state["fullscreen"] is False, (entered, state))
        light_first = open_plugin(FIXTURE_ID)
        page.wait_for_timeout(1200)
        light_second = open_plugin(FIXTURE_ID, index=1)
        page.wait_for_timeout(1400)
        dock_texts = page.evaluate(
            "() => Array.from(document.querySelectorAll('#wsDockLog .ws-dock-item'))"
            ".map(x => x.textContent || '')" )
        tabs_state = page.evaluate(JS_TABS)
        suspended = [t for t in tabs_state if t["key"] == light_first and t.get("suspended")]
        echoed = any("plugin.suspend" in t for t in dock_texts)
        check("09 light 页签切后台被标浅休眠，且插件自己承认收到 plugin.suspend",
              bool(suspended) and echoed, (suspended, [t for t in dock_texts if "stage-weight" in t][:2]))
        page.evaluate("() => window.JzoStage.activate('%s')" % light_first)
        page.wait_for_timeout(1200)
        dock_texts = page.evaluate(
            "() => Array.from(document.querySelectorAll('#wsDockLog .ws-dock-item'))"
            ".map(x => x.textContent || '')" )
        tabs_state = page.evaluate(JS_TABS)
        resumed = [t for t in tabs_state if t["key"] == light_first and not t.get("suspended")]
        check("10 切回前台补发 plugin.resume（沙箱确实收到）",
              bool(resumed) and any("plugin.resume" in t for t in dock_texts),
              [t for t in dock_texts if "plugin.resume" in t][:1])
        for i in range(3, 6):
            open_plugin(heavy_ids[i])
        tabs_state = page.evaluate(JS_TABS)
        heavy_live = [t for t in tabs_state if t["kind"] == "plugin"
                      and t.get("weight") == "heavy" and t["state"] == "live"]
        heavy_sleep = [t for t in tabs_state if t["kind"] == "plugin"
                       and t.get("weight") == "heavy" and t["state"] == "sleep"]
        light_live = [t for t in tabs_state if t.get("weight") == "light" and t["state"] == "live"]
        check("11 重型页签超过 3 个即强制 LRU 深休眠",
              len(heavy_live) <= 3 and len(heavy_sleep) >= 1, (len(heavy_live), len(heavy_sleep)))
        check("12 轻量页签不占深休眠名额（全在场，只浅休眠）",
              len(light_live) >= 2, [t["key"] for t in light_live])
        snap("04-lru")
        page.evaluate("() => { if (document.fullscreenElement) document.exitFullscreen(); }")
        page.wait_for_timeout(700)
        if bar()["immersive"] == "on":
            page.locator(sel).dblclick()
            page.wait_for_timeout(700)
        page.set_viewport_size({"width": 1000, "height": 760})
        page.wait_for_timeout(400)
        for i in range(6, len(heavy_ids)):
            open_plugin(heavy_ids[i])
        for filler in filler_present:
            open_plugin(filler)
        state = bar()
        check("13 超过 10 个页签后固定宽度 120px 并进入横滚态",
              state["many"] is True and state["firstWidth"] == 120, state)
        def read_groups():
            return page.evaluate(
                "() => Array.from(document.querySelectorAll('#wsTabs > .ws-tab-group')).map(g => ({"
                "key: g.getAttribute('data-group'),"
                "label: (g.querySelector('.ws-tab-group-chip .ws-tab-label') || {}).textContent,"
                "count: (g.querySelector('.ws-tab-count') || {}).textContent,"
                "kids: Array.from(g.querySelectorAll('.ws-tab-group-list .ws-tab')).map(t => t.getAttribute('data-tab')),"
                "open: (g.querySelector('.ws-tab-group-list') || {}).hidden === false,"
                "}))" )
        groups = read_groups()
        check("17 挤爆后同组页签收成分组名页签，未分组的进【未分组】",
              len(groups) >= 1 and any(g["label"] == "未分组" and int(g["count"]) >= 2 for g in groups),
              [(g["key"], g["label"], g["count"]) for g in groups])
        ungrouped = next((g for g in groups if g["label"] == "未分组"), None)
        check("18 成员页签不再占顶层，收进各自的下拉里",
              ungrouped and all(k not in
                                page.evaluate("() => Array.from(document.querySelectorAll('#wsTabs > .ws-tab'))"
                                              ".map(t => t.getAttribute('data-tab'))")
                                for k in ungrouped["kids"]), ungrouped)
        snap("05-overflow")
        discovery = api_get("/api/plugins")
        tree = discovery["sidebar"]
        headless = {"plugin:" + p["id"] for p in discovery.get("plugins", []) if p.get("headless")}
        plugin_keys = [n["id"] for n in tree
                       if n.get("kind") != "folder" and n["id"] not in headless]
        buckets = [plugin_keys[i:i + 2] for i in range(0, len(plugin_keys) - 2, 2)]
        folder_tree = [{"kind": "folder", "id": "folder:probe-%d" % i,
                        "name": "探针组%d" % (i + 1), "children": chunk}
                       for i, chunk in enumerate(buckets)] + \
            [{"kind": "plugin", "id": k} for k in plugin_keys[len(buckets) * 2:]]
        api_send("/api/plugins/sidebar", {"sidebar": folder_tree})
        groups = read_groups()
        deadline = time.time() + 20
        while not any(g["label"] == "探针组1" for g in groups) and time.time() < deadline:
            page.wait_for_timeout(1200)
            groups = read_groups()
        labels = [g["label"] for g in groups]
        check("21 文件夹那组用文件夹名当分组页签（左栏树是唯一事实来源）",
              "探针组1" in labels, labels)
        snap("06-groups")
        state = bar()
        check("14 左右小箭头在场", state["arrows"] == [True, True], state)
        before_scroll = state["scrollLeft"]
        if state["arrows"] == [True, True]:
            page.locator(".ws-tab-scroll-btn >> nth=-1").click()
        page.wait_for_timeout(700)
        after_arrow = bar()["scrollLeft"]
        page.evaluate(
            "() => { const b = document.getElementById('wsTabs');"
            "b.dispatchEvent(new WheelEvent('wheel', {deltaY: 240, bubbles: true, cancelable: true})); }" )
        page.wait_for_timeout(400)
        after_wheel = bar()["scrollLeft"]
        check("15 点小箭头真的横滚", after_arrow > before_scroll, (before_scroll, after_arrow))
        check("16 滚轮滑动同样生效", after_wheel > after_arrow, (after_arrow, after_wheel))
        snap("07-scroll")
        page.evaluate("() => { document.getElementById('wsTabs').scrollLeft = 0; }")
        page.wait_for_timeout(300)
        groups = read_groups()
        target = next((g for g in groups if g["label"] == "探针组1"), None)
        check("19a 每个文件夹各自收成一个组名页签（计数对上）",
              target and int(target["count"]) == len(target["kids"]) >= 2,
              [(g["label"], g["count"]) for g in groups])
        if not target:
            check("19 单击组名摊开子页签（可见、不被页签栏裁掉）", False, "组名页签没在场，无从点开")
            check("20 点子页签即切页并收摊，组名页签标明当前在这一组", False, "同上")
            browser.close()
            return
        chip = page.locator('.ws-tab-group[data-group="%s"] .ws-tab-group-chip' % target["key"])
        chip.click()
        page.wait_for_timeout(500)
        opened = page.evaluate(
            "() => { const g = document.querySelector('.ws-tab-group[data-group=\"%s\"]');"
            "const list = g.querySelector('.ws-tab-group-list');"
            "const r = list.getBoundingClientRect();"
            "return {hidden: list.hidden, expanded: g.querySelector('.ws-tab-group-chip')"
            ".getAttribute('aria-expanded'), kids: list.querySelectorAll('.ws-tab').length,"
            "inView: r.top >= 0 && r.height > 40};}" % target["key"] )
        check("19 单击组名摊开子页签（可见、不被页签栏裁掉）",
              opened["hidden"] is False and opened["expanded"] == "true"
              and opened["kids"] >= 2 and opened["inView"], opened)
        snap("08-dropdown")
        kid = target["kids"][-1]
        kid_sel = '#wsTabs .ws-tab-group-list .ws-tab[data-tab="%s"] .ws-tab-label' % kid
        if page.locator(kid_sel).count() == 0:
            check("20 点子页签即切页并收摊，组名页签标明当前在这一组", False,
                  {"kid_gone": kid, "groups": [(g["key"], g["label"]) for g in read_groups()]})
        else:
            page.locator(kid_sel).click()
            page.wait_for_timeout(1200)
            fresh = next((g for g in read_groups() if g["label"] == target["label"]), target)
            after = page.evaluate(
                "() => { const g = document.querySelector('.ws-tab-group[data-group=\"%s\"]');"
                "if (!g) return {missing: true, key: '%s',"
                " top: Array.from(document.querySelectorAll('#wsTabs > .ws-tab'))"
                ".map(t => t.getAttribute('data-tab')),"
                " groups: Array.from(document.querySelectorAll('#wsTabs > .ws-tab-group'))"
                ".map(x => x.getAttribute('data-group')),"
                " stage: (window.JzoStage && window.JzoStage.tabs())"
                ".map(t => [String(t.key).slice(-14), String(t.group || '')])};"
                "const list = g.querySelector('.ws-tab-group-list');"
                "const kidTab = document.querySelector('#wsTabs .ws-tab[data-tab=\"%s\"]');"
                "return {missing: false, hidden: list ? list.hidden : null,"
                "selected: g.querySelector('.ws-tab-group-chip').classList.contains('is-active'),"
                "aria: kidTab ? kidTab.getAttribute('aria-selected') : null};}"
                % (fresh["key"], fresh["key"], kid) )
            if after.get("missing") is True:
                after["tree"] = [(str(n.get("id"))[-12:], len(n.get("children") or []))
                                 for n in api_get("/api/plugins")["sidebar"]]
                print("判据 20 缺组现场：", wire.dumps(after, ensure_ascii=False))
            check("20 点子页签即切页并收摊，组名页签标明当前在这一组",
                  after.get("missing") is not True and after.get("hidden") is True
                  and after.get("aria") == "true" and after.get("selected"), after)
            snap("09-after-kid-click")
        browser.close()
    try:
        with sync_playwright() as pw:
            drive(pw)
    except Exception as exc:  # noqa: BLE001 - 炸了也要落盘，不然证据全丢
        check("99 探针中途炸裂（下面这些判据只跑到炸点为止）", False, repr(exc))
    removed, leftover_errors = True, []
    for plugin_id in [FIXTURE_ID] + filler_ids:
        try:
            api_delete("/api/plugins/%s" % plugin_id)
        except Exception as exc:  # noqa: BLE001 - 收尾失败只记账，不许盖掉前面的证据
            removed = False
            leftover_errors.append((plugin_id, repr(exc)))
            print("夹具卸载失败：%s -> %s" % (plugin_id, exc))
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    if state_backup is not None:
        STATE_FILE.write_bytes(state_backup)
    else:
        STATE_FILE.write_text(toml_io.dumps({"disabled": [], "disabled_at": {},
                                          "nicknames": {}, "sidebar": []}), encoding="utf-8")
    try:
        remaining = [p["id"] for p in api_get("/api/plugins")["plugins"]]
        leftover = toml_io.load(STATE_FILE)
        restored = (FIXTURE_ID not in remaining
                    and not [i for i in remaining if i.startswith(FILLER_PREFIX)]
                    and not leftover.get("nicknames")
                    and not [n for n in leftover.get("sidebar", [])
                             if str(n.get("id", "")).startswith("folder:")])
        detail = ([i for i in remaining if i == FIXTURE_ID or i.startswith(FILLER_PREFIX)],
                  wire.dumps(leftover, ensure_ascii=False)[:200])
    except Exception as exc:  # noqa: BLE001
        restored, detail = False, repr(exc)
    check("22 夹具已卸载且隔离工作区偏好还原", removed and restored,
          {"state_file": str(STATE_FILE), "detail": detail,
           "leftover_errors": leftover_errors[:2]})
    report = {
        "tag": tag,
        "passed": sum(1 for c in checks if c["passed"]),
        "total": len(checks),
        "pageerrors": [e for e in errors if not is_noise(e)],
        "raw_pageerrors": len(errors),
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
        print("PAGE ERRORS:", wire.dumps(rep["pageerrors"], ensure_ascii=False)[:800])
