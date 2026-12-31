# -*- coding: utf-8 -*-
"""拖入文件无数量上限 + 解析断点续跑（2026-12-29）。

钉住四件事：
1. 三处 20 个上限已移除（宿主中继、宿主 intake、插件后端）；后端接受 >20 个文件；
2. 解析作业不再把原文件字节放内存：建批后作业只带批次标识，解析时从
   ``pending_sources`` 原文件副本读取；
3. 每批解析状态持久化在 ``parse_jobs``（v17），启动恢复按语义处理：
   queued 重新入队、running 复位从头重跑并清理半成品、done/failed 不动；
4. 恢复幂等，且重新入队走既有 ``_JOB_GATE`` / ``_JOB_POOL`` 并发闸门。

全程只读写临时数据目录；解析在测试里打桩，不触发真实 VLM / AI。
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import asyncio
import base64
import importlib
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import config  # noqa: E402
from jzo_plugin_sdk.config import settings as sdk_settings  # noqa: E402
from app.api import ingest as api_ingest  # noqa: E402
from app.core.ingest import service as ingest  # noqa: E402
from app.core.pending import service as pending  # noqa: E402
from app.core.pending import db as pending_db  # noqa: E402
from app.core.pending.batch import parse_jobs  # noqa: E402
from app.core.pending.assets import backup_paths  # noqa: E402

PLUGIN_DIR = editor_v2_support.plugin_dir()
OPERATOR_ROOT = ROOT


def _data_url(data: bytes) -> str:
    return "data:application/octet-stream;base64," + base64.b64encode(data).decode("ascii")


def _doc(stem: str) -> dict[str, Any]:
    """一道合契约的解答题；只换题干就能当落池料。"""
    return {
        "type": "solution",
        "stem_key": "s_" + ("%032x" % abs(hash(stem))),
        "prompt": "",
        "stem": stem,
        "difficulty": "L2",
        "solution": "由题意可得结论。",
    }


class _IsolatedDataCase(unittest.TestCase):
    """每个用例一份独立数据目录：绝不碰本机 data/。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._saved_env = os.environ.get("JZO_DATA_DIR")
        self._saved_ws = config.settings.workspace_id
        self._saved_plugin_workspace = sdk_settings._workspace
        self._saved_plugin_root = sdk_settings._root
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        config.settings.workspace_id = None
        sdk_settings.bind(Path(self.tmp.name), None)
        self._saved_scheduled = set(api_ingest._SCHEDULED)
        api_ingest._SCHEDULED.clear()
        self._saved_gate_limit = api_ingest._JOB_GATE.limit
        self._saved_workers = api_ingest._WORKERS.requested
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        api_ingest._SCHEDULED.clear()
        api_ingest._SCHEDULED.update(self._saved_scheduled)
        api_ingest._JOB_GATE.set_limit(self._saved_gate_limit)
        api_ingest._WORKERS.set_requested(self._saved_workers)
        if self._saved_env is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = self._saved_env
        config.settings.workspace_id = self._saved_ws
        sdk_settings._workspace = self._saved_plugin_workspace
        sdk_settings._root = self._saved_plugin_root
        self.tmp.cleanup()

    def _stage_one(self, name: str, body: bytes) -> dict[str, Any]:
        staged = ingest.stage_ingest([{"name": name, "data_url": _data_url(body)}])
        return staged["jobs"][0]

    @staticmethod
    def _quiet_after_parse():
        '收口钩子全部打桩：不触发真实 证据复核 / AI 元数据后台线程。'
        return mock.patch.multiple(
            pending,
            queue_batch_meta_precompute=mock.Mock(return_value=True),
            queue_meta_classify=mock.Mock(return_value=True),
            queue_evidence_review=mock.Mock(return_value=True),
        )


class LimitRemovedStaticTest(unittest.TestCase):
    def test_host_relay_and_intake_have_no_file_count_cap(self) -> None:
        relay = (OPERATOR_ROOT / "static" / "js" / "stage_relay_bank.js").read_text(encoding="utf-8")
        intake = (OPERATOR_ROOT / "static" / "js" / "intake.js").read_text(encoding="utf-8")
        self.assertNotIn("prepared.length < 20", relay)
        self.assertIn("i < incoming.length", relay)
        self.assertIn("48 * 1024 * 1024", relay)
        self.assertNotIn("MAX_FILES", intake)
        self.assertNotIn("一次最多收", intake)
        self.assertNotIn("slice(0, MAX_FILES)", intake)
        self.assertIn("INGEST_CHUNK_FILES", intake)
        self.assertIn("文件超过大小上限", intake)

    def test_backend_has_no_file_count_cap(self) -> None:
        text_src = (PLUGIN_DIR / "backend" / "ingest" / "intake" / "text.py").read_text(
            encoding="utf-8")
        service_src = (PLUGIN_DIR / "backend" / "ingest" / "service.py").read_text(
            encoding="utf-8")
        self.assertNotIn("MAX_FILES", text_src)
        self.assertNotIn("一次最多处理", service_src)
        self.assertIn("MAX_FILE_BYTES", text_src)

    def test_plugin_frontend_submits_in_chunks_with_progress(self) -> None:
        js = (PLUGIN_DIR / "dist" / "ui_intake.js").read_text(encoding="utf-8")
        route_js = (PLUGIN_DIR / "dist" / "ui_intake_route.js").read_text(encoding="utf-8")
        self.assertIn("INGEST_CHUNK_FILES", js)
        self.assertIn("chunkBasketEntries", js)
        self.assertIn("已提交 ", js)
        self.assertIn("onProgress", js)
        self.assertIn("PROGRESS_CHUNK_IDS = 40", route_js)
        self.assertIn("pollProgress(watched)", route_js)


class UnlimitedStageTest(_IsolatedDataCase):
    def test_stage_ingest_accepts_more_than_twenty_files(self) -> None:
        files = [
            {"name": f"卷{i:02d}.pdf", "data_url": _data_url(
                ("%%PDF-1.7 unique-%03d" % i).encode("ascii"))}
            for i in range(1, 26)
        ]
        staged = ingest.stage_ingest(files, layout_engine="auto",
                                     recognize_engine="auto", parse_workers=4)
        self.assertEqual(len(staged["batch_ids"]), 25)
        self.assertEqual(len(staged["jobs"]), 25)
        for group in staged["jobs"]:
            job = group["jobs"][0]
            self.assertNotIn("data", job, "作业不再把原文件字节驻留内存")
            self.assertEqual(job["page_only"], True)
            row = parse_jobs.get_job(group["batch_id"])
            self.assertIsNotNone(row, "每批解析状态要落库")
            self.assertEqual(row["status"], parse_jobs.STATUS_QUEUED)
            self.assertEqual(row["parse_workers"], 4)
            self.assertEqual(row["layout_engine"], "auto")
            self.assertEqual(row["recognize_engine"], "auto")
            identity = ingest.batch_identity(group["batch_id"])
            self.assertTrue(identity["source_backup"])
            paths = backup_paths(identity["source_backup"])
            self.assertTrue(paths and paths[0].is_file(), "原文件副本必须已落盘")

    def test_source_dup_index_is_built_once_per_request(self) -> None:
        files = [
            {"name": f"同名卷{i}.md", "data_url": _data_url(
                ("1. 求 $x+%d=0$ 的解。\n" % i).encode("utf-8"))}
            for i in range(1, 4)
        ]
        with mock.patch.object(pending, "source_dup_index",
                               wraps=pending.source_dup_index) as index, \
                mock.patch.object(pending, "find_source_batch_by_sha") as old_sha, \
                mock.patch.object(pending, "find_source_name_matches") as old_name:
            staged = ingest.stage_ingest(files)
        self.assertEqual(len(staged["batch_ids"]), 3)
        index.assert_called_once()
        old_sha.assert_not_called()
        old_name.assert_not_called()


class JobSourceFromBackupTest(_IsolatedDataCase):
    def test_parse_reads_bytes_from_source_backup_not_job_memory(self) -> None:
        body = "1. 求 $x+1=2$ 的解。\n答案：$x=1$。\n".encode("utf-8")
        group = self._stage_one("备份卷.md", body)
        job = group["jobs"][0]
        self.assertNotIn("data", job)
        seen: dict[str, Any] = {}

        async def fake_items(name: str, data: bytes, *_args: Any):
            seen["data"] = bytes(data)
            return [_doc("第一题")], [], "text", "源文本", False

        with mock.patch.object(ingest, "_items_from_file", new=fake_items), \
                mock.patch.object(ingest.page_render, "build_pages",
                                  return_value=([], [1], [])), \
                self._quiet_after_parse():
            asyncio.run(ingest.run_ingest_jobs(
                group["batch_id"], group["jobs"], "auto", "auto"))
        self.assertEqual(seen.get("data"), body, "解析字节与建批时落盘副本一致")
        row = parse_jobs.get_job(group["batch_id"])
        self.assertEqual(row["status"], parse_jobs.STATUS_DONE)
        route = pending.read_batch_route(group["batch_id"])
        self.assertTrue(route.get("done"))

    def test_missing_source_backup_is_explicit_and_does_not_call_parser(self) -> None:
        group = self._stage_one("缺副本卷.md", "1. 求 $x+1=2$ 的解。\n".encode("utf-8"))
        identity = ingest.batch_identity(group["batch_id"])
        for path in backup_paths(identity["source_backup"]):
            path.unlink()
        with mock.patch.object(ingest, "_items_from_file") as parser, \
                self._quiet_after_parse():
            asyncio.run(ingest.run_ingest_jobs(
                group["batch_id"], group["jobs"], "auto", "auto"))
        parser.assert_not_called()
        route = pending.read_batch_route(group["batch_id"])
        failures = route.get("failures") or []
        self.assertTrue(any(entry.get("code") == "source_missing" for entry in failures))
        self.assertTrue(route.get("done"))

    def test_job_level_exception_marks_failed_and_keeps_reason(self) -> None:
        group = self._stage_one("炸卷.md", "1. 求 $x+1=2$ 的解。\n".encode("utf-8"))
        with mock.patch.object(ingest, "open_ledger", side_effect=RuntimeError("闸门炸了")):
            with self.assertRaises(RuntimeError):
                asyncio.run(ingest.run_ingest_jobs(
                    group["batch_id"], group["jobs"], "auto", "auto"))
        row = parse_jobs.get_job(group["batch_id"])
        self.assertEqual(row["status"], parse_jobs.STATUS_FAILED)
        self.assertIn("RuntimeError: 闸门炸了", row["error"])

    def test_prefill_is_not_called_twice_for_one_staged_file(self) -> None:
        from app.core.pending.meta import autofill_store
        with mock.patch.object(autofill_store, "prefill_batch",
                               wraps=autofill_store.prefill_batch) as prefill:
            self._stage_one("只预填一次.md", "1. 求 $x+1=2$ 的解。\n".encode("utf-8"))
        self.assertEqual(prefill.call_count, 1, "建批已预填一次，作业入口不再重复扫库")


class ResumeStateTest(_IsolatedDataCase):
    def _stage_text(self, name: str, body: bytes) -> str:
        group = self._stage_one(name, body)
        return str(group["batch_id"])

    def _mark(self, batch_id: str, status: str, name: str, sha: str, error: str = "") -> None:
        claim = ingest.batch_claim(batch_id, name, sha)
        if status == parse_jobs.STATUS_RUNNING:
            parse_jobs.mark_running(batch_id, claim=claim)
        elif status == parse_jobs.STATUS_DONE:
            parse_jobs.mark_running(batch_id, claim=claim)
            parse_jobs.mark_done(batch_id, claim=claim)
        elif status == parse_jobs.STATUS_FAILED:
            parse_jobs.mark_running(batch_id, claim=claim)
            parse_jobs.mark_failed(batch_id, error, claim=claim)

    def test_four_states_and_idempotent_resume(self) -> None:
        names = {
            "queued": ("排队卷.md", b"1. queued\n"),
            "running": ("中断卷.md", b"1. running\n"),
            "done": ("完成卷.md", b"1. done\n"),
            "failed": ("失败卷.md", b"1. failed\n"),
        }
        ids: dict[str, str] = {}
        for key, (name, body) in names.items():
            batch_id = self._stage_text(name, body)
            ids[key] = batch_id
            row = parse_jobs.get_job(batch_id) or {}
            self._mark(batch_id, key if key != "queued" else parse_jobs.STATUS_QUEUED,
                       name, str(row.get("source_sha256") or ""),
                       error="上游炸了" if key == "failed" else "")
        # 中断卷模拟跑到一半：已有半成品题、占位题被换掉、route 留了进度。
        running_id = ids["running"]
        pending.save_draft([{"question": _doc("半成品题")}], batch_id=running_id,
                           origin="ingest")
        pending.set_batch_route(running_id, {"phase": "parsing", "done": False,
                                             "progress": [{"seq": 1, "text": "半途"}]})
        old_row = parse_jobs.get_job(running_id) or {}
        old_pending_id = str(old_row.get("pending_id") or "")
        self.assertTrue(old_pending_id)

        submitted: list[str] = []

        def fake_submit(row: dict[str, Any]) -> bool:
            submitted.append(str(row["batch_id"]))
            return True

        try:
            report = api_ingest.resume_ingest_jobs(submit=fake_submit)
            self.assertIn(running_id, report["reset"])
            self.assertEqual(set(report["scheduled"]), {ids["queued"], running_id})
            self.assertEqual(set(submitted), {ids["queued"], running_id})

            queued_row = parse_jobs.get_job(ids["queued"])
            self.assertEqual(queued_row["status"], parse_jobs.STATUS_QUEUED)
            done_row = parse_jobs.get_job(ids["done"])
            self.assertEqual(done_row["status"], parse_jobs.STATUS_DONE)
            failed_row = parse_jobs.get_job(ids["failed"])
            self.assertEqual(failed_row["status"], parse_jobs.STATUS_FAILED)
            self.assertIn("上游炸了", failed_row["error"])

            reset_row = parse_jobs.get_job(running_id)
            self.assertEqual(reset_row["status"], parse_jobs.STATUS_QUEUED)
            self.assertNotEqual(reset_row["pending_id"], old_pending_id,
                                "占位题重建后换成新的待审号")
            items = pending.list_batch_questions(running_id)["items"]
            self.assertEqual(len(items), 1, "中断半成品清掉，只留一条解析占位")
            self.assertTrue(str(items[0]["question"].get("stem") or "")
                            .startswith("（正在解析：中断卷.md）"))
            self.assertEqual(pending.read_batch_route(running_id), {})
            card = pending.batch_list()["batches"]
            reset_card = next(one for one in card if one["batch_id"] == running_id)
            self.assertEqual(reset_card["pending_count"], 1)
            self.assertEqual(reset_card["total"], 1)
            identity = ingest.batch_identity(running_id)
            paths = backup_paths(identity["source_backup"])
            self.assertTrue(paths and paths[0].is_file(), "复位不能删掉原文件副本")

            # 第二次调用：已在 _SCHEDULED 的批次不再复位、不再入队。
            again = api_ingest.resume_ingest_jobs(submit=fake_submit)
            self.assertEqual(again["reset"], [])
            self.assertEqual(again["scheduled"], [])
            self.assertEqual(submitted, report["scheduled"])
        finally:
            for batch_id in ids.values():
                api_ingest._SCHEDULED.discard(batch_id)

    def test_resume_uses_existing_gate_and_pool(self) -> None:
        batch_ids = [
            self._stage_text(f"并发卷{i}.md", ("1. 题%d\n" % i).encode("utf-8"))
            for i in range(1, 4)
        ]
        cond = threading.Condition()
        state = {"active": 0, "peak": 0, "done": 0}
        seen: list[str] = []

        def recorder(batch_id: str, _jobs: Any, _layout: str, _recognize: str) -> None:
            with cond:
                state["active"] += 1
                state["peak"] = max(state["peak"], state["active"])
                seen.append(batch_id)
            time.sleep(0.05)
            with cond:
                state["active"] -= 1
                state["done"] += 1
                cond.notify_all()

        with mock.patch.object(api_ingest, "_run_job_sync", side_effect=recorder), \
                mock.patch.object(api_ingest._LOAD_MONITOR, "ensure_running"):
            report = api_ingest.resume_ingest_jobs()
            with cond:
                finished = cond.wait_for(lambda: state["done"] == 3, timeout=10)
        self.assertTrue(finished, "3 个批次应全部经线程池跑完")
        self.assertEqual(set(report["scheduled"]), set(batch_ids))
        self.assertEqual(set(seen), set(batch_ids))
        self.assertEqual(state["peak"], 1, "并发档 1 时同时最多只跑 1 个批次")

    def test_schema_v16_upgrades_with_parse_jobs_table(self) -> None:
        con = pending_db.connect()
        try:
            con.execute("DROP TABLE parse_jobs")
            con.execute("PRAGMA user_version = 16")
            con.commit()
        finally:
            con.close()
        con = pending_db.connect()
        try:
            version = int(con.execute("PRAGMA user_version").fetchone()[0])
            self.assertEqual(version, pending_db.SCHEMA_VERSION)
            self.assertGreaterEqual(version, 17)
            self.assertIn("parse_jobs", pending_db._table_names(con))
        finally:
            con.close()


class StartupResumeTest(unittest.TestCase):
    def test_editor_service_start_triggers_resume(self) -> None:
        module = editor_v2_support.install()
        runtime = importlib.import_module(module.__name__ + ".runtime")
        report = {"reset": ["B-001"], "dropped": [], "queued": 1,
                  "scheduled": ["B-001"]}
        with mock.patch.object(api_ingest, "resume_ingest_jobs",
                               return_value=report) as resume:
            got = runtime.resume_ingest(None)
        resume.assert_called_once_with()
        self.assertEqual(got, report)
        init_src = (PLUGIN_DIR / "backend" / "__init__.py").read_text(encoding="utf-8")
        self.assertIn("runtime.resume_ingest(self.context.logger)", init_src,
                      "宿主启动插件后端时必须触发断点续跑")


if __name__ == "__main__":
    unittest.main()
