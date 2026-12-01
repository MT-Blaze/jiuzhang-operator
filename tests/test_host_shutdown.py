"""一键停服契约（2026-12-01）：写令牌闸、停服务顺序、环境总闸与前端按钮位置。

运行：``.venv/Scripts/python.exe -m unittest tests.test_host_shutdown``

环境里没有 httpx，``fastapi.testclient.TestClient`` 不可用；这里用进程内 ASGI
直驱（直接调用 app 的 ASGI 接口）完成 401/200 的 HTTP 层验证，不新增依赖。
"""

from __future__ import annotations

import asyncio
import os
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI

from app.api import host as host_api
from app.core.workspace.startup import host_shutdown

ROOT = Path(__file__).resolve().parents[1]
FAKE_TOKEN = "test-shutdown-token-20261201"


def _call_asgi(app: FastAPI, *, path: str, method: str = "POST", headers: dict | None = None) -> int:
    """进程内发一次 ASGI 请求，只取 HTTP 状态码。"""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "root_path": "",
        "headers": [(k.lower().encode("ascii"), v.encode("ascii")) for k, v in (headers or {}).items()],
        "client": ("127.0.0.1", 54321),
        "server": ("127.0.0.1", 80),
    }
    sent: list[dict] = []
    first = {"done": False}

    async def receive() -> dict:
        if first["done"]:
            return {"type": "http.disconnect"}
        first["done"] = True
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return next(m["status"] for m in sent if m["type"] == "http.response.start")


class HostShutdownApiTest(unittest.TestCase):
    """POST /api/host/shutdown：无令牌 401，有令牌 200。"""

    def setUp(self) -> None:
        self._saved = {
            key: os.environ.get(key)
            for key in ("JZO_LOCAL_TOKEN", "JZO_SHUTDOWN_DISABLED")
        }
        os.environ["JZO_LOCAL_TOKEN"] = FAKE_TOKEN
        os.environ.pop("JZO_SHUTDOWN_DISABLED", None)
        self.addCleanup(self._restore_env)
        self.schedule = mock.patch.object(
            host_api.host_shutdown, "schedule", return_value=True
        )
        self.schedule_mock = self.schedule.start()
        self.addCleanup(self.schedule.stop)

    def _restore_env(self) -> None:
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _app(self) -> FastAPI:
        app = FastAPI()
        app.state.backend_runtime = None
        app.include_router(host_api.router)
        return app

    def test_without_token_is_401(self) -> None:
        status = _call_asgi(self._app(), path="/api/host/shutdown")
        self.assertEqual(status, 401)
        self.schedule_mock.assert_not_called()

    def test_with_token_is_200(self) -> None:
        status = _call_asgi(
            self._app(),
            path="/api/host/shutdown",
            headers={"X-JZO-Token": FAKE_TOKEN},
        )
        self.assertEqual(status, 200)
        self.schedule_mock.assert_called_once()


class HostShutdownSequenceTest(unittest.TestCase):
    """停服顺序：先 stop_all，再退进程；runtime 为空直接退。"""

    def setUp(self) -> None:
        self._saved = os.environ.get("JZO_SHUTDOWN_DISABLED")
        os.environ.pop("JZO_SHUTDOWN_DISABLED", None)
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        if self._saved is None:
            os.environ.pop("JZO_SHUTDOWN_DISABLED", None)
        else:
            os.environ["JZO_SHUTDOWN_DISABLED"] = self._saved

    def test_schedule_stops_then_exits(self) -> None:
        events: list[str] = []

        class Runtime:
            async def stop_all(self) -> None:
                events.append("stop")

        async def run() -> bool:
            with mock.patch.object(
                host_shutdown, "_exit_process", side_effect=lambda: events.append("exit")
            ):
                scheduled = host_shutdown.schedule(Runtime(), delay=0)
                await asyncio.sleep(0.05)
                return scheduled

        self.assertTrue(asyncio.run(run()))
        self.assertEqual(events, ["stop", "exit"])

    def test_runtime_none_exits_without_stop(self) -> None:
        with mock.patch.object(host_shutdown, "_exit_process") as exit_mock:
            asyncio.run(host_shutdown.shutdown(None, delay=0))
        exit_mock.assert_called_once()

    def test_disabled_schedules_nothing(self) -> None:
        os.environ["JZO_SHUTDOWN_DISABLED"] = "1"
        with mock.patch.object(host_shutdown, "_exit_process") as exit_mock:
            self.assertFalse(host_shutdown.schedule(None, delay=0))
            asyncio.run(asyncio.sleep(0))
        exit_mock.assert_not_called()

    def test_disabled_accepts_common_truthy_spellings(self) -> None:
        for value in ("1", "true", "yes", "on", "TRUE"):
            os.environ["JZO_SHUTDOWN_DISABLED"] = value
            self.assertTrue(host_shutdown.disabled(), value)
        os.environ["JZO_SHUTDOWN_DISABLED"] = "0"
        self.assertFalse(host_shutdown.disabled())


class PowerButtonContractTest(unittest.TestCase):
    """左栏按钮位置与整块下架注释；JS/CSS 文案与端点。"""

    def test_workspace_html_places_power_between_capsule_and_gear(self) -> None:
        html = (ROOT / "static" / "workspace.html").read_text(encoding="utf-8")
        self.assertIn('id="wsPowerBtn"', html)
        self.assertIn("/static/css/ws_power.css?v=20261201", html)
        self.assertIn("/static/js/ws_power.js?v=20261201", html)
        self.assertIn("整块下架删掉本按钮", html)
        self.assertLess(html.index('id="wsWorkspaceBtn"'), html.index('id="wsPowerBtn"'))
        self.assertLess(html.index('id="wsPowerBtn"'), html.index('id="wsConsoleBtn"'))
        self.assertIn('aria-label="退出九章（停止服务）"', html)

    def test_js_and_css_carry_stop_flow(self) -> None:
        js = (ROOT / "static" / "js" / "ws_power.js").read_text(encoding="utf-8")
        self.assertIn("/api/settings", js)
        self.assertIn("/api/host/shutdown", js)
        self.assertIn("X-JZO-Token", js)
        self.assertIn("九章算子已停止", js)
        self.assertIn("start.bat", js)
        css = (ROOT / "static" / "css" / "ws_power.css").read_text(encoding="utf-8")
        self.assertIn(".ws-power-overlay", css)


if __name__ == "__main__":
    unittest.main()
