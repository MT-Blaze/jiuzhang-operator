"""后台解析实时进度判据（2026-11-30 卡 editor 2.27.7 / #54）。

钉住三条：
- 文字/Word 卷：直取播报、逐题落池播报（<20 题逐题报，≥20 题每 10%）、收口汇总
  （题数/用时/失败数）都进过程流水，seq 单调递增。
- 识别心跳：阶段/份数一变立即播、完成行必播；同阶段 5 秒内最多一条；
  有结构化 recognize_progress 时播「识别中 i/N，已用 X 秒」，没有则按 note 兜底。
- 普通流水形状不变：不带 kind/phase 两键。

运行：``.venv/Scripts/python.exe -m unittest tests.test_ingest_heartbeat``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import base64
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import config  # noqa: E402
from app.core.ingest import route as ingest_route  # noqa: E402
from app.core.ingest import service as ingest  # noqa: E402
from app.core.pending import service  # noqa: E402


def _data_url(text: str) -> str:
    return "data:text/markdown;base64," + base64.b64encode(
        text.encode("utf-8")).decode("ascii")


def _ten_questions_text() -> str:
    lines: list[str] = []
    for index in range(1, 11):
        lines.append(f"{index}. 求 $x+{index}={index * 2}$ 的解。")
        lines.append(f"答案：$x={index}$。")
    return "\n".join(lines)


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now

    def tick(self, seconds: float) -> None:
        self.now += seconds


class HeartbeatRelayTest(unittest.TestCase):
    """心跳节流：同阶段 5 秒一条，阶段/份数变化与完成立即播。"""

    def _relay(self) -> tuple[Any, _Clock, dict[str, Any]]:
        ledger = ingest_route.new_ledger()
        clock = _Clock()
        return ingest_route.heartbeat_relay(ledger, clock), clock, ledger

    def test_first_beat_throttles_same_phase(self) -> None:
        relay, clock, ledger = self._relay()
        snapshot = {"note": "正在识别",
                    "recognize_progress": {"phase": "mineru", "done": 1, "total": 10}}
        self.assertTrue(relay(snapshot))
        entry = ledger["progress"][-1]
        # P3：进度按「题」说人话，不再是「识别中 1/10」。
        self.assertEqual(entry["text"], "逐题识别：已回 1/10 题，已用 0 秒")
        self.assertEqual(entry["kind"], "heartbeat")
        self.assertEqual(entry["phase"], "mineru")
        clock.tick(2.0)
        self.assertFalse(relay(snapshot), "同阶段 5 秒内不许再记")
        self.assertEqual(len(ledger["progress"]), 1)
        clock.tick(3.5)
        self.assertTrue(relay(snapshot), "满 5 秒要再证明一次后台还活着")
        self.assertEqual(ledger["progress"][-1]["text"],
                         "逐题识别：已回 1/10 题，已用 6 秒")

    def test_count_and_phase_change_emit_immediately(self) -> None:
        relay, clock, ledger = self._relay()
        relay({"note": "识别", "recognize_progress":
               {"phase": "mineru", "done": 1, "total": 10}})
        clock.tick(0.2)
        self.assertTrue(relay({"note": "识别", "recognize_progress":
                               {"phase": "mineru", "done": 2, "total": 10}}))
        clock.tick(0.2)
        self.assertTrue(relay({"note": "识别", "recognize_progress":
                               {"phase": "vlm_local", "done": 0, "total": 5}}))
        phases = [row.get("phase") for row in ledger["progress"]]
        self.assertEqual(phases, ["mineru", "mineru", "vlm_local"])

    def test_completion_always_emits(self) -> None:
        relay, _clock, ledger = self._relay()
        relay({"note": "识别", "recognize_progress":
               {"phase": "mineru", "done": 9, "total": 10}})
        self.assertTrue(relay({"note": "识别", "recognize_progress":
                               {"phase": "mineru", "done": 10, "total": 10}}),
                        "完成行不受 5 秒节流")
        self.assertEqual(ledger["progress"][-1]["text"],
                         "逐题识别：已回 10/10 题，已用 0 秒")

    def test_note_fallback_without_structured_progress(self) -> None:
        relay, _clock, ledger = self._relay()
        self.assertTrue(relay({"note": "正在按页交本地 MinerU 整页识别（第 3 页）..."}))
        entry = ledger["progress"][-1]
        self.assertEqual(entry["kind"], "heartbeat")
        self.assertIn("#", entry["phase"], "无结构化进度时按 note 去数字归一阶段")
        self.assertTrue(entry["text"].startswith("识别中 正在按页交本地 MinerU"))

    def test_empty_note_ignored(self) -> None:
        relay, _clock, ledger = self._relay()
        self.assertFalse(relay({"note": "  "}))
        self.assertEqual(ledger["progress"], [])

    def test_stage_progress_speaks_pipeline_stage_elapsed_and_eta(self) -> None:
        relay, clock, ledger = self._relay()
        snapshot = {"note": "整卷等待", "recognize_progress": {
            "phase": "mineru_whole_wait", "pipeline": "PDF整卷→MinerU 云端",
            "stage": "wait", "stage_text": "云端解析中",
            "eta_text": "预计约 9 分钟，上限 15 分钟",
            "done": 0, "total": 19}}
        self.assertTrue(relay(snapshot))
        text = ledger["progress"][-1]["text"]
        self.assertIn("PDF整卷→MinerU 云端 · 云端解析中", text)
        self.assertIn("已回 0/19", text)
        self.assertIn("已用 0 秒", text)
        self.assertIn("预计约 9 分钟，上限 15 分钟", text)
        self.assertEqual(ledger["progress"][-1]["phase"], "mineru_whole_wait")
        clock.tick(252.0)
        self.assertTrue(relay(snapshot), "等待期同阶段满 5 秒再证明一次后台还活着")
        self.assertIn("已用 4 分 12 秒", ledger["progress"][-1]["text"])

    def test_stage_progress_without_total_omits_returned_count(self) -> None:
        relay, _clock, ledger = self._relay()
        self.assertTrue(relay({"note": "Word 上传", "recognize_progress": {
            "phase": "word_mineru_upload", "pipeline": "Word 整卷→MinerU 云端",
            "stage": "upload", "stage_text": "上传原文件",
            "eta_text": "预计 3–10 分钟，上限 15 分钟",
            "done": 0, "total": 0}}))
        text = ledger["progress"][-1]["text"]
        self.assertIn("Word 整卷→MinerU 云端 · 上传原文件（已用 0 秒；", text)
        self.assertNotIn("已回", text)
        self.assertIn("预计 3–10 分钟，上限 15 分钟", text)


class LandingStepTest(unittest.TestCase):
    def test_step_is_every_question_under_twenty(self) -> None:
        self.assertEqual(ingest._landing_step(1), 1)
        self.assertEqual(ingest._landing_step(19), 1)

    def test_step_is_ten_percent_from_twenty(self) -> None:
        self.assertEqual(ingest._landing_step(20), 2)
        self.assertEqual(ingest._landing_step(50), 5)
        self.assertEqual(ingest._landing_step(500), 50)


class TextPathBroadcastTest(unittest.IsolatedAsyncioTestCase):
    """十题文字卷：直取 → 拆出 10 道 → 落池 1..10 → 收口汇总是完整序列。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._saved_env = os.environ.get("JZO_DATA_DIR")
        self._saved_ws = config.settings.workspace_id
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        config.settings.workspace_id = None
        self.addCleanup(self._restore)
        # stage_ingest 的落池即扫会甩出 jzo-dedupe-warm，先收口再还原环境。
        self.addCleanup(self._settle_dedupe_threads)

    def _settle_dedupe_threads(self, timeout: float = 20.0) -> None:
        stragglers = [t for t in threading.enumerate()
                      if getattr(t, "name", "") == "jzo-dedupe-warm"]
        deadline = time.monotonic() + timeout
        for thread in stragglers:
            thread.join(max(0.1, deadline - time.monotonic()))
        alive = [thread.name for thread in stragglers if thread.is_alive()]
        if alive:
            self.fail(f"后台初查线程未在 {timeout} 秒内收口：{alive}")

    def _restore(self) -> None:
        if self._saved_env is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = self._saved_env
        config.settings.workspace_id = self._saved_ws
        self.tmp.cleanup()

    async def test_ten_question_text_path_broadcasts_every_step(self) -> None:
        staged = ingest.stage_ingest([{
            "name": "十题.md", "data_url": _data_url(_ten_questions_text())}])
        group = staged["jobs"][0]
        await ingest.run_ingest_jobs(group["batch_id"], group["jobs"])
        route = service.read_batch_route(group["batch_id"])
        rows = route.get("progress") or []
        texts = [str(row.get("text") or "") for row in rows]
        self.assertTrue(any("开始解析" in text for text in texts))
        self.assertTrue(any("直取" in text and "字" in text for text in texts),
                        "文字卷必须播直取字数")
        self.assertTrue(any("拆出 10 道题" in text for text in texts))
        for index in range(1, 11):
            self.assertIn(f"落池 {index}/10", texts, "少于 20 题逐题报落池")
        summary = [row for row in rows if "落池完成" in str(row.get("text") or "")]
        self.assertEqual(len(summary), 1, "收口只留一条汇总")
        self.assertEqual(summary[0]["level"], "ok")
        self.assertIn("10 题落池", summary[0]["text"])
        self.assertIn("用时", summary[0]["text"])
        self.assertIn("失败 0", summary[0]["text"])
        seqs = [int(row["seq"]) for row in rows]
        self.assertEqual(seqs, sorted(seqs), "seq 必须单调递增")
        self.assertTrue(route.get("done"), "文字直取完也要写完成旗标")
        self.assertEqual(route.get("phase"), "done")
        self.assertNotIn("failures", route, "成功批次不许挂失败痕")
        items = service.list_batch_questions(group["batch_id"])["items"]
        self.assertEqual(len(items), 10)
        self.assertTrue(all("kind" not in row for row in rows),
                        "普通流水形状不变，不挂心跳键")


if __name__ == "__main__":
    unittest.main()
