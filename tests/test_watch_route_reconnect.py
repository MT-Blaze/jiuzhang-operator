# -*- coding: utf-8 -*-
"""批次轮询不许假死（2026-12-07 卡）：断线要显形、恢复要追平、收摊只认 done。

判据：
- 连续两次失败 → 界面出现「与服务端的连接断了，正在重试…」，并按 1/2/4/8/15 秒退避；
- 一次失败绝不停表，业务错误（4xx）不许冒充断线；
- 恢复后自动拉最新 batch_list、重画批次卡、把断线期间的流水补播一遍；
- 只有 `route.done` 才收摊；空响应（matched=0）继续轮询；
- 停表线 30 分钟 > 后端识别上限 15 分钟；长任务只在 30 分钟无进度时告警、不停表；
- 后开的批次并进 watching 集合，不把先开的踢掉。

真机部分用 Chromium 打开页面、加载**真的** `dist/ui_intake.js`，宿主桥是桩：
`hostCall` 拒绝即「服务端不可达」，改回 resolve 即「服务恢复」。
虚拟时钟把 12 分钟压进几秒，判据仍是同一段真实代码。

运行：`.venv/Scripts/python.exe -m unittest tests.test_watch_route_reconnect`
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import plugin_source_root  # noqa: E402

UI_INTAKE = (plugin_source_root() or (ROOT / "plugins")) / "org.jiuzhang.editor" / "dist" / "ui_intake.js"
UI_ROUTE = UI_INTAKE.with_name("ui_intake_route.js")
UI_FAILURE = UI_INTAKE.with_name("ui_failure_surface.js")

HARNESS_JS = r"""
(function () {
  window.__log = [];
  window.__warn = [];
  window.__calls = [];
  window.__surface = [];
  window.__refresh = 0;
  window.__mode = "timeout";
  window.__batches = { batches: [] };
  window.__virtualNow = 1700000000000;
  window.__advanceOnCall = 0;
  window.__tickProgress = false;
  window.__started = window.__virtualNow;
  Date.now = function () { return window.__virtualNow; };
  function record(bucket, text) { window[bucket].push(String(text)); }
  function make(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }
  function hostCall(method, payload, timeoutMs) {
    window.__virtualNow += window.__advanceOnCall || 0;
    window.__calls.push(window.performance.now());
    var route = (((window.__batches || {}).batches || [])[0] || {}).route;
    if (window.__tickProgress && route && Array.isArray(route.progress) && route.progress.length) {
      route.progress[0].seq = (Number(route.progress[0].seq) || 0) + 1;
    }
    var mode = window.__mode;
    return new Promise(function (resolve, reject) {
      window.setTimeout(function () {
        if (mode === "timeout") {
          reject(new Error("宿主响应超时（20s）"));
          return;
        }
        if (mode === "business") {
          var error = new Error("宿主返回失败");
          error.code = "HOST_404";
          error.status = 404;
          reject(error);
          return;
        }
        resolve(window.__batches);
      }, 1);
    });
  }
  var root = document.createElement("div");
  root.id = "harness-root";
  document.body.appendChild(root);
  var state = { basket: [], ingestLayoutEngine: "auto",
                ingestRecognizeEngine: "auto", slot: "stage.center" };
  window.__intake = window.JzoEditorIntake.create({
    coreState: { state: state },
    cropOpen: function () { return false; },
    dock: function (text) { record("__log", text); },
    dockWarn: function (text) { record("__warn", text); },
    el: make,
    errorDetail: function (error) { return (error && error.message) || ""; },
    hostCall: hostCall,
    modelGate: function () { return true; },
    panelSay: function (text) { record("__log", text); },
    publish: function () {},
    refreshBatches: function () { window.__refresh += 1; },
    surfaceReport: function (id, route) {
      window.__surface.push({
        id: id,
        done: Boolean(route && route.done),
        texts: ((route && route.progress) || []).map(function (step) {
          return String(step.text || "");
        })
      });
    },
    dom: { basketEl: null, basketEmptyEl: null, basketFileEl: null,
           basketFootEl: null, basketGoEl: null, basketListEl: null, root: root }
  });
})();
"""

LINK_TEXT = "与服务端的连接断了，正在重试…"


def _batch(batch_id: str, *, done: bool = False, seq: int = 1,
           text: str = "识别中 0/17") -> dict:
    return {
        "batch_id": batch_id,
        "pending_count": 0,
        "total": 17,
        "route": {
            "done": done,
            "note": "",
            "progress": [{"seq": seq, "text": text, "level": "info"}],
        },
    }


def _batches(*cards: dict) -> dict:
    return {"batches": list(cards)}


class WatchRouteContractTest(unittest.TestCase):
    """静态判据：阈值、退避、文案、停表条件都在源码里钉住。"""

    def test_stall_line_is_longer_than_backend_limit(self) -> None:
        js = UI_ROUTE.read_text(encoding="utf-8")
        hit = re.search(r"ROUTE_STALL_MS\s*=\s*(\d+)", js)
        self.assertIsNotNone(hit, "找不到停表阈值")
        value = int(hit.group(1))
        self.assertGreaterEqual(value, 1800000, "停表线必须 ≥30 分钟")
        self.assertGreater(value, 900000, "停表线必须长于后端 900 秒识别上限")

    def test_retry_chain_and_banner_are_present(self) -> None:
        js = UI_ROUTE.read_text(encoding="utf-8")
        self.assertIn("ROUTE_RETRY_MS = [1000, 2000, 4000, 8000, 15000]", js)
        self.assertIn(LINK_TEXT, js)
        self.assertIn("routeLinkError", js)
        self.assertNotIn("checkStall(", js, "旧停表函数必须彻底退场")
        self.assertNotIn("setInterval", js, "轮询改递归 setTimeout，断线才能退避")
        self.assertNotIn("clearInterval", js)

    def test_heartbeat_merge_window_is_short_enough(self) -> None:
        js = UI_FAILURE.read_text(encoding="utf-8")
        hit = re.search(r"HB_REFRESH_MS\s*=\s*(\d+)", js)
        self.assertIsNotNone(hit)
        self.assertLessEqual(int(hit.group(1)), 5000, "心跳合并 5 秒，别看着像冻结")


class WatchRouteBrowserTest(unittest.TestCase):
    """真 Chromium + 真 ui_intake.js：断线、恢复、长任务、多批次并集。"""

    @classmethod
    def setUpClass(cls) -> None:
        # Chromium 的 profile 放证据目录（.system_generated/ 已 gitignore）：
        # 系统 TEMP 在安全软件下会 EPERM，塞进 tests/ 又会被别的 git add 顺手带走。
        base = ROOT / ".system_generated" / "watch_route_reconnect"
        base.mkdir(parents=True, exist_ok=True)
        cls.tmp = tempfile.mkdtemp(prefix="pw-", dir=str(base))
        cls._saved_temp = (os.environ.get("TEMP"), os.environ.get("TMP"))
        os.environ["TEMP"] = cls.tmp
        os.environ["TMP"] = cls.tmp
        tempfile.tempdir = cls.tmp
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as error:  # pragma: no cover - 环境缺 playwright
            cls._restore_temp()
            shutil.rmtree(cls.tmp, ignore_errors=True)
            raise unittest.SkipTest("没装 playwright：" + str(error))
        try:
            cls.player = sync_playwright().start()
            cls.browser = cls.player.chromium.launch()
        except Exception as error:  # pragma: no cover - 没装 chromium
            cls._restore_temp()
            shutil.rmtree(cls.tmp, ignore_errors=True)
            raise unittest.SkipTest("Chromium 起不来：" + str(error))

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            cls.browser.close()
            cls.player.stop()
        finally:
            cls._restore_temp()
            shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def _restore_temp(cls) -> None:
        for key, value in zip(("TEMP", "TMP"), cls._saved_temp):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        tempfile.tempdir = None

    def _open(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content("<!doctype html><html><body></body></html>")
        page.add_script_tag(path=str(UI_ROUTE))
        page.add_script_tag(path=str(UI_INTAKE))
        page.evaluate(HARNESS_JS)
        return page

    def _watch(self, page, ids) -> None:
        page.evaluate("(ids) => window.__intake.watchRoute(ids)", ids)

    def _set(self, page, mode: str, batches: dict, **extra) -> None:
        page.evaluate("(payload) => { window.__mode = payload.mode; "
                      "window.__batches = payload.batches; "
                      "window.__advanceOnCall = payload.advance || 0; "
                      "window.__tickProgress = Boolean(payload.tick); }",
                      {"mode": mode, "batches": batches,
                       "advance": extra.get("advance", 0),
                       "tick": extra.get("tick", False)})

    def _log(self, page) -> tuple[list, list, list, int]:
        data = page.evaluate("() => ({warn: window.__warn, log: window.__log, "
                             "calls: window.__calls, refresh: window.__refresh, "
                             "surface: window.__surface})")
        return data["warn"], data["log"], data["calls"], data["refresh"]

    def test_01_link_lost_banner_backoff_and_auto_catch_up(self) -> None:
        page = self._open()
        self._set(page, "timeout", _batches())
        self._watch(page, ["B-001"])
        page.wait_for_function(
            "(text) => { var node = document.querySelector('.ed-link-status'); "
            "return node && !node.hidden && node.textContent.indexOf(text) >= 0; }",
            arg=LINK_TEXT, timeout=8000)
        page.wait_for_function("() => window.__calls.length >= 4", timeout=16000)
        calls = page.evaluate("window.__calls")
        gaps = [round(calls[i + 1] - calls[i]) for i in range(min(3, len(calls) - 1))]
        self.assertGreaterEqual(gaps[0], 800, "第一次重试约 1 秒")
        self.assertGreaterEqual(gaps[1], 1700, "第二次重试约 2 秒")
        self.assertGreaterEqual(gaps[2], 3500, "第三次重试约 4 秒")
        self.assertGreaterEqual(len(calls), 4, "失败不许停表，必须继续重试")

        self._set(page, "ok", _batches(_batch("B-001", seq=3, text="断线期间的流水")))
        page.wait_for_function(
            "() => { var node = document.querySelector('.ed-link-status'); "
            "return node && node.hidden; }", timeout=12000)
        page.wait_for_function("() => window.__surface.length > 0", timeout=12000)
        warn, log, _calls, refresh = self._log(page)
        self.assertTrue(any("连接已恢复" in text for text in log))
        self.assertGreaterEqual(refresh, 1, "恢复后必须重画批次卡")
        surface = page.evaluate("window.__surface")
        texts = [text for row in surface for text in row["texts"]]
        self.assertIn("断线期间的流水", texts, "恢复后要把断线期间漏掉的流水补播")

        self._set(page, "ok", _batches(_batch("B-001", done=True, seq=4)))
        page.wait_for_function("() => { var node = document.querySelector('.ed-link-status'); "
                               "return !node || node.hidden; }", timeout=8000)
        page.wait_for_timeout(6000)
        stable = page.evaluate("window.__calls.length")
        page.wait_for_timeout(1200)
        self.assertEqual(page.evaluate("window.__calls.length"), stable,
                         "route.done 后必须收摊，不能变成死循环")

    def test_02_business_error_does_not_fake_a_link_loss(self) -> None:
        page = self._open()
        self._set(page, "business", _batches())
        self._watch(page, ["B-001"])
        page.wait_for_function("() => window.__warn.length > 0", timeout=6000)
        warn = page.evaluate("window.__warn")
        self.assertTrue(any("批次进度查询失败" in text for text in warn))
        self.assertFalse(page.evaluate(
            "() => { var n = document.querySelector('.ed-link-status'); "
            "return Boolean(n && !n.hidden); }"),
            "4xx 是业务错误，不许冒充「连接断了」")
        self.assertGreaterEqual(page.evaluate("window.__calls.length"), 1)

    def test_03_twelve_minute_batch_keeps_progress_and_finishes(self) -> None:
        """虚拟时钟 10 分钟/拍：12 分钟里每拍都有新进度，不许告警、不许停表。"""
        page = self._open()
        self._set(page, "ok", _batches(_batch("B-001", seq=1)),
                  advance=600000, tick=True)
        self._watch(page, ["B-001"])
        page.wait_for_function(
            "() => (window.__virtualNow - window.__started) >= 720000", timeout=20000)
        warn = page.evaluate("window.__warn")
        self.assertFalse(any("30 分钟无新进度" in text for text in warn),
                         "12 分钟的正常任务不许被判超时")
        self.assertGreaterEqual(page.evaluate("window.__calls.length"), 2,
                                "长任务期间轮询必须一直在跑")
        self._set(page, "ok", _batches(_batch("B-001", done=True, seq=9)),
                  advance=600000, tick=True)
        page.wait_for_function("() => window.__refresh > 0", timeout=8000)
        page.wait_for_timeout(5500)
        stable = page.evaluate("window.__calls.length")
        page.wait_for_timeout(1200)
        self.assertEqual(page.evaluate("window.__calls.length"), stable,
                         "长任务收口后自动收摊，无需刷新")

    def test_04_stall_only_warns_never_stops(self) -> None:
        page = self._open()
        self._set(page, "ok", _batches(_batch("B-001", seq=1)),
                  advance=31 * 60000, tick=False)
        self._watch(page, ["B-001"])
        page.wait_for_function(
            "() => window.__warn.some(function (t) { "
            "return String(t).indexOf('30 分钟无新进度') >= 0; })", timeout=12000)
        before = page.evaluate("window.__calls.length")
        page.wait_for_timeout(6000)
        self.assertGreater(page.evaluate("window.__calls.length"), before,
                           "超时只告警，收摊只认 route.done")

    def test_05_second_batch_does_not_clobber_the_first(self) -> None:
        page = self._open()
        self._set(page, "ok", _batches(_batch("B-001", seq=1)))
        self._watch(page, ["B-001"])
        page.wait_for_function("() => window.__calls.length >= 1", timeout=6000)
        self._watch(page, ["B-002"])
        self._set(page, "ok", _batches(_batch("B-001", seq=2),
                                       _batch("B-002", done=True, seq=2)))
        page.wait_for_timeout(6500)
        before = page.evaluate("window.__calls.length")
        self.assertGreaterEqual(before, 2, "并集里还有 B-001，轮询必须继续")
        self._set(page, "ok", _batches(_batch("B-001", done=True, seq=3),
                                       _batch("B-002", done=True, seq=3)))
        page.wait_for_timeout(6500)
        stable = page.evaluate("window.__calls.length")
        page.wait_for_timeout(1200)
        self.assertEqual(page.evaluate("window.__calls.length"), stable,
                         "两个批次都 done 后才收摊")


if __name__ == "__main__":
    unittest.main()