# -*- coding: utf-8 -*-
"""解析管线的四条硬判据（2026-12-08 数据事故的回归）。

钉住四件事：

- **P0 批次与文件必须对得上**：批次登记的原文件 sha256 与这次要解析的字节不一致时，
  整份作业拒收并记账，页图与题目一个都不许写进去（事故现场：B-004 登记衡水 21 页，
  实际跑进来的是大庆一中 3 页，10 道题落进了别人的批次）。
- **P1 占位题不留**：整卷切出题来以后，这一批所有「（正在解析：…）」占位行必须清掉，
  池子里恰好是切出来的题数；一题都没切出来时占位行留着当重试入口。
- **P2 三种 AI 调用日志分开**：版面探块 layout / 单题识别 ocr / 答案页 answer_page，
  三种标签互不相同，且都带页号或题号。
- **P3 进度说人话、心跳不挤阶段行**：整卷进度按「块／题」报，心跳最多占一条，
  环形缓冲满员时先丢最老的心跳。

运行：`.venv/Scripts/python.exe -m unittest tests.test_ingest_batch_binding`
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import base64
import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import config  # noqa: E402
from app.core.ai.platform import usage as ai_usage  # noqa: E402
from app.core.ingest import route as ingest_route  # noqa: E402
from app.core.ingest import service as ingest  # noqa: E402
from app.core.pending import service  # noqa: E402

PLACEHOLDER_HEAD = "（正在解析："


def _data_url(data: bytes) -> str:
    return "data:application/pdf;base64," + base64.b64encode(data).decode("ascii")


def _pages(count: int) -> list[dict[str, Any]]:
    return [
        {"name": f"pimg_page{index:04d}.png",
         "uri": f"/static/pending/pimg_page{index:04d}.png", "page": index}
        for index in range(1, count + 1)
    ]


class _IsolatedDataCase(unittest.TestCase):
    """每个用例一个独立数据目录：绝不碰本机 data/。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._saved_env = os.environ.get("JZO_DATA_DIR")
        self._saved_ws = config.settings.workspace_id
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        config.settings.workspace_id = None
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        if self._saved_env is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = self._saved_env
        config.settings.workspace_id = self._saved_ws
        self.tmp.cleanup()

    def stage(self, name: str, body: bytes) -> dict[str, Any]:
        staged = ingest.stage_ingest([{"name": name, "data_url": _data_url(body)}])
        return staged["batches"][0]

    def rows(self, batch_id: str) -> list[dict[str, Any]]:
        return service.list_batch_questions(batch_id).get("items") or []

    def stems(self, batch_id: str) -> list[str]:
        return [str((item.get("question") or {}).get("stem") or "")
                for item in self.rows(batch_id)]


class PlaceholderPurgeTest(_IsolatedDataCase):
    """P1：切出题来就撤占位椅子；一题没切出来就留着。"""

    def test_split_then_purge_leaves_exactly_ten_rows(self) -> None:
        batch_id = self.stage("衡水卷", b"%PDF-1.7 purge-a")["batch_id"]
        self.assertEqual(len(self.rows(batch_id)), 1, "PDF 批先落一条「正在解析」占位")
        service.save_draft(
            [{"question": {"type": "solution", "stem": "真题%d" % number,
                           "difficulty": "L2"}} for number in range(1, 11)],
            batch_id=batch_id, origin="ingest.auto_split")
        self.assertEqual(len(self.rows(batch_id)), 11, "占位题混在 10 道真题里（事故现场）")

        removed = ingest.prune_parse_placeholders(batch_id)

        self.assertEqual(removed, 1)
        self.assertEqual(len(self.rows(batch_id)), 10, "切完必须恰好 10 行")
        self.assertFalse([stem for stem in self.stems(batch_id) if PLACEHOLDER_HEAD in stem],
                         "池子里不许再出现「正在解析」字样")

    def test_staged_job_carries_fingerprint(self) -> None:
        body = b"%PDF-1.7 fingerprint"
        staged = ingest.stage_ingest([{"name": "衡水卷.pdf",
                                       "data_url": _data_url(body)}])
        job = staged["jobs"][0]["jobs"][0]
        self.assertEqual(job["source_sha256"], hashlib.sha256(body).hexdigest(),
                         "指纹必须随作业发下去，否则守卫形同虚设")

    def test_failed_split_keeps_the_placeholder(self) -> None:
        batch_id = self.stage("只有占位卷", b"%PDF-1.7 purge-b")["batch_id"]
        self.assertEqual(ingest.prune_parse_placeholders(batch_id), 0)
        self.assertEqual(len(self.rows(batch_id)), 1, "切题失败时占位题是重试入口，不许删")

    def test_scan_job_purges_placeholder_after_split(self) -> None:
        body = b"%PDF-1.7 purge-c"
        batch_id = self.stage("衡水卷", body)["batch_id"]

        def split(_name: str, _data: bytes, batch: str, _pages: Any,
                  _layout: Any, _ledger: Any, guard: Any = None) -> list[str]:
            service.save_draft(
                [{"question": {"type": "solution", "stem": "真题%d" % number,
                               "difficulty": "L2"}} for number in range(1, 11)],
                batch_id=batch, origin="ingest.auto_split")
            return []

        pages = _pages(1)
        with mock.patch.object(ingest.page_render, "build_pages",
                               return_value=(pages, [1], [])), \
                mock.patch.object(ingest.layout_router, "run_scan",
                                  new=mock.AsyncMock(return_value={"pages": {
                                      1: [{"no": 1, "x": 10.0, "y": 10.0,
                                           "w": 100.0, "h": 80.0}]}})), \
                mock.patch.object(ingest.whole_prefetch, "start", return_value=None), \
                mock.patch.object(ingest, "auto_split_pages", side_effect=split), \
                mock.patch.object(service, "set_batch_pages"), \
                mock.patch.object(ingest, "fill_scan_batch",
                                  new=mock.AsyncMock(return_value={"phase": "done"})):
            import asyncio
            asyncio.run(ingest.run_ingest_jobs(batch_id, [{
                "pending_id": "", "name": "衡水卷.pdf", "data": body,
                "page_only": True,
            }]))

        self.assertEqual(len(self.rows(batch_id)), 10, "整卷切完池子里恰 10 行")
        self.assertFalse([stem for stem in self.stems(batch_id) if PLACEHOLDER_HEAD in stem])


class JobSourceBindingTest(_IsolatedDataCase):
    """P0：批次登记的原文件与本次字节不一致 → 整份拒收，一个字节都不写。"""

    def test_mismatched_file_is_refused_before_writing(self) -> None:
        body = b"%PDF-1.7 hengshui-21-pages"
        batch_id = self.stage("衡水卷.pdf", body)["batch_id"]
        before = self.rows(batch_id)
        with mock.patch.object(ingest.page_render, "build_pages") as build, \
                mock.patch.object(ingest, "auto_split_pages") as auto_split:
            import asyncio
            asyncio.run(ingest.run_ingest_jobs(batch_id, [{
                "pending_id": "", "name": "大庆一中2023届高一年级上学期期中试卷.pdf",
                "data": b"%PDF-1.7 daqing-3-pages", "page_only": True,
                # 作业带着自己的指纹：这批的账是衡水卷，字节是大庆一中 → 拒收。
                "source_sha256": hashlib.sha256(body).hexdigest(),
            }]))
        build.assert_not_called()
        auto_split.assert_not_called()
        self.assertEqual(len(self.rows(batch_id)), len(before), "拒收时不许落任何题")
        route = service.list_batch_questions(batch_id).get("route") or {}
        reasons = " ".join(str(entry.get("reason") or "")
                           for entry in (route.get("failures") or []))
        self.assertIn("批次原文件与本次解析文件不一致", reasons)
        self.assertIn("大庆一中", reasons)
        self.assertEqual(route.get("phase"), "done", "拒收也要收口，不能让卡片一直转")

    def test_matching_file_goes_through(self) -> None:
        body = b"%PDF-1.7 same-file"
        batch_id = self.stage("衡水卷.pdf", body)["batch_id"]
        with mock.patch.object(ingest.page_render, "build_pages",
                               return_value=([], [], [])) as build, \
                mock.patch.object(ingest.page_render, "pdf_text_health",
                                  return_value={}):
            import asyncio
            asyncio.run(ingest.run_ingest_jobs(batch_id, [{
                "pending_id": "", "name": "衡水卷.pdf", "data": body,
                "page_only": True, "source_sha256": hashlib.sha256(body).hexdigest(),
            }]))
        build.assert_called_once()

    def test_guard_message_names_both_files(self) -> None:
        body = b"%PDF-1.7 guard-msg"
        batch_id = self.stage("衡水卷.pdf", body)["batch_id"]
        digest = hashlib.sha256(body).hexdigest()
        self.assertEqual(ingest.job_source_problem(batch_id, "衡水卷.pdf", body,
                                                   digest), "")
        message = ingest.job_source_problem(batch_id, "别的卷.pdf",
                                            b"%PDF-1.7 other", digest)
        # 卡片标题是「去后缀的卷名」（原文件名底档在 meta.source_name），这里照实断言。
        self.assertIn("衡水卷", message)
        self.assertIn("别的卷.pdf", message)
        self.assertIn("sha256", message)

    def test_batch_without_fingerprint_is_not_blocked(self) -> None:
        """老批次没有 source_sha256：不拦（没有账就不能拿账本诬人）。"""
        saved = service.save_draft(
            [{"question": {"type": "solution", "stem": "手工题", "difficulty": "L2"}}],
            origin="manual")
        self.assertEqual(ingest.job_source_problem(saved["batch_id"], "任意.pdf", b"%PDF"), "")


class LogLabelTest(unittest.TestCase):
    """P2：三种 AI 调用各有各的标签，且都带页号/题号。"""

    def line(self, task: str, spot: str) -> str:
        return ai_usage.format_line(task, "DeepSeek-V4.1-Flash",
                                    {"prompt_tokens": 1182, "completion_tokens": 47},
                                    elapsed_ms=5900, max_tokens=2000,
                                    finish_reason="stop", spot=spot)

    def test_three_tasks_are_distinct(self) -> None:
        labels = {ai_usage.TASK_LABELS[key] for key in ("layout", "ocr", "answer_page")}
        self.assertEqual(len(labels), 3, "三种解析调用不许共用一个标签")
        self.assertEqual(ai_usage.TASK_LABELS["layout"], "版面探块")
        self.assertEqual(ai_usage.TASK_LABELS["ocr"], "单题识别")
        self.assertEqual(ai_usage.TASK_LABELS["answer_page"], "答案页")

    def test_layout_line_carries_page_no(self) -> None:
        self.assertTrue(self.line("layout", "第 3 页")
                        .startswith("[AI] 版面探块 · 第 3 页 · DeepSeek-V4.1-Flash · "))

    def test_question_line_carries_question_no(self) -> None:
        self.assertTrue(self.line("ocr", "第 5 题")
                        .startswith("[AI] 单题识别 · 第 5 题 · DeepSeek-V4.1-Flash · "))

    def test_answer_page_line_carries_page_no(self) -> None:
        self.assertTrue(self.line("answer_page", "第 7 页")
                        .startswith("[AI] 答案页 · 第 7 页 · DeepSeek-V4.1-Flash · "))

    def test_no_spot_keeps_old_shape(self) -> None:
        text = self.line("ocr", "")
        self.assertTrue(text.startswith("[AI] 单题识别 · DeepSeek-V4.1-Flash · "))


class HumanProgressTest(unittest.TestCase):
    """P3：进度按块/题说人话，心跳不挤掉阶段行。"""

    def relay_text(self, snapshot: dict[str, Any]) -> str:
        ledger = ingest_route.new_ledger()
        relay = ingest_route.heartbeat_relay(ledger)
        self.assertTrue(relay(snapshot))
        return str(ledger["progress"][-1]["text"])

    def test_whole_paper_beat_speaks_blocks_and_questions(self) -> None:
        text = self.relay_text({
            "note": "整卷 Markdown 回填中：0/22 题",
            "recognize_progress": {
                "phase": "mineru_whole", "done": 0, "total": 22,
                "counts": {"blocks": 22, "local": 11, "answer": 12},
            },
        })
        self.assertIn("整卷解析：22 块", text)
        self.assertIn("含答案页编号 12", text)
        self.assertIn("本地已切 11 题", text)
        self.assertNotIn("识别中 0/22", text)

    def test_per_question_beat_counts_questions(self) -> None:
        text = self.relay_text({
            "note": "逐题回填中",
            "recognize_progress": {"phase": "mineru", "done": 3, "total": 10},
        })
        self.assertIn("逐题识别：已回 3/10 题", text)

    def test_heartbeat_never_evicts_stage_lines(self) -> None:
        ledger = ingest_route.new_ledger()
        for index in range(ingest_route.PROGRESS_LIMIT):
            ingest_route.ledger_progress(ledger, "阶段行 %d" % index, phase="s%d" % index)
        for index in range(ingest_route.PROGRESS_LIMIT):
            ingest_route.ledger_progress(ledger, "心跳 %d" % index, kind="heartbeat",
                                         phase="beat")
        rows = ledger["progress"]
        self.assertLessEqual(len(rows), ingest_route.PROGRESS_LIMIT)
        beats = [row for row in rows if row.get("kind") == "heartbeat"]
        self.assertEqual(len(beats), 1, "心跳最多占一格，不许把缓冲吃满")
        self.assertEqual(ledger["heartbeat"]["text"], beats[0]["text"],
                         "最新一拍另存一格，复盘不必翻 40 行")
        stage_rows = [row for row in rows if row.get("kind") != "heartbeat"]
        self.assertEqual(len(stage_rows), ingest_route.PROGRESS_LIMIT - 1)


if __name__ == "__main__":
    unittest.main()
