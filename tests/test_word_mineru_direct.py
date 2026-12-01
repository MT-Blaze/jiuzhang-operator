# -*- coding: utf-8 -*-
"""Word 原文件直送 MinerU（2.27.12 卡）：显式选中 MinerU 才整卷送，auto 不变。

全用假传输层与临时数据目录：``extract_batch`` 只回构造好的 Markdown，绝不真调云端；
``find_mineru`` 返回假绑定或 None；``JZO_DATA_DIR`` 指向临时目录，不碰真实 ``data/``。
运行：``.venv/Scripts/python.exe -m unittest tests.test_word_mineru_direct``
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
import tempfile
import threading
import time
import unittest
from unittest import mock

from app.core import config
from app.core.ai.platform import center as ai_center
from app.core.ingest import service as ingest
from app.core.ingest import word_mineru
from app.core.ingest.recognize import mineru_extract, mineru_whole
from app.core.pending import service as pending_service

# 三题＋附录答案：题号 1/2/3，正文题干与选项一字不动，答案按题号回填 A/B/A。
THREE_Q = (
    "1. 第一题\nA. 1\nB. 2\n"
    "2. 第二题\nA. 3\nB. 4\n"
    "3. 第三题\nA. 5\nB. 6\n"
    "# 参考答案\n1. A\n2. B\n3. A\n"
)
DOCX_BYTES = b"PK\x03\x04-original-docx-bytes"


def _binding() -> ai_center.TaskBinding:
    return ai_center.TaskBinding(task="mineru", account_id="a1", name="MinerU 测试",
                                 base_url="https://mineru.test", api_key="k",
                                 model="mineru")


def _data_url(data: bytes) -> str:
    return "data:application/octet-stream;base64," + base64.b64encode(data).decode("ascii")


class WordMineruCase(unittest.IsolatedAsyncioTestCase):
    """临时数据目录 + 收口查重线程，确保测试不写真实 data/。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._saved_env = os.environ.get("JZO_DATA_DIR")
        self._saved_ws = config.settings.workspace_id
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        config.settings.workspace_id = None
        self.addCleanup(self._restore)
        self.addCleanup(self._settle_dedupe_threads)

    def _settle_dedupe_threads(self, timeout: float = 20.0) -> None:
        stragglers = [t for t in threading.enumerate()
                      if getattr(t, "name", "") == "jzo-dedupe-warm"]
        deadline = time.monotonic() + timeout
        for thread in stragglers:
            thread.join(max(0.1, deadline - time.monotonic()))
        alive = [t.name for t in stragglers if t.is_alive()]
        if alive:
            self.fail(f"查重线程未在 {timeout} 秒内收口：{alive}")

    def _restore(self) -> None:
        if self._saved_env is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = self._saved_env
        config.settings.workspace_id = self._saved_ws
        self.tmp.cleanup()

    async def _run(self, *, name: str = "小卷.docx", data: bytes = DOCX_BYTES,
                   engine: str = "mineru") -> tuple[dict, str]:
        staged = ingest.stage_ingest(
            [{"name": name, "data_url": _data_url(data)}], recognize_engine=engine)
        group = staged["jobs"][0]
        await ingest.run_ingest_jobs(group["batch_id"], group["jobs"],
                                     group["layout_engine"], group["recognize_engine"])
        return staged, group["batch_id"]


class DirectSendTest(WordMineruCase):
    """显式 MinerU：原 .docx 字节整卷送一次，不数页、不伪造 PDF 名。"""

    async def test_docx_sent_once_with_original_bytes(self) -> None:
        seen: list[dict] = []

        def fake_batch(files, base_url, token, **_kwargs):
            seen.append({"files": list(files), "base": base_url, "token": token})
            return [{"ok": True, "markdown": THREE_Q, "detail": "ok"}]

        with mock.patch.object(ai_center, "find_mineru", return_value=_binding()), \
                mock.patch.object(mineru_extract, "extract_batch", side_effect=fake_batch), \
                mock.patch.object(mineru_whole, "decide") as decide:
            _staged, _batch_id = await self._run()
        self.assertEqual(len(seen), 1, "整卷只准送一次")
        files = seen[0]["files"]
        self.assertEqual(len(files), 1)
        name, data = files[0]
        self.assertTrue(name.endswith(".docx"))
        self.assertNotIn(".pdf", name.lower())
        self.assertEqual(data, DOCX_BYTES)
        self.assertEqual(seen[0]["base"], "https://mineru.test")
        decide.assert_not_called()  # 不数页、不读原卷副本


class LandingTest(WordMineruCase):
    """成功：三题落池、题干选项不丢、附录答案回填、原占位被删。"""

    async def test_three_questions_landed_and_placeholder_removed(self) -> None:
        with mock.patch.object(ai_center, "find_mineru", return_value=_binding()), \
                mock.patch.object(mineru_extract, "extract_batch",
                                  return_value=[{"ok": True, "markdown": THREE_Q}]):
            staged, batch_id = await self._run()
        placeholder_id = staged["saved_ids"][0]
        rows = pending_service.list_batch_questions(batch_id)
        items = rows["items"]
        self.assertEqual(len(items), 3)
        self.assertNotIn(placeholder_id, [item["id"] for item in items], "原占位必须删掉")
        questions = [item["question"] for item in items]
        self.assertIn("第一题", questions[0]["stem"])
        self.assertIn("第二题", questions[1]["stem"])
        self.assertIn("第三题", questions[2]["stem"])
        self.assertEqual(questions[0]["options"][0], {"key": "A", "content": "1"})
        self.assertEqual(questions[0]["answer"]["final"], "A")
        self.assertEqual(questions[1]["answer"]["final"], "B")
        self.assertEqual(questions[2]["answer"]["final"], "A")
        note = str(rows["route"].get("note") or "")
        self.assertIn("Word 直送 MinerU 整卷成功 3 题", note)
        self.assertIn("公式按 MinerU 返回", note)
        self.assertTrue(rows["route"].get("done"), "成功也必须写完成旗标")
        self.assertEqual(rows["route"].get("phase"), "done")


class FailureTest(WordMineruCase):
    """失败/零题/无绑定：占位保留、失败账写真原因，绝不改走直取或其他引擎。"""

    async def _assert_kept(self, staged: dict, batch_id: str) -> dict:
        rows = pending_service.list_batch_questions(batch_id)
        self.assertEqual([item["id"] for item in rows["items"]],
                         [staged["saved_ids"][0]], "占位必须原样留着")
        route = rows["route"]
        self.assertTrue(route.get("done"), "失败也必须写完成旗标，前端才能收摊")
        self.assertEqual(route.get("phase"), "done")
        return route

    async def test_interface_failure_keeps_placeholder(self) -> None:
        with mock.patch.object(ai_center, "find_mineru", return_value=_binding()), \
                mock.patch.object(mineru_extract, "extract_batch",
                                  return_value=[{"ok": False,
                                                 "detail": "The read operation timed out"}]), \
                mock.patch.object(ingest, "_items_from_file") as direct:
            staged, batch_id = await self._run()
        route = await self._assert_kept(staged, batch_id)
        direct.assert_not_called()
        reasons = [entry.get("reason", "") for entry in route.get("failures") or []
                   if entry.get("step") == word_mineru.WORD_STEP]
        self.assertTrue(any("The read operation timed out" in reason for reason in reasons))
        self.assertIn("保留占位", str(route.get("note") or ""))

    async def test_zero_questions_keeps_placeholder(self) -> None:
        with mock.patch.object(ai_center, "find_mineru", return_value=_binding()), \
                mock.patch.object(mineru_extract, "extract_batch",
                                  return_value=[{"ok": True, "markdown": "只是一段说明文字"}]), \
                mock.patch.object(ingest, "_items_from_file") as direct:
            staged, batch_id = await self._run()
        route = await self._assert_kept(staged, batch_id)
        direct.assert_not_called()
        reasons = [entry.get("reason", "") for entry in route.get("failures") or []
                   if entry.get("step") == word_mineru.WORD_STEP]
        self.assertTrue(any("没拆出题目" in reason for reason in reasons))

    async def test_missing_binding_never_sends(self) -> None:
        with mock.patch.object(ai_center, "find_mineru", return_value=None), \
                mock.patch.object(mineru_extract, "extract_batch") as batch, \
                mock.patch.object(ingest, "_items_from_file") as direct:
            staged, batch_id = await self._run()
        route = await self._assert_kept(staged, batch_id)
        batch.assert_not_called()
        direct.assert_not_called()
        reasons = [entry.get("reason", "") for entry in route.get("failures") or []
                   if entry.get("step") == word_mineru.WORD_STEP]
        self.assertTrue(any("账号" in reason for reason in reasons))


class AutoPathTest(WordMineruCase):
    """auto 档零 MinerU 调用，Word 仍走原直取（回归钉死）。"""

    async def test_auto_uses_direct_extract_without_mineru(self) -> None:
        calls: list[str] = []

        async def direct(name, data, _entry, _reason):
            calls.append(name)
            documents, _notes = ingest.build_documents("1. 直取题干 $x$")
            return documents, [], "docx", "直取题干", False

        with mock.patch.object(ai_center, "find_mineru", return_value=_binding()), \
                mock.patch.object(mineru_extract, "extract_batch") as batch, \
                mock.patch.object(ingest, "_items_from_file", new=direct):
            _staged, batch_id = await self._run(engine="auto")
        batch.assert_not_called()
        self.assertEqual(calls, ["小卷.docx"])
        items = pending_service.list_batch_questions(batch_id)["items"]
        self.assertEqual(len(items), 1)
        self.assertIn("直取题干", items[0]["question"]["stem"])


class PickTest(unittest.TestCase):
    """触发条件只认 MinerU 云端 plan，其他档一律不送。"""

    def test_only_mineru_plan_triggers(self) -> None:
        self.assertTrue(word_mineru.is_picked("mineru"))
        self.assertFalse(word_mineru.is_picked("auto"))
        self.assertFalse(word_mineru.is_picked("mineru_local"))
        self.assertFalse(word_mineru.is_picked(""))


if __name__ == "__main__":
    unittest.main()
