"""原页视觉复核闭环：pass 回执 / mismatch→修正→二次复核 / uncertain / 改动作废。"""
from __future__ import annotations

try:
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import json
import unittest
from types import SimpleNamespace
from unittest import mock

from app.core.ingest.intake import source_evidence
from app.core.ingest.recognize import page_verify


def _document() -> dict:
    return {
        "type": "single_choice",
        "stem": "已知集合 A={1,2}，则（ ）",
        "options": [{"key": "A", "content": "1"}, {"key": "B", "content": "2"}],
        "answer": "A",
        "solution": "由题意可知。",
        "extensions": {"org.jiuzhang.editor": {"source_evidence": {
            "source_page": 1, "source_start": 10, "source_end": 80}}},
    }


class FakeProvider:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def chat_completion(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0) if self.replies else {"verdict": "uncertain"}
        return {"content": json.dumps(reply, ensure_ascii=False)}


class PageVerifyTest(unittest.IsolatedAsyncioTestCase):
    async def _run(self, doc, replies):
        fake = FakeProvider(replies)
        binding = SimpleNamespace(is_configured=True, api_key="k", base_url="http://x",
                                  model="m", name="测试")
        with mock.patch.object(page_verify, "_page_data_url", return_value="data:image/png;base64,AA=="), \
                mock.patch.object(page_verify, "OpenAICompatibleProvider", return_value=fake):
            outcome = await page_verify.verify_document(doc, [], 1, binding, 1)
        return outcome, fake, doc

    async def test_pass_sets_vision_receipt(self) -> None:
        doc = _document()
        outcome, fake, doc = await self._run(doc, [{"verdict": "pass", "reason": "与原页一致"}])
        self.assertEqual(outcome["status"], "pass")
        self.assertEqual(len(fake.calls), 1)
        evidence = doc["extensions"]["org.jiuzhang.editor"]["source_evidence"]
        self.assertEqual(evidence["verified_by"], "vision")
        self.assertEqual(evidence["verified_output_sha256"],
                         source_evidence.content_fingerprint(doc))
        self.assertFalse(evidence["stale"])

    async def test_mismatch_correction_needs_second_confirm(self) -> None:
        doc = _document()
        replies = [
            {"verdict": "mismatch", "reason": "题干漏字",
             "issues": [{"field": "stem", "problem": "漏了“集合”", "corrected": "已知集合 B={1,2}，则（ ）"}]},
            {"verdict": "pass", "reason": "修正与原页一致"},
        ]
        outcome, fake, doc = await self._run(doc, replies)
        self.assertEqual(outcome["status"], "corrected")
        self.assertEqual(outcome["corrected"], ["stem"])
        self.assertEqual(doc["stem"], "已知集合 B={1,2}，则（ ）")
        self.assertEqual(len(fake.calls), 2)
        evidence = doc["extensions"]["org.jiuzhang.editor"]["source_evidence"]
        self.assertEqual(evidence["verified_by"], "vision")

    async def test_correction_not_confirmed_is_not_applied(self) -> None:
        doc = _document()
        replies = [
            {"verdict": "mismatch", "reason": "题干疑似漏字",
             "issues": [{"field": "stem", "corrected": "改错了的题干"}]},
            {"verdict": "uncertain", "reason": "看不清"},
        ]
        outcome, _fake, doc = await self._run(doc, replies)
        self.assertEqual(outcome["status"], "not_confirmed")
        self.assertEqual(doc["stem"], "已知集合 A={1,2}，则（ ）")
        evidence = doc["extensions"]["org.jiuzhang.editor"]["source_evidence"]
        self.assertNotIn("verified_by", evidence)
        self.assertEqual(evidence["vision_review"]["verdict"], "uncertain")

    async def test_manual_edit_invalidates_vision_receipt(self) -> None:
        doc = _document()
        _outcome, _fake, doc = await self._run(doc, [{"verdict": "pass"}])
        evidence = doc["extensions"]["org.jiuzhang.editor"]["source_evidence"]
        self.assertEqual(evidence["verified_by"], "vision")
        doc["stem"] = doc["stem"] + "（教师改写）"
        source_evidence.stamp_document(doc)
        source_evidence.inspect_document(doc)
        self.assertTrue(evidence["stale"])
        self.assertNotIn("verified_by", evidence)
        self.assertEqual(evidence["previous_verification"]["verified_by"], "vision")


if __name__ == "__main__":
    unittest.main()
