# -*- coding: utf-8 -*-
"""本地 VLM 死实例粘性修复（#VLM-STICKY）：fake urllib/子进程，绝不起真 llama-server。

覆盖：mtmd-500 响应体细节与判据／停旧重起后同题只重试一次／二次失败如实报／
非 mtmd 的 400 与超时不重起／连接被拒重起／批内重起预算封顶后剩余题显性失败／
formula 单块路径同样只重试一次／invalidate 持锁停旧＋座不符拒杀。
运行：``.venv/Scripts/python.exe -m unittest tests.test_vlm_sticky``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import io
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from app.core.ingest.recognize import formula, vlm_local
from app.core.ingest.recognize import vlm_service as service

MTMD_BODY = b'{"error":{"code":500,"message":"failed to decode mtmd chunk"}}'
ENDPOINT = {"base_url": "http://127.0.0.1:43210", "token": "tok",
            "seat": "intern", "seat_label": "书生 InternVL3-2B"}


def _http_error(code: int, body: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://x", code, "err", {}, io.BytesIO(body))


class FakeProc:
    def __init__(self, pid: int = 5321, exit_code: int | None = None) -> None:
        self.pid = pid
        self._exit = exit_code

    def poll(self) -> int | None:
        return self._exit

    def wait(self, timeout: float | None = None) -> int:
        return self._exit or 0

    def terminate(self) -> None:
        pass

    def kill(self) -> None:
        pass


class ChatErrorDetailTest(unittest.TestCase):
    def test_mtmd_500_keeps_body_fragment_and_kind(self) -> None:
        with mock.patch.object(vlm_local.urllib.request, "urlopen",
                               side_effect=_http_error(500, MTMD_BODY)):
            outcome = vlm_local._chat(b"png", "p", ENDPOINT)
        self.assertFalse(outcome["ok"])
        self.assertEqual(outcome["fail_kind"], "mtmd")
        self.assertIn("HTTP 500", outcome["detail"])
        self.assertIn("mtmd chunk", outcome["detail"])

    def test_non_mtmd_400_is_plain_http_failure(self) -> None:
        body = b'{"error":{"code":400,"message":"bad request"}}'
        with mock.patch.object(vlm_local.urllib.request, "urlopen",
                               side_effect=_http_error(400, body)):
            outcome = vlm_local._chat(b"png", "p", ENDPOINT)
        self.assertEqual(outcome["fail_kind"], "http")
        self.assertIn("HTTP 400", outcome["detail"])
        self.assertIn("bad request", outcome["detail"])

    def test_non_mtmd_500_is_not_mtmd_kind(self) -> None:
        with mock.patch.object(vlm_local.urllib.request, "urlopen",
                               side_effect=_http_error(500, b'{"error":"boom"}')):
            outcome = vlm_local._chat(b"png", "p", ENDPOINT)
        self.assertEqual(outcome["fail_kind"], "http")

    def test_500_with_image_text_is_mtmd_kind(self) -> None:
        body = b'{"error":{"code":500,"message":"Failed to process image"}}'
        with mock.patch.object(vlm_local.urllib.request, "urlopen",
                               side_effect=_http_error(500, body)):
            outcome = vlm_local._chat(b"png", "p", ENDPOINT)
        self.assertEqual(outcome["fail_kind"], "mtmd")

    def test_400_image_load_text_is_not_restartable(self) -> None:
        body = b'{"error":{"code":400,"message":"Failed to load image or audio file"}}'
        with mock.patch.object(vlm_local.urllib.request, "urlopen",
                               side_effect=_http_error(400, body)):
            outcome = vlm_local._chat(b"png", "p", ENDPOINT)
        self.assertEqual(outcome["fail_kind"], "http")
        self.assertFalse(vlm_local.is_restartable(outcome))

    def test_connection_refused_is_restartable(self) -> None:
        error = urllib.error.URLError(ConnectionRefusedError(10061, "refused"))
        with mock.patch.object(vlm_local.urllib.request, "urlopen",
                               side_effect=error):
            outcome = vlm_local._chat(b"png", "p", ENDPOINT)
        self.assertEqual(outcome["fail_kind"], "conn")
        self.assertTrue(vlm_local.is_restartable(outcome))

    def test_timeout_is_not_restartable(self) -> None:
        with mock.patch.object(vlm_local.urllib.request, "urlopen",
                               side_effect=TimeoutError("timed out")):
            outcome = vlm_local._chat(b"png", "p", ENDPOINT)
        self.assertEqual(outcome["fail_kind"], "timeout")
        self.assertFalse(vlm_local.is_restartable(outcome))
        with mock.patch.object(vlm_local.urllib.request, "urlopen",
                               side_effect=urllib.error.URLError(TimeoutError())):
            self.assertEqual(vlm_local._chat(b"png", "p", ENDPOINT)["fail_kind"],
                             "timeout")

    def test_is_mtmd_failure_pins_status_and_marker(self) -> None:
        self.assertTrue(vlm_local.is_mtmd_failure(500, '{"error":"mtmd boom"}'))
        self.assertFalse(vlm_local.is_mtmd_failure(400, '{"error":"mtmd boom"}'))
        self.assertFalse(vlm_local.is_mtmd_failure(500, '{"error":"oom"}'))


class RecoveringTest(unittest.TestCase):
    MTMD_FAIL = {"ok": False, "fail_kind": "mtmd", "detail": "HTTP 500 mtmd"}
    NEW_ENDPOINT = {"ok": True, "base_url": "http://127.0.0.1:43211",
                    "token": "tok2", "seat": "intern",
                    "seat_label": "书生 InternVL3-2B"}

    def test_mtmd_500_restarts_and_retries_once(self) -> None:
        good = {"ok": True, "question": {"stem": "x=1"}}
        with mock.patch.object(vlm_local, "recognize_image",
                               side_effect=[self.MTMD_FAIL, good]) as recognize, \
                mock.patch.object(vlm_local, "_restart_endpoint",
                                  return_value=self.NEW_ENDPOINT) as restart:
            outcome = vlm_local.recognize_image_recovering(b"png", ENDPOINT)
        self.assertTrue(outcome["ok"])
        self.assertTrue(outcome["restarted"])
        self.assertEqual(outcome["endpoint"]["base_url"],
                         "http://127.0.0.1:43211")
        self.assertEqual(recognize.call_count, 2)
        restart.assert_called_once_with("intern")
        self.assertEqual(recognize.call_args.args[1], self.NEW_ENDPOINT)

    def test_mtmd_second_failure_is_honest_no_more_retries(self) -> None:
        with mock.patch.object(vlm_local, "recognize_image",
                               side_effect=[self.MTMD_FAIL, dict(self.MTMD_FAIL)]) as recognize, \
                mock.patch.object(vlm_local, "_restart_endpoint",
                                  return_value=self.NEW_ENDPOINT):
            outcome = vlm_local.recognize_image_recovering(b"png", ENDPOINT)
        self.assertFalse(outcome["ok"])
        self.assertIn("只重试一次", outcome["detail"])
        self.assertEqual(recognize.call_count, 2)

    def test_restart_failure_is_explicit(self) -> None:
        with mock.patch.object(vlm_local, "recognize_image",
                               return_value=dict(self.MTMD_FAIL)), \
                mock.patch.object(vlm_local, "_restart_endpoint",
                                  return_value={"ok": False, "detail": "起不来"}):
            outcome = vlm_local.recognize_image_recovering(b"png", ENDPOINT)
        self.assertFalse(outcome["ok"])
        self.assertEqual(outcome["fail_kind"], "restart_failed")
        self.assertIn("起不来", outcome["detail"])

    def test_non_mtmd_400_does_not_restart(self) -> None:
        failure = {"ok": False, "fail_kind": "http", "detail": "HTTP 400 bad"}
        with mock.patch.object(vlm_local, "recognize_image",
                               return_value=failure) as recognize, \
                mock.patch.object(vlm_local, "_restart_endpoint") as restart:
            outcome = vlm_local.recognize_image_recovering(b"png", ENDPOINT)
        self.assertFalse(outcome["ok"])
        self.assertEqual(recognize.call_count, 1)
        restart.assert_not_called()

    def test_timeout_does_not_restart(self) -> None:
        failure = {"ok": False, "fail_kind": "timeout", "detail": "超时"}
        with mock.patch.object(vlm_local, "recognize_image",
                               return_value=failure), \
                mock.patch.object(vlm_local, "_restart_endpoint") as restart:
            outcome = vlm_local.recognize_image_recovering(b"png", ENDPOINT)
        self.assertEqual(outcome["fail_kind"], "timeout")
        restart.assert_not_called()

    def test_conn_refused_restarts(self) -> None:
        good = {"ok": True, "question": {"stem": "x=1"}}
        failure = {"ok": False, "fail_kind": "conn", "detail": "refused"}
        with mock.patch.object(vlm_local, "recognize_image",
                               side_effect=[failure, good]), \
                mock.patch.object(vlm_local, "_restart_endpoint",
                                  return_value=self.NEW_ENDPOINT) as restart:
            outcome = vlm_local.recognize_image_recovering(b"png", ENDPOINT)
        self.assertTrue(outcome["ok"])
        restart.assert_called_once_with("intern")

    def test_unknown_seat_never_restarts(self) -> None:
        failure = {"ok": False, "fail_kind": "mtmd", "detail": "HTTP 500 mtmd"}
        with mock.patch.object(vlm_local, "recognize_image",
                               return_value=failure), \
                mock.patch.object(vlm_local, "_restart_endpoint") as restart:
            outcome = vlm_local.recognize_image_recovering(
                b"png", {"base_url": "http://127.0.0.1:1", "token": "t"})
        self.assertIn("座位未知", outcome["detail"])
        restart.assert_not_called()

    def test_fixed_budget_none_allows_exactly_one_restart(self) -> None:
        with mock.patch.object(vlm_local, "recognize_image",
                               return_value=dict(self.MTMD_FAIL)), \
                mock.patch.object(vlm_local, "_restart_endpoint",
                                  return_value=self.NEW_ENDPOINT) as restart:
            vlm_local.recognize_image_recovering(b"png", ENDPOINT)
        self.assertEqual(restart.call_count, 1)


def _item(pid: str) -> dict:
    return {"id": pid, "page_no": 1,
            "question": {"type": "solution", "stem": "旧题干",
                         "source": {"question_no": "1"},
                         "images": [{"id": "img", "role": "stem",
                                     "uri": "/static/pending/" + pid + ".png"}]},
            "assets": [{"name": pid + ".png"}]}


class RunBudgetTest(unittest.IsolatedAsyncioTestCase):
    MTMD_FAIL = {"ok": False, "fail_kind": "mtmd", "detail": "HTTP 500 mtmd"}
    NEW_ENDPOINT = {"ok": True, "base_url": "http://127.0.0.1:43211",
                    "token": "tok2", "seat": "intern"}

    async def test_budget_exhaustion_fails_remaining_explicitly(self) -> None:
        items = [_item("p_%d" % n) for n in range(5)]
        with mock.patch.object(vlm_local.recognize_shared, "item_image_bytes",
                               return_value=b"png"), \
                mock.patch.object(vlm_local, "recognize_image",
                                  return_value=dict(self.MTMD_FAIL)) as recognize, \
                mock.patch.object(vlm_local, "_restart_endpoint",
                                  return_value=self.NEW_ENDPOINT) as restart, \
                mock.patch.object(vlm_local.recognize_shared, "save_back") as save_back:
            route: dict = {}
            result = await vlm_local.run(
                "B-001", items, list(range(5)), ENDPOINT, route)
        self.assertFalse(result["ok"])
        self.assertEqual(result["filled_indexes"], [])
        self.assertEqual(restart.call_count, vlm_local.RESTART_BUDGET_PER_RUN)
        self.assertEqual(recognize.call_count, vlm_local.RESTART_BUDGET_PER_RUN * 2)
        save_back.assert_not_called()
        self.assertIn("预算已用完", route["note"])

    async def test_successful_restart_endpoint_is_used_for_remaining_items(self) -> None:
        items = [_item("p_1"), _item("p_2")]
        good = {"ok": True, "question": {
            "type": "solution", "stem": "求 $x=1$", "options": [],
            "answer": "x=1", "solution": "", "question_no": "1", "difficulty": "L2"}}
        with mock.patch.object(vlm_local.recognize_shared, "item_image_bytes",
                               return_value=b"png"), \
                mock.patch.object(vlm_local, "recognize_image",
                                  side_effect=[dict(self.MTMD_FAIL), good, good]) as recognize, \
                mock.patch.object(vlm_local, "_restart_endpoint",
                                  return_value=self.NEW_ENDPOINT), \
                mock.patch.object(vlm_local.recognize_shared, "save_back",
                                  return_value=True):
            result = await vlm_local.run(
                "B-001", items, [0, 1], ENDPOINT, {})
        self.assertTrue(result["ok"])
        self.assertEqual(result["filled_indexes"], [0, 1])
        self.assertEqual(recognize.call_count, 3)
        self.assertEqual(recognize.call_args_list[2].args[1], self.NEW_ENDPOINT)


class ServiceInvalidateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        for name in ("_PROC", "_PORT", "_TOKEN", "_SEAT", "_LOG_HANDLE",
                     "_LAST_USED", "_WATCHDOG"):
            self.addCleanup(setattr, service, name, getattr(service, name))
        self.addCleanup(self._close_log)
        service._PROC = None
        service._PORT = 0
        service._TOKEN = ""
        service._SEAT = ""
        service._LOG_HANDLE = None
        service._LAST_USED = 0.0
        service._WATCHDOG = None
        for target, kwargs in (
                (mock.patch.object(service, "_start_watchdog"), {}),
                (mock.patch.object(service.vlm_setup, "engine_dir",
                                   return_value=self.root), {}),
                (mock.patch.object(service.vlm_weights, "engine_dir",
                                   return_value=self.root), {}),
                (mock.patch.object(service, "_free_port",
                                   return_value=43210), {}),
                (mock.patch.object(service, "_port_open",
                                   return_value=False), {}),
                (mock.patch.object(service.time, "sleep"), {}),
                (mock.patch.object(service.subprocess, "run"), {}),
                (mock.patch.object(service.vlm_setup, "gpu_ready",
                                   return_value=True), {})):
            patcher = target
            patcher.start()
            self.addCleanup(patcher.stop)
        self.kill_run = service.subprocess.run

    def _close_log(self) -> None:
        if service._LOG_HANDLE is not None:
            service._LOG_HANDLE.close()
            service._LOG_HANDLE = None

    def _materialize(self, seat: str = "intern") -> None:
        bin_dir = self.root / "llama-bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        (bin_dir / service.vlm_setup._server_name()).write_bytes(b"stub")
        (bin_dir / "ggml.dll").write_bytes(b"stub")
        (bin_dir / "ggml-vulkan.dll").write_bytes(b"stub")
        for path in service.vlm_setup.model_paths(seat):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"stub-gguf")

    def test_invalidate_idle_is_honest(self) -> None:
        result = service.invalidate("intern")
        self.assertTrue(result["ok"])
        self.assertFalse(result["stopped"])
        self.kill_run.assert_not_called()

    def test_invalidate_seat_mismatch_refuses_to_kill(self) -> None:
        self._materialize()
        with mock.patch.object(service.subprocess, "Popen",
                               return_value=FakeProc(pid=888)), \
                mock.patch.object(service, "_health_ok", return_value=True):
            service.start("intern")
        result = service.invalidate("qwen")
        self.assertFalse(result["ok"])
        self.assertFalse(result["stopped"])
        self.assertIn("拒绝误杀", result["detail"])
        self.assertIsNotNone(service._PROC)
        self.kill_run.assert_not_called()

    def test_invalidate_kills_tree_and_allows_new_port(self) -> None:
        self._materialize()
        with mock.patch.object(service.subprocess, "Popen",
                               return_value=FakeProc(pid=888)), \
                mock.patch.object(service, "_health_ok", return_value=True):
            first = service.start("intern")
        result = service.invalidate("intern")
        self.assertTrue(result["ok"])
        self.assertTrue(result["stopped"])
        self.assertEqual(result["port"], 43210)
        self.assertEqual(self.kill_run.call_args.args[0],
                         ["taskkill", "/PID", "888", "/T", "/F"])
        self.assertIsNone(service._PROC)
        self.assertEqual(service.active_seat(), "")
        with mock.patch.object(service.subprocess, "Popen",
                               return_value=FakeProc(pid=889)), \
                mock.patch.object(service, "_health_ok", return_value=True):
            second = service.start("intern")
        self.assertTrue(second["ok"])
        self.assertNotEqual(first["token"], second["token"])
        self.assertEqual(service._PROC.pid, 889)


class FormulaSingleBlockTest(unittest.IsolatedAsyncioTestCase):
    READY = {"ok": True, "base_url": "http://127.0.0.1:43210", "token": "tok",
             "seat": "intern", "seat_label": "书生 InternVL3-2B"}
    NEW = {"ok": True, "base_url": "http://127.0.0.1:43211", "token": "tok2",
           "seat": "intern"}
    MTMD_FAIL = {"ok": False, "fail_kind": "mtmd", "detail": "HTTP 500 mtmd"}

    async def test_formula_block_restarts_and_retries_once(self) -> None:
        with mock.patch.object(formula.vlm_service, "ensure_ready",
                               return_value=self.READY), \
                mock.patch.object(formula.vlm_local, "recognize_image",
                                  side_effect=[dict(self.MTMD_FAIL),
                                               {"ok": True, "latex": "x^3"}]) as recognize, \
                mock.patch.object(formula.vlm_local, "_restart_endpoint",
                                  return_value=self.NEW) as restart:
            outcome = await formula.dispatch({"plan_recognize": ["vlm_local"]},
                                             b"png", _item("p_1"))
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["latex"], "x^3")
        self.assertEqual(recognize.call_count, 2)
        self.assertEqual(recognize.call_args.kwargs["kind"], "formula")
        restart.assert_called_once_with("intern")

    async def test_formula_block_still_failing_is_honest(self) -> None:
        with mock.patch.object(formula.vlm_service, "ensure_ready",
                               return_value=self.READY), \
                mock.patch.object(formula.vlm_local, "recognize_image",
                                  return_value=dict(self.MTMD_FAIL)) as recognize, \
                mock.patch.object(formula.vlm_local, "_restart_endpoint",
                                  return_value=self.NEW):
            outcome = await formula.dispatch({"plan_recognize": ["vlm_local"]},
                                             b"png", _item("p_1"))
        self.assertFalse(outcome["ok"])
        self.assertIn("只重试一次", outcome["detail"])
        self.assertEqual(recognize.call_count, 2)


if __name__ == "__main__":
    unittest.main()
