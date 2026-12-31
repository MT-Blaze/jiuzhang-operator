# -*- coding: utf-8 -*-
"""解析池并发档（1/2/4/8）：默认 1、非法值回退、云端/本地都认档、开关可退单槽。

钉住五件事：
1. 缺省 / 非数字 / 越界（含 16）一律回 1——改动前单槽行为不变；
2. 1/2/4/8 四档合法，原样生效；
3. 本地引擎（本地 OCR / YOLO / 本地 MinerU / 本地 VLM）默认也认请求档；
4. 本地并发安全开关关掉后，本地引擎退回单槽（排障/回滚口径）；
5. ``/api/ingest/files`` 把用户偏好回传，并当场设进解析池闸门。

隔离：``stage_ingest`` 全程打桩，不建批、不写库；TestC 只动进程内闸门，用完归 1。

运行：``.venv/Scripts/python.exe -m unittest tests.test_ingest_parallel_workers``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import asyncio
import threading
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest import mock

from app.core.ingest import parallel
from app.core.pending.batch import batches
from app.api import ingest as api_ingest


class NormalizeWorkersTest(unittest.TestCase):
    """纯函数：档位归一与本地闸。"""

    def test_01_default_is_one(self) -> None:
        for value in (None, "", "abc", "  ", [], {}, object()):
            self.assertEqual(parallel.normalize_workers(value), 1, repr(value))

    def test_02_allowed_values_pass(self) -> None:
        for value in (1, 2, 4, 8, "2", 4.0):
            self.assertEqual(parallel.normalize_workers(value), int(value), repr(value))

    def test_03_out_of_range_falls_back_one(self) -> None:
        for value in (0, -1, 3, 5, 6, 7, 16, 100, True, False):
            self.assertEqual(parallel.normalize_workers(value), 1, repr(value))

    def test_04_local_engine_accepts_workers(self) -> None:
        for workers in (1, 2, 4, 8):
            self.assertEqual(parallel.workers_for(workers, local=True), workers)
        # 开关关掉＝退回旧的单槽硬锁。
        parallel.set_local_concurrency(False)
        try:
            self.assertEqual(parallel.workers_for(8, local=True), 1)
            self.assertEqual(parallel.workers_for(4, local=True), 1)
            self.assertEqual(parallel.workers_for(8, local=False), 8)
        finally:
            parallel.set_local_concurrency(True)
        self.assertTrue(parallel.local_concurrency_enabled())


class PlanLocalTest(unittest.TestCase):
    """与 catalog 同口径：计划里任一步骤不在云端名单，就算本地。"""

    def test_01_empty_plan_is_local(self) -> None:
        self.assertTrue(parallel._plan_local([], parallel.CLOUD_RECOGNIZE_STEPS))
        self.assertTrue(parallel._plan_local(None, parallel.CLOUD_LAYOUT_STEPS))

    def test_02_cloud_only_plan_is_remote(self) -> None:
        self.assertFalse(parallel._plan_local(["ai", "mineru"],
                                              parallel.CLOUD_RECOGNIZE_STEPS))
        self.assertFalse(parallel._plan_local(["cloud"],
                                              parallel.CLOUD_LAYOUT_STEPS))

    def test_03_any_local_step_is_local(self) -> None:
        self.assertTrue(parallel._plan_local(["ai", "mineru_local"],
                                             parallel.CLOUD_RECOGNIZE_STEPS))
        self.assertTrue(parallel._plan_local(["python", "cloud"],
                                             parallel.CLOUD_LAYOUT_STEPS))

    def test_04_mineru_cloud_skips_load_guard(self) -> None:
        from app.core.ingest.recognize import router as recognize_router
        with mock.patch.object(recognize_router, "whole_binding",
                               return_value=object()):
            self.assertFalse(parallel.needs_load_guard("auto", "auto"))
            self.assertFalse(parallel.needs_load_guard("cloud_vision", "mineru"))
        with mock.patch.object(recognize_router, "whole_binding", return_value=None):
            with mock.patch.object(parallel, "engines_local", return_value=True):
                self.assertTrue(parallel.needs_load_guard("python", "mineru_local"))
                self.assertTrue(parallel.needs_load_guard("cloud_vision", "mineru_local"))
            with mock.patch.object(parallel, "engines_local", return_value=False):
                self.assertFalse(parallel.needs_load_guard("cloud_vision", "ai"))


class ParseGateTest(unittest.TestCase):
    """闸门：云端共享档位、本地独占位。"""

    def test_01_cloud_tasks_share_limit(self) -> None:
        gate = parallel.ParseGate(2)
        gate.acquire()
        gate.acquire()
        entered = threading.Event()

        def extra() -> None:
            gate.acquire()
            entered.set()
            gate.release()

        thread = threading.Thread(target=extra, daemon=True)
        thread.start()
        self.assertFalse(entered.wait(0.15), "两槽满后第三个必须排队")
        gate.release()
        self.assertTrue(entered.wait(2), "放出一槽后排队任务应立刻拿到")
        thread.join(timeout=2)
        gate.release()

    def test_02_local_task_is_exclusive(self) -> None:
        gate = parallel.ParseGate(8)
        gate.acquire(True)
        entered = threading.Event()

        def cloud() -> None:
            gate.acquire()
            entered.set()
            gate.release()

        thread = threading.Thread(target=cloud, daemon=True)
        thread.start()
        self.assertFalse(entered.wait(0.15), "本地独占期间云端任务必须让路")
        gate.release(True)
        self.assertTrue(entered.wait(2), "本地放闸后云端任务应继续")
        thread.join(timeout=2)

    def test_03_set_limit_wakes_queued_task(self) -> None:
        gate = parallel.ParseGate(1)
        gate.acquire()
        entered = threading.Event()

        def extra() -> None:
            gate.acquire()
            entered.set()
            gate.release()

        thread = threading.Thread(target=extra, daemon=True)
        thread.start()
        self.assertFalse(entered.wait(0.15), "单槽占用时第二个必须排队")
        gate.set_limit(2)
        self.assertTrue(entered.wait(2), "改档应立即对排队任务生效")
        thread.join(timeout=2)
        gate.release()

    def test_04_guard_busy_only_counts_guarded_tasks(self) -> None:
        gate = parallel.ParseGate(8)
        self.assertFalse(gate.guard_busy())
        gate.acquire(guard=False)
        self.assertTrue(gate.busy())
        self.assertFalse(gate.guard_busy(), "云端 MinerU 任务不计入负载保护")
        gate.acquire(guard=True)
        self.assertTrue(gate.guard_busy(), "本地重算任务计入负载保护")
        gate.release(guard=True)
        self.assertFalse(gate.guard_busy())
        gate.release(guard=False)
        self.assertFalse(gate.busy())


class QueuedHintTest(unittest.TestCase):
    """「已排队」徽标的判据：建批后、解析开工前，且不冒充手工草稿 / 陈年批次。"""

    @staticmethod
    def _now() -> str:
        return datetime.now().isoformat(timespec="seconds")

    def test_01_queued_when_route_empty_and_recent(self) -> None:
        self.assertTrue(batches._queued_hint({}, "卷子.pdf", 1, 1, self._now()))
        self.assertTrue(batches._queued_hint({}, "卷子.pdf", 0, 0, self._now()))

    def test_02_not_queued_once_started(self) -> None:
        self.assertFalse(batches._queued_hint(
            {"started_at": self._now()}, "卷子.pdf", 1, 1, self._now()))

    def test_03_manual_draft_without_source_not_queued(self) -> None:
        self.assertFalse(batches._queued_hint({}, "", 1, 1, self._now()))

    def test_04_stale_batch_not_queued(self) -> None:
        old = (datetime.now() - timedelta(hours=25)).isoformat(timespec="seconds")
        self.assertFalse(batches._queued_hint({}, "卷子.pdf", 1, 1, old))

    def test_05_finished_rows_without_route_not_queued(self) -> None:
        self.assertFalse(batches._queued_hint({}, "卷子.pdf", 0, 2, self._now()))


class IngestEndpointWorkersTest(unittest.TestCase):
    """端点：请求档 → 现算档 → 回传并设进闸门（全程不建批）。"""

    def tearDown(self) -> None:  # noqa: D401 - unittest 钩子
        api_ingest._JOB_GATE.set_limit(parallel.DEFAULT_WORKERS)
        api_ingest._WORKERS.set_requested(parallel.DEFAULT_WORKERS)
        parallel.set_local_concurrency(True)

    def _call(self, **overrides: Any) -> dict:
        payload = {
            "files": [{"name": "卷子.pdf",
                       "data_url": "data:application/pdf;base64,QUJD"}],
        }
        payload.update(overrides)
        staged = {"batch_id": "B-001", "batch_ids": ["B-001"],
                  "batches": [], "jobs": []}
        background = SimpleNamespace(add_task=lambda *args, **kwargs: None)
        with mock.patch.object(api_ingest.ingest, "stage_ingest",
                               return_value=staged):
            return asyncio.run(api_ingest.ingest_files(background, payload))

    def test_01_missing_workers_defaults_one(self) -> None:
        result = self._call(layout_engine="cloud_vision", recognize_engine="mineru")
        self.assertEqual(result["parse_workers"], 1)
        self.assertEqual(api_ingest._JOB_GATE._limit, 1)

    def test_02_invalid_workers_fall_back_one(self) -> None:
        result = self._call(layout_engine="cloud_vision", recognize_engine="mineru",
                            parse_workers=16)
        self.assertEqual(result["parse_workers"], 1)
        self.assertEqual(api_ingest._JOB_GATE._limit, 1)

    def test_03_cloud_engines_accept_allowed_workers(self) -> None:
        for workers in (1, 2, 4, 8):
            result = self._call(layout_engine="cloud_vision",
                                recognize_engine="mineru",
                                parse_workers=workers)
            self.assertEqual(result["parse_workers"], workers)
            self.assertEqual(api_ingest._JOB_GATE._limit, workers)

    def test_04_local_engines_accept_workers(self) -> None:
        for layout, recognize in (("python", "mineru_local"),
                                  ("cloud_vision", "mineru_local")):
            result = self._call(layout_engine=layout, recognize_engine=recognize,
                                parse_workers=8)
            self.assertEqual(result["parse_workers"], 8, (layout, recognize))
            self.assertEqual(result["parse_workers_effective"], 8, (layout, recognize))
            self.assertEqual(api_ingest._JOB_GATE._limit, 8, (layout, recognize))

    def test_06_stage_ingest_runs_off_the_event_loop(self) -> None:
        import threading

        seen: dict[str, int] = {}

        async def go() -> None:
            seen["loop"] = threading.get_ident()

            def fake_stage(*args: Any, **kwargs: Any) -> dict[str, Any]:
                seen["stage"] = threading.get_ident()
                return {"batch_id": "B-001", "batch_ids": ["B-001"],
                        "batches": [], "jobs": []}

            payload = {"files": [{"name": "卷子.pdf",
                                  "data_url": "data:application/pdf;base64,QUJD"}]}
            background = SimpleNamespace(add_task=lambda *args, **kwargs: None)
            with mock.patch.object(api_ingest.ingest, "stage_ingest",
                                   side_effect=fake_stage):
                await api_ingest.ingest_files(background, payload)

        asyncio.run(go())
        self.assertIn("stage", seen)
        self.assertNotEqual(seen["stage"], seen["loop"],
                            "stage_ingest 必须先交出事件循环，在线程池执行")

    def test_05_local_concurrency_switch_off_restores_single_slot(self) -> None:
        parallel.set_local_concurrency(False)
        try:
            result = self._call(layout_engine="python",
                                recognize_engine="mineru_local",
                                parse_workers=8)
            self.assertEqual(result["parse_workers"], 1)
            self.assertEqual(api_ingest._JOB_GATE._limit, 1)
        finally:
            parallel.set_local_concurrency(True)


if __name__ == "__main__":
    unittest.main()
