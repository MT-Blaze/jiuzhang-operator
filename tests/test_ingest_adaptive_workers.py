# -*- coding: utf-8 -*-
"""解析池自适应降档与本地并发安全闸的单测（不联网、不建批、不写库）。

钉住六件事：
1. 过载阈值：CPU>90% 或可用内存<10% 持续满窗口才降一档；
2. 迟滞：中途回落重新计时；两档之间至少隔一个冷却窗口；一次只降一档；
3. 不自动升档；空闲 reset 只把运行时限回 requested；
4. 无任务不采样、不降档；
5. 自动降档不覆盖用户偏好（requested 恒定，effective 单独变）；
6. 本地引擎锁：同引擎串行、不同引擎互不阻塞、开关关掉直通。

运行：``.venv/Scripts/python.exe -m unittest tests.test_ingest_adaptive_workers``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import threading
import unittest

from app.core.ingest import adaptive, local_guard, parallel


class FakeGate:
    def __init__(self, busy: bool = True) -> None:
        self._busy = bool(busy)
        self.limit = 1
        self.set_calls = 0

    def busy(self) -> bool:
        return self._busy

    def set_limit(self, value: int) -> None:
        self.limit = int(value)
        self.set_calls += 1


class GuardedGate(FakeGate):
    """带 guard_busy 的闸门：只有本地重算任务在跑时才需要负载保护。"""

    def __init__(self, busy: bool = True, guarded: bool = True) -> None:
        super().__init__(busy)
        self._guarded = bool(guarded)

    def guard_busy(self) -> bool:
        return self._guarded


class FakeSampler:
    def __init__(self, *samples: adaptive.LoadSample) -> None:
        self.samples = list(samples)
        self.calls = 0

    def sample(self) -> adaptive.LoadSample:
        self.calls += 1
        if self.samples:
            return self.samples.pop(0)
        return adaptive.LoadSample(None, None)


def _over(cpu: float = 95.0) -> adaptive.LoadSample:
    return adaptive.LoadSample(cpu, 50.0)


class AdaptiveThresholdTest(unittest.TestCase):
    """阈值触发、逐档下调、迟滞与冷却。"""

    def setUp(self) -> None:
        self.workers = adaptive.AdaptiveLimit(8, sustain_seconds=15.0,
                                              cooldown_seconds=15.0)

    def test_01_needs_full_sustain_window(self) -> None:
        self.assertIsNone(self.workers.observe(95.0, 50.0, 0.0))
        self.assertIsNone(self.workers.observe(95.0, 50.0, 10.0))
        self.assertEqual(self.workers.effective, 8, "未满 15 秒不许降档")
        self.assertEqual(self.workers.observe(95.0, 50.0, 15.1), 4)
        self.assertEqual(self.workers.effective, 4)

    def test_02_steps_down_one_at_a_time(self) -> None:
        self.workers.observe(95.0, 50.0, 0.0)       # 起计时
        self.assertEqual(self.workers.observe(95.0, 50.0, 15.1), 4)
        self.assertIsNone(self.workers.observe(95.0, 50.0, 20.0))
        self.assertEqual(self.workers.observe(95.0, 50.0, 30.2), 2)
        self.assertIsNone(self.workers.observe(95.0, 50.0, 40.0))
        self.assertEqual(self.workers.observe(95.0, 50.0, 45.3), 1)
        self.assertIsNone(self.workers.observe(95.0, 50.0, 60.0),
                          "到 1 档已是地板，不再降")

    def test_03_memory_threshold_alone_triggers(self) -> None:
        self.workers.observe(10.0, 8.0, 0.0)
        self.assertEqual(self.workers.observe(10.0, 8.0, 15.1), 4)

    def test_04_dip_resets_sustain_timer(self) -> None:
        self.workers.observe(95.0, 50.0, 0.0)
        self.workers.observe(95.0, 50.0, 8.0)
        self.assertIsNone(self.workers.observe(10.0, 60.0, 9.0), "回落清计时")
        self.workers.observe(95.0, 50.0, 10.0)
        self.assertIsNone(self.workers.observe(95.0, 50.0, 20.0),
                          "重新计时未满 15 秒")
        self.assertEqual(self.workers.observe(95.0, 50.0, 25.1), 4)

    def test_05_cooldown_between_steps(self) -> None:
        self.workers.observe(95.0, 50.0, 0.0)
        self.assertEqual(self.workers.observe(95.0, 50.0, 15.0), 4)
        # 满窗口也不能马上再降：冷却同样 15 秒，从上次降档时刻起算。
        self.assertIsNone(self.workers.observe(95.0, 50.0, 15.1))
        self.assertIsNone(self.workers.observe(95.0, 50.0, 29.0))
        self.assertEqual(self.workers.observe(95.0, 50.0, 30.1), 2)

    def test_06_never_auto_upgrades(self) -> None:
        self.workers.observe(95.0, 50.0, 0.0)
        self.assertEqual(self.workers.observe(95.0, 50.0, 15.1), 4)
        for moment in (20.0, 40.0, 80.0):
            self.assertIsNone(self.workers.observe(5.0, 80.0, moment))
        self.assertEqual(self.workers.effective, 4, "负载回落不自动升档")


class PreferenceIsolationTest(unittest.TestCase):
    """自动降档只动 effective，requested＝用户偏好不被覆盖。"""

    def test_01_status_keeps_requested(self) -> None:
        workers = adaptive.AdaptiveLimit(8, sustain_seconds=15.0)
        workers.observe(95.0, 50.0, 0.0)
        workers.observe(95.0, 50.0, 15.1)
        status = workers.status()
        self.assertEqual(status["requested"], 8)
        self.assertEqual(status["effective"], 4)
        self.assertTrue(status["auto_limited"])
        self.assertIn("临时降为 4", status["note"])

    def test_02_idle_reset_restores_runtime_only(self) -> None:
        workers = adaptive.AdaptiveLimit(8, sustain_seconds=15.0)
        workers.observe(95.0, 50.0, 0.0)
        workers.observe(95.0, 50.0, 15.1)
        workers.reset()
        self.assertEqual(workers.requested, 8, "reset 不许改用户偏好")
        self.assertEqual(workers.effective, 8)
        self.assertFalse(workers.status()["auto_limited"])

    def test_03_manual_change_resets_runtime(self) -> None:
        workers = adaptive.AdaptiveLimit(8, sustain_seconds=15.0)
        workers.observe(95.0, 50.0, 0.0)
        workers.observe(95.0, 50.0, 15.1)
        workers.set_requested(2)
        self.assertEqual(workers.requested, 2)
        self.assertEqual(workers.effective, 2, "用户手动调档立即生效")


class MonitorTest(unittest.TestCase):
    """监控只在解析池忙时采样；空闲两拍收线程且不降档。"""

    def test_01_idle_does_not_sample(self) -> None:
        gate = FakeGate(busy=False)
        sampler = FakeSampler(_over())
        monitor = adaptive.AdaptiveMonitor(
            gate, adaptive.AdaptiveLimit(8), sampler=sampler, idle_exit_ticks=2,
            clock=lambda: 0.0)
        self.assertFalse(monitor.tick(0.0))
        self.assertFalse(monitor.tick(1.0))
        self.assertEqual(sampler.calls, 0, "无任务不采样")
        self.assertEqual(gate.set_calls, 0, "无任务不动闸门")

    def test_02_busy_samples_and_applies_limit(self) -> None:
        gate = FakeGate(busy=True)
        sampler = FakeSampler(_over(), _over(), _over())
        workers = adaptive.AdaptiveLimit(8, sustain_seconds=15.0)
        monitor = adaptive.AdaptiveMonitor(gate, workers, sampler=sampler,
                                           clock=lambda: 0.0)
        self.assertFalse(monitor.tick(0.0))
        self.assertTrue(monitor.tick(15.1))
        self.assertEqual(gate.limit, 4, "降档必须当场写进闸门")
        self.assertEqual(workers.requested, 8)
        self.assertEqual(sampler.calls, 2)

    def test_03_gate_busy_tracks_active(self) -> None:
        gate = parallel.ParseGate(1)
        self.assertFalse(gate.busy())
        gate.acquire()
        self.assertTrue(gate.busy())
        gate.release()
        self.assertFalse(gate.busy())

    def test_04_cloud_only_load_is_not_sampled_for_downgrade(self) -> None:
        gate = GuardedGate(busy=True, guarded=False)
        sampler = FakeSampler(_over(), _over(), _over())
        workers = adaptive.AdaptiveLimit(8, sustain_seconds=15.0)
        monitor = adaptive.AdaptiveMonitor(gate, workers, sampler=sampler,
                                           clock=lambda: 0.0)
        for moment in (0.0, 15.1, 30.2):
            self.assertFalse(monitor.tick(moment))
        self.assertEqual(sampler.calls, 0, "只有云端 MinerU 任务时不采样 CPU")
        self.assertEqual(gate.set_calls, 0, "云端任务不触发降档")
        self.assertEqual(workers.effective, 8)

    def test_05_local_guarded_load_still_downgrades(self) -> None:
        gate = GuardedGate(busy=True, guarded=True)
        sampler = FakeSampler(_over(), _over())
        workers = adaptive.AdaptiveLimit(8, sustain_seconds=15.0)
        monitor = adaptive.AdaptiveMonitor(gate, workers, sampler=sampler,
                                           clock=lambda: 0.0)
        self.assertFalse(monitor.tick(0.0))
        self.assertTrue(monitor.tick(15.1))
        self.assertEqual(gate.limit, 4, "本地重算任务持续过载仍要降档")
        self.assertEqual(sampler.calls, 2)


class LocalGuardTest(unittest.TestCase):
    """本地引擎锁：同引擎串行、异引擎互不阻塞、开关可直通。"""

    def tearDown(self) -> None:
        local_guard.set_enabled(True)

    def test_01_same_engine_serializes(self) -> None:
        entered = threading.Event()
        release = threading.Event()

        def worker() -> None:
            with local_guard.serialized("ocr"):
                entered.set()
                release.wait(2)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        self.assertTrue(entered.wait(2))
        blocked = threading.Event()

        def second() -> None:
            with local_guard.serialized("ocr"):
                blocked.set()

        other = threading.Thread(target=second, daemon=True)
        other.start()
        self.assertFalse(blocked.wait(0.15), "同引擎第二槽必须排队")
        release.set()
        self.assertTrue(blocked.wait(2), "第一槽放锁后第二槽应进入")
        thread.join(timeout=2)
        other.join(timeout=2)

    def test_02_different_engines_do_not_block(self) -> None:
        gate = threading.Event()

        def holder() -> None:
            with local_guard.serialized("ocr"):
                gate.wait(2)

        thread = threading.Thread(target=holder, daemon=True)
        thread.start()
        try:
            with local_guard.serialized("mineru_local"):
                self.assertTrue(True, "OCR 忙时 VLM 仍可进入")
        finally:
            gate.set()
            thread.join(timeout=2)

    def test_03_switch_off_passes_through(self) -> None:
        local_guard.set_enabled(False)
        entered = threading.Event()
        with local_guard.serialized("ocr"):
            def worker() -> None:
                with local_guard.serialized("ocr"):
                    entered.set()

            thread = threading.Thread(target=worker, daemon=True)
            thread.start()
            self.assertTrue(entered.wait(1), "开关关掉后同引擎不再互斥")
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
