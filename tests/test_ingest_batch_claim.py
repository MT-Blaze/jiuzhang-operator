
# -*- coding: utf-8 -*-
"""批次<->文件配对契约（2026-12-08 错配事故的回归）。

钉住四件事：
1. 一次请求多份文件、逐次请求各一份，批次与文件都一一对应（两种都测）；
2. 作业带的是**批次身份证**（建批时刻 + 副本路径 + 文件名 + sha256），不只是号码；
3. 旧队列里的作业晚到、批次号已被新批复用时，一个字都不许写进新批次
   ——包括新批次没有内容指纹（老 sha 闸口挡不住）那一格；
4. 没有身份证的老作业（脚本、回归夹具）照旧放行，不拿库里的账去拦。

隔离：本模块自己把 jzo_plugin_sdk 的 settings 绑到 .system_generated 下的临时目录，
绝不碰仓库 data/（2026-12-08 真实库被测试污染的教训）。

运行：.venv/Scripts/python.exe -m unittest tests.test_ingest_batch_binding
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import asyncio
import base64
import contextlib
import hashlib
import json
import shutil
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from jzo_plugin_sdk.config import settings

from app.api import ingest as api_ingest
from app.core.ingest import service as ingest
from app.core.ingest.layout import router as layout_router
from app.core.ingest.recognize import whole_prefetch
from app.core.ingest.render import service as page_render
from app.core.pending import service as pending

ROOT = Path(__file__).resolve().parents[1]
WORK_ROOT = ROOT / ".system_generated" / "test_ingest_batch_binding"


def _fake_bytes(pages: int) -> bytes:
    return ("FAKEPDF-%d" % pages).encode("ascii")


def _fake_pages(name: str, kind: str, data: bytes, text: str,
                documents: list, on_crash: Any = None):
    """合成页图清单：页数从字节里读，不依赖 PDFium。"""
    tail = bytes(data).decode("ascii", "ignore").rsplit("-", 1)[-1]
    pages = int(tail) if tail.isdigit() else 1
    entries = []
    for page in range(1, pages + 1):
        digest = hashlib.sha256(bytes(data) + str(page).encode("ascii")).hexdigest()[:16]
        entries.append({"name": "pimg_%s.png" % digest,
                        "uri": "/static/pending/pimg_%s.png" % digest, "page": page})
    return entries, [], []


def _fake_health(data: bytes, on_crash: Any = None) -> dict:
    return {"has_text_layer": False, "garbled": False, "text_chars": 0, "missing_chars": 0}


class BindingBase(unittest.TestCase):
    def _fresh(self, tag: str) -> Path:
        """换一块干净的中转站（同一次运行里换轮次用，互不共用库文件）。"""
        work = WORK_ROOT / ("%s-%s" % (self._testMethodName, tag))
        if work.exists():
            shutil.rmtree(work, ignore_errors=True)
        (work / "data").mkdir(parents=True)
        settings.bind(work / "data", None)
        self.work = work
        return work

    def setUp(self) -> None:
        self._fresh("main")

    def tearDown(self) -> None:
        settings.bind(self.work / "data", None)   # 留在隔离目录，绝不指回真实 data/

    def _stage(self, specs: list[tuple[str, int]]) -> dict:
        files = [{"name": name,
                  "data_url": "data:application/pdf;base64,"
                              + base64.b64encode(_fake_bytes(pages)).decode("ascii")}
                 for name, pages in specs]
        return ingest.stage_ingest(files)

    def _run(self, groups: list[dict]) -> None:
        async def runner() -> None:
            for group in groups:
                await ingest.run_ingest_jobs(group["batch_id"], group["jobs"], "auto", "auto")
        with mock.patch.object(page_render, "build_pages", side_effect=_fake_pages), \
             mock.patch.object(page_render, "pdf_text_health", side_effect=_fake_health), \
             mock.patch.object(layout_router, "run_scan", return_value={"pages": {}}), \
             mock.patch.object(whole_prefetch, "start", return_value=None):
            asyncio.run(runner())

    def _row(self, batch_id: str) -> dict:
        with contextlib.closing(pending.connect()) as con:
            row = con.execute("select source_name, source_sha256, route_json, page_assets_json"
                              " from batches where batch_id=?", (batch_id,)).fetchone()
        return dict(row) if row else {}

    def _pages(self, batch_id: str) -> list[str]:
        row = self._row(batch_id)
        return [str(item.get("name") or "")
                for item in json.loads(row.get("page_assets_json") or "[]")]

    def _route(self, batch_id: str) -> dict:
        return json.loads(self._row(batch_id).get("route_json") or "{}")


class MultiFilePairingTest(BindingBase):
    def test_one_request_three_files_pairing(self) -> None:
        specs = [("alpha.pdf", 2), ("beta.pdf", 3), ("gamma.pdf", 5)]
        staged = self._stage(specs)
        groups = staged.pop("jobs")
        self.assertEqual(len(groups), 3)
        for index, (name, _pages) in enumerate(specs):
            group = groups[index]
            self.assertEqual(group["batch_id"], staged["batch_ids"][index])
            self.assertEqual(group["jobs"][0]["name"], name)
            self.assertEqual(group["jobs"][0]["batch_claim"]["batch_id"], group["batch_id"])
        self._run(groups)
        for (name, pages), batch_id in zip(specs, staged["batch_ids"]):
            self.assertEqual(self._route(batch_id).get("source_file"), name)
            self.assertEqual(len(self._pages(batch_id)), pages)
            self.assertEqual(str(self._row(batch_id)["source_sha256"]),
                             hashlib.sha256(_fake_bytes(pages)).hexdigest())

    def test_two_rounds_stay_one_to_one(self) -> None:
        for round_no in (1, 2):
            self._fresh("round%d" % round_no)
            specs = [("alpha.pdf", 2), ("beta.pdf", 3), ("gamma.pdf", 5)]
            staged = self._stage(specs)
            self._run(staged.pop("jobs"))
            for (name, pages), batch_id in zip(specs, staged["batch_ids"]):
                self.assertEqual(self._route(batch_id).get("source_file"), name,
                                 "第 %d 轮 %s 的页图串批了" % (round_no, name))
                self.assertEqual(len(self._pages(batch_id)), pages)

    def test_five_files_one_request(self) -> None:
        self._assert_five([("f%d.pdf" % i, i) for i in range(1, 6)], together=True)

    def test_five_files_five_requests(self) -> None:
        self._assert_five([("f%d.pdf" % i, i) for i in range(1, 6)], together=False)

    def _assert_five(self, specs: list[tuple[str, int]], *, together: bool) -> None:
        from concurrent.futures import ThreadPoolExecutor
        from starlette.background import BackgroundTasks

        recorded: list[tuple[str, str]] = []
        original = api_ingest._run_job_sync

        def recorder(batch_id, jobs, layout_engine, recognize_engine):
            for job in jobs:
                recorded.append((batch_id, str(job["name"])))

        api_ingest._run_job_sync = recorder
        try:
            async def go() -> list[str]:
                entries = [{"name": name,
                            "data_url": "data:application/pdf;base64,"
                                        + base64.b64encode(_fake_bytes(pages)).decode("ascii")}
                           for name, pages in specs]
                ids: list[str] = []
                if together:
                    background = BackgroundTasks()
                    result = await api_ingest.ingest_files(background, {"files": entries})
                    await background()
                    ids = [str(value) for value in result["batch_ids"]]
                else:
                    for one in entries:
                        background = BackgroundTasks()
                        result = await api_ingest.ingest_files(background, {"files": [one]})
                        await background()
                        ids.append(str(result["batch_id"]))
                api_ingest._JOB_POOL.shutdown(wait=True)
                api_ingest._JOB_POOL = ThreadPoolExecutor(
                    max_workers=1, thread_name_prefix="jzo-ingest")
                return ids
            ids = asyncio.run(go())
        finally:
            api_ingest._run_job_sync = original
        self.assertEqual(len(ids), len(specs))
        for (name, _pages), batch_id in zip(specs, ids):
            self.assertEqual([got for got in recorded if got[0] == batch_id],
                             [(batch_id, name)])

    def test_enqueue_refuses_mismatched_claim(self) -> None:
        from starlette.background import BackgroundTasks
        background = BackgroundTasks()
        group = {"batch_id": "B-007",
                 "jobs": [{"name": "a.pdf", "data": b"x",
                           "batch_claim": {"batch_id": "B-008"}}],
                 "layout_engine": "auto", "recognize_engine": "auto"}
        self.assertFalse(api_ingest._deliver_group(background, group))
        self.assertEqual(list(background.tasks), [])


class StaleJobTest(BindingBase):
    def _stale_against_manual_batch(self) -> tuple[dict, str]:
        staged = self._stage([("alpha.pdf", 2)])
        group = staged["jobs"][0]
        pending.delete_batch(group["batch_id"])          # 老师把这一批删了
        manual = pending.save_draft([{"question": {"type": "solution", "stem": "手写题",
                                                   "difficulty": "L2"}}])
        return group, str(manual["batch_id"])

    def test_stale_job_cannot_write_into_recycled_batch(self) -> None:
        group, batch_id = self._stale_against_manual_batch()
        self.assertEqual(batch_id, group["batch_id"], "前提：号确实被复用了")
        self.assertEqual(self._row(batch_id)["source_sha256"], "", "前提：新批次没有指纹")
        self._run([group])
        self.assertEqual(self._pages(batch_id), [], "旧作业不许把页图写进复用号的新批次")
        self.assertFalse(self._route(batch_id).get("source_file"))
        items = pending.list_batch_questions(batch_id)["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["question"]["stem"], "手写题")

    def test_stale_job_pre_fix_would_have_written(self) -> None:
        """反向证明：把身份证核对关掉（＝修前口径），老 sha 闸口挡不住这一格。"""
        group, batch_id = self._stale_against_manual_batch()
        # 作业已改为建批后从原文件副本取字节（不再随作业带 data）；反向证明模拟
        # 旧版内存作业仍带字节，否则来源读取先失败就测不到身份证这一道闸。
        group["jobs"][0]["data"] = _fake_bytes(2)
        with mock.patch.object(ingest, "batch_claim_problem", return_value=""):
            self._run([group])
        self.assertTrue(self._pages(batch_id), "修前口径本应写穿，用来证明这条回归不是空枪")

    def test_stale_job_with_missing_batch_writes_nothing(self) -> None:
        staged = self._stage([("alpha.pdf", 2)])
        group = staged["jobs"][0]
        pending.delete_batch(group["batch_id"])
        self._run([group])
        with contextlib.closing(pending.connect()) as con:
            self.assertEqual(con.execute("select count(*) from batches").fetchone()[0], 0)

    def test_legacy_job_without_claim_still_runs(self) -> None:
        staged = self._stage([("alpha.pdf", 2)])
        group = staged["jobs"][0]
        group["jobs"][0].pop("batch_claim", None)        # 旧版本/脚本排下的作业
        self._run([group])
        self.assertEqual(self._route(group["batch_id"]).get("source_file"), "alpha.pdf")
        self.assertEqual(len(self._pages(group["batch_id"])), 2)


if __name__ == "__main__":
    unittest.main()
