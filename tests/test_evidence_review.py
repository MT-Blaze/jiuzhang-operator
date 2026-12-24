"""原页证据复核回归（第一批）：疑点规则、裁剪、VLM 复核、落库/重跑/取消/跳过。

运行：``.venv/Scripts/python.exe -m unittest tests.test_evidence_review``

全程临时工作区 + mock 视觉模型（不联网、不碰真实 data/）：
- 本地疑点规则覆盖公式、答案/选项、配图归属与 route 失败账；
- 原页裁剪从 pending_assets 页图裁疑点区域并持久化，SVG 页退回文字提示；
- 复核结果落 ``evidence_reviews``（v15），只报不改，题目文档逐字不变；
- 无视觉模型/超时/超预算/取消一律 skipped/warning，不阻断批次；
- 重跑替换旧证据、手工改后单题重核、清除回收裁剪图、接口读形状。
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
import io
import json
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from app.core import config  # noqa: E402
from app.core.pending import assets, db  # noqa: E402
from app.core.pending import service as pending_service  # noqa: E402
from app.core.ingest.evidence import (  # noqa: E402
    crops as evidence_crops, findings as evidence_findings,
    prompt as evidence_prompt, runner as evidence_runner,
    store as evidence_store)


def _doc(number: int = 3, *, stem: str | None = None, answer: str = "A",
         solution: str = "由 $x=1$ 可得。", options: list | None = None,
         type_: str = "single_choice", images: list | None = None) -> dict:
    text = stem if stem is not None else "第 %d 题：已知 $x+1=2$，求 $x$ 的值。" % number
    if options is None:
        options = [{"key": "A", "content": "1"}, {"key": "B", "content": "2"},
                   {"key": "C", "content": "3"}, {"key": "D", "content": "4"}]
    document = {
        "type": type_, "stem_key": "s_" + uuid.uuid4().hex, "prompt": "",
        "stem": text, "difficulty": "L2", "options": options,
        "answer": {"kind": "choice" if type_ != "fill_blank" else "text",
                   "choice_keys": [answer] if type_ != "fill_blank" else [],
                   "final": answer},
        "solution": solution,
        "source": {"question_no": str(number)},
    }
    if images is not None:
        document["images"] = images
    return document


def _binding() -> SimpleNamespace:
    return SimpleNamespace(is_configured=True, model="fake-vl", api_key="k",
                           base_url="https://fake.test/v1", name="FakeVL")


class FakeClient:
    def __init__(self, verdict: str = "mismatch", suggestion: str = r"求 $\frac{1}{2}$ 的值",
                 error: Exception | None = None) -> None:
        self.calls: list[dict] = []
        self.verdict = verdict
        self.suggestion = suggestion
        self.error = error

    async def chat_completion(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        content = json.dumps({
            "observed": "原页分母为 2",
            "verdict": self.verdict,
            "suggestion": self.suggestion if self.verdict == "mismatch" else "",
            "evidence": "原页可见分母 2",
            "reason": "对照原页判断",
        }, ensure_ascii=False)
        return {"content": content, "finish_reason": "stop",
                "usage": {"prompt_tokens": 10, "completion_tokens": 5}}


class DetectionTest(unittest.TestCase):
    def test_formula_rules_cover_gap_denominator_and_unbalanced(self) -> None:
        text = (r"求 [公式结构待核对] 的值，且 $\frac{1}{}$、$\dfrac{}{2}$、$\frac{1}$、"
                r"\text{?} 与 $\left( x$ 都不成对 " + "\x00")
        kinds = {row["kind"] for row in evidence_findings.detect_document(
            _doc(1, stem=text))}
        for expected in ("formula_placeholder", "formula_denominator",
                         "formula_missing_arg", "formula_bad_math",
                         "formula_unbalanced", "corrupt_char"):
            self.assertIn(expected, kinds)
        self.assertEqual(evidence_findings.fraction_problems(r"$\frac{\frac{1}{2}}{3}$"), [])
        self.assertEqual(evidence_findings.unbalanced_math(r"$\left( x \right)$"), [])
        self.assertTrue(evidence_findings.unbalanced_math(r"\begin{cases} x"))

    def test_answer_option_and_quality_rules(self) -> None:
        wrong = _doc(2, answer="E")
        kinds = {row["kind"] for row in evidence_findings.detect_document(wrong)}
        self.assertIn("answer_option_mismatch", kinds)

        missing = _doc(3, options=[{"key": "A", "content": ""},
                                   {"key": "B", "content": ""}])
        kinds = {row["kind"] for row in evidence_findings.detect_document(missing)}
        self.assertIn("option_missing", kinds)

        fill_empty = _doc(4, type_="fill_blank", answer="", solution="")
        found = evidence_findings.detect_document(fill_empty)
        self.assertIn("answer_empty", {row["kind"] for row in found})

        bad_answer = _doc(5, answer="A", solution=r"\frac{1}{3} ]u[2,+0]")
        kinds = {row["kind"] for row in evidence_findings.detect_document(bad_answer)}
        self.assertIn("answer_quality", kinds)

        placeholder = _doc(6, stem="已知，求的值", solution="[无法辨认]")
        found = evidence_findings.detect_document(placeholder)
        self.assertIn("missing_variable", {row["kind"] for row in found})
        self.assertIn("answer_placeholder", {row["kind"] for row in found})

    def test_figure_attribution_rules(self) -> None:
        document = _doc(7, stem=(
            "如图 [插图待补: 图1]，已知 ![](asset://img_missing) "
            "与相对路径 ![](images/x.png)，求 $x$。"))
        document["images"] = [
            {"id": "img_orphan", "role": "stem", "uri": "/static/pending/pimg_ok.png",
             "bbox": [0.1, 0.2, 1.5, 0.4]},
            {"id": "img_bad_uri", "role": "solution", "uri": "file:///tmp/a.png"},
        ]
        found = evidence_findings.detect_document(document)
        kinds = {row["kind"] for row in found}
        for expected in ("figure_placeholder", "figure_ref_missing",
                         "figure_uri_invalid", "figure_bbox_invalid",
                         "figure_detached"):
            self.assertIn(expected, kinds)
        placeholder = next(row for row in found if row["kind"] == "figure_placeholder")
        self.assertEqual(placeholder["meta"]["slot"], "图1")

    def test_route_signals_and_selection_cap(self) -> None:
        route = {
            "missing_question_nos": [2],
            "failures": [
                {"code": "whole_not_recognized", "reason": "整卷 Markdown 没认出第 1 题",
                 "question_no": 1, "page_no": 1, "step": "识别·MinerU（整卷）"},
                {"code": "whole_answer_missing", "reason": "答案为空", "question_no": 2},
                {"code": "guard_x", "reason": "题号链异常", "step": "自动切题·P1"},
            ],
            "mineru_pages_rejected": [{"page": 3, "issues": ["unknown_type"]}],
            "mineru_bundle_validation": {"ok": False, "status": "mismatch",
                                         "reason": "原件像素不一致"},
            "mineru_figure_crops": {"cropped": 1, "fallback": 2, "invalid_bbox": 1},
        }
        items = [{"id": "p1", "page_no": 1, "question": _doc(1)},
                 {"id": "p2", "page_no": 2, "question": _doc(2)}]
        found = evidence_findings.detect_route(route, items)
        kinds = {row["kind"] for row in found}
        for expected in ("whole_missing", "answer_empty", "guard_alert",
                         "page_rejected", "mineru_bundle_untrusted",
                         "figure_crop_fallback"):
            self.assertIn(expected, kinds)
        first = next(row for row in found if row["kind"] == "whole_missing"
                     and row["question_no"] == "1")
        self.assertEqual(first["pending_id"], "p1")
        selected = evidence_findings.select_findings(
            [{"pending_id": "p%d" % (i // 10), "score": i, "kind": "k%d" % i}
             for i in range(40, 0, -1)], per_item=2, total=5)
        self.assertEqual(len(selected), 5)
        counts: dict[str, int] = {}
        for row in selected:
            counts[row["pending_id"]] = counts.get(row["pending_id"], 0) + 1
        self.assertTrue(all(value <= 2 for value in counts.values()))
        self.assertEqual(selected[0]["score"], 40)

    def test_prompt_parse_is_conservative(self) -> None:
        good = evidence_prompt.parse_response(
            '```json\n{"observed":"1/2","verdict":"mismatch","suggestion":"$\\\\frac{1}{2}$",'
            '"evidence":"原页","reason":"分母不同"}\n```')
        self.assertEqual(good["verdict"], "mismatch")
        self.assertIn(r"\frac{1}{2}", good["suggestion"])
        uncertain = evidence_prompt.parse_response(
            '{"observed":"","verdict":"uncertain","suggestion":"乱猜","evidence":"","reason":"模糊"}')
        self.assertEqual(uncertain["suggestion"], "")
        self.assertIsNone(evidence_prompt.parse_response(
            '{"verdict":"maybe","suggestion":"x"}'))
        self.assertIsNone(evidence_prompt.parse_response("not json"))


class EvidenceCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._saved = (os.environ.get("JZO_DATA_DIR"), config.settings.workspace_id)
        os.environ["JZO_DATA_DIR"] = self.tmp.name
        config.settings.workspace_id = None
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        if self._saved[0] is None:
            os.environ.pop("JZO_DATA_DIR", None)
        else:
            os.environ["JZO_DATA_DIR"] = self._saved[0]
        config.settings.workspace_id = self._saved[1]
        self.tmp.cleanup()

    def _page(self, *, svg: bool = False, regions: list | None = None) -> dict:
        if svg:
            raw = b'<svg xmlns="http://www.w3.org/2000/svg" width="200" height="300"><rect width="10" height="10"/></svg>'
            name = assets.write_generated_asset(raw, "image/svg+xml")
        else:
            image = Image.new("RGB", (600, 800), "white")
            for x in range(100, 400):
                for y in range(150, 420):
                    image.putpixel((x, y), (10, 20, 30))
            buffer = io.BytesIO()
            image.save(buffer, format="PNG")
            name = assets.write_generated_asset(buffer.getvalue(), "image/png")
        entry = {"name": name, "uri": "/static/pending/" + name, "page": 1,
                 "width": 600, "height": 800}
        if regions is not None:
            entry["regions"] = regions
        return entry

    def _batch(self, document: dict | None = None, *, svg: bool = False,
               regions: list | None = None) -> tuple[str, str]:
        page = self._page(svg=svg, regions=regions)
        result = pending_service.save_draft(
            [{"question": document or _doc(), "page_no": 1}],
            source_name="原卷.pdf", origin="ingest", page_images=[page])
        return result["batch_id"], result["saved_ids"][0]


class CropsAndStoreTest(EvidenceCase):
    def test_crops_from_page_image_and_svg_fallback(self) -> None:
        page = self._page()
        finding = {"page_no": 1, "bbox": [0.1, 0.1, 0.7, 0.6], "kind": "formula_placeholder"}
        prepared = evidence_crops.prepare_crops([page], finding, pending_id="p_x")
        self.assertTrue(prepared["ok"], prepared)
        self.assertEqual(len(prepared["crops"]), 2)
        focus = prepared["crops"][0]
        self.assertGreater(focus["bbox"][0], 0.0)
        self.assertLess(focus["bbox"][0], 0.1)
        self.assertGreater(focus["bbox"][1], 0.0)
        self.assertLess(focus["bbox"][1], 0.1)
        self.assertTrue((Path(self.tmp.name) / "pending_assets" / focus["name"]).is_file())
        urls = evidence_crops.data_urls(prepared["crops"])
        self.assertEqual(len(urls), 2)
        self.assertTrue(urls[0].startswith("data:image/"))

        svg_page = self._page(svg=True)
        prepared = evidence_crops.prepare_crops([svg_page], finding, pending_id="p_x")
        self.assertFalse(prepared["ok"])
        self.assertEqual(prepared["reason"], "svg_page")
        self.assertFalse(evidence_crops.prepare_crops([], finding)["ok"])

        region_page = self._page(regions=[
            {"no": 1, "pending_id": "p_y", "x": 100, "y": 150, "w": 300, "h": 270}])
        prepared = evidence_crops.prepare_crops(
            [region_page], {"page_no": 1, "bbox": None}, pending_id="p_y")
        self.assertTrue(prepared["ok"])
        self.assertGreater(prepared["crops"][0]["bbox"][0], 0.1)
        self.assertLess(prepared["crops"][0]["bbox"][0], 100.0 / 600.0)
        self.assertLess(prepared["crops"][0]["bbox"][2], 0.8)

    def test_schema_v14_migrates_to_v15_evidence_table(self) -> None:
        con = db.connect()
        self.assertEqual(int(con.execute("PRAGMA user_version").fetchone()[0]), 15)
        self.assertIn("evidence_reviews", db._table_names(con))
        con.execute("DROP TABLE evidence_reviews")
        con.execute("PRAGMA user_version = 14")
        con.commit()
        con.close()
        con = db.connect()
        try:
            self.assertEqual(int(con.execute("PRAGMA user_version").fetchone()[0]), 15)
            self.assertIn("evidence_reviews", db._table_names(con))
        finally:
            con.close()

    def test_store_roundtrip_decision_and_crop_cleanup(self) -> None:
        batch_id, pending_id = self._batch()
        crop_name = assets.write_pending_asset(b"PNG-CROP-BYTES", "image/png")
        finding = {
            "pending_id": pending_id, "question_no": "3", "field": "stem",
            "kind": "formula_placeholder", "severity": "warn", "score": 90,
            "original_excerpt": "[公式待核对]", "current_text": "题干", "reason": "占位",
            "page_no": 1, "bbox": None, "meta": {"x": 1},
        }
        run_id = evidence_store.new_run_id()
        ids = evidence_store.insert_findings(batch_id, run_id, [finding])
        updated = evidence_store.update_finding(
            ids[0], status="mismatch", suggestion="新文本", evidence="原页",
            reason="不同", crops=[{"name": crop_name, "uri": "/static/pending/" + crop_name}],
            model="fake")
        self.assertEqual(updated["status"], "mismatch")
        self.assertEqual(updated["suggestion"], "新文本")
        self.assertEqual(evidence_store.summary(batch_id)["mismatched"], 1)
        decided = evidence_store.set_decision(ids[0], "adopted")
        self.assertEqual(decided["decision"], "adopted")
        with self.assertRaises(service_error()):
            evidence_store.set_decision(ids[0], "unknown")
        cleared = evidence_store.clear_batch(batch_id)
        self.assertEqual(cleared["cleared"], 1)
        self.assertEqual(cleared["crops_removed"], 1)
        self.assertFalse((Path(self.tmp.name) / "pending_assets" / crop_name).exists())


def service_error():
    return pending_service.PendingError


class ReviewFlowTest(EvidenceCase):
    def test_review_batch_mismatch_stores_evidence_without_touching_document(self) -> None:
        batch_id, pending_id = self._batch(_doc(
            3, stem=r"第 3 题：求 $\frac{1}{}$ 的值 [公式待核对]，已知 $x>0$。"))
        before = json.dumps(pending_service.get_pending(pending_id)["question"],
                            ensure_ascii=False, sort_keys=True)
        client = FakeClient()
        result = evidence_runner.review_batch(batch_id, binding=_binding(), client=client)
        self.assertEqual(len(client.calls), 2)
        self.assertTrue(all(call["images"] for call in client.calls))
        self.assertEqual(result["summary"]["checked"], 2)
        self.assertEqual(result["summary"]["mismatched"], 2)
        self.assertEqual(result["summary"]["skipped"], 0)
        rows = result["items"]
        self.assertTrue(all(row["status"] == "mismatch" for row in rows))
        self.assertTrue(all(row["suggestion"] for row in rows))
        self.assertTrue(all(row["crops"] for row in rows))
        self.assertIn("[公式待核对]", json.dumps(rows, ensure_ascii=False))
        after = json.dumps(pending_service.get_pending(pending_id)["question"],
                           ensure_ascii=False, sort_keys=True)
        self.assertEqual(before, after, "证据只报不改：题目正文必须逐字不动")
        route = pending_service.list_batch_questions(batch_id)["route"]
        self.assertEqual(route["evidence_review"]["mismatched"], 2)
        payload = evidence_runner.batch_payload(batch_id)
        self.assertEqual(payload["summary"]["checked"], 2)
        self.assertEqual(payload["items"][0]["crops"][0]["uri"][:16], "/static/pending/")
        item_payload = evidence_runner.item_payload(pending_id)
        self.assertEqual(len(item_payload["items"]), 2)

    def test_match_uncertain_and_cancel_budget_behavior(self) -> None:
        batch_id, _pending_id = self._batch(_doc(
            3, stem=r"求 $\frac{1}{}$ 的值 [公式待核对]。"))
        client = FakeClient(verdict="match")
        result = evidence_runner.review_batch(batch_id, binding=_binding(), client=client)
        self.assertEqual(result["summary"]["matched"], 2)
        self.assertEqual(result["summary"]["mismatched"], 0)
        self.assertEqual(len(result["items"]), 2)

        token = evidence_runner.CancelToken()
        token.cancel()
        client2 = FakeClient()
        cancelled = evidence_runner.review_batch(
            batch_id, binding=_binding(), client=client2, token=token)
        self.assertEqual(len(client2.calls), 0)
        self.assertEqual(cancelled["summary"]["status"], "cancelled")
        self.assertTrue(all(row["status"] == "cancelled" for row in cancelled["items"]))

        with mock.patch.dict(os.environ, {"JZO_EVIDENCE_MAX_CALLS": "1"}):
            capped = evidence_runner.review_batch(
                batch_id, binding=_binding(), client=FakeClient())
        self.assertEqual(capped["summary"]["checked"], 1)
        self.assertEqual(capped["summary"]["skipped"], 1)
        self.assertTrue(any("上限" in row["reason"] for row in capped["items"]
                            if row["status"] == "skipped"))

    def test_no_vision_model_skips_gracefully_and_queue_records_warning(self) -> None:
        batch_id, pending_id = self._batch(_doc(
            3, stem=r"求 $\frac{1}{}$ 的值 [公式待核对]。"))
        result = evidence_runner.review_batch(batch_id, binding=None, client=None)
        self.assertEqual(result["summary"]["checked"], 0)
        self.assertEqual(result["summary"]["skipped"], 2)
        self.assertIn("视觉识别(OCR)", result["summary"]["reason"])
        self.assertTrue(all(row["status"] == "skipped" for row in result["items"]))
        self.assertIn("视觉识别(OCR)",
                      pending_service.list_batch_questions(batch_id)["route"]
                      ["evidence_review"]["reason"])
        # 清掉后再验证自动挂接：无模型只写 route 跳过诊断，不建后台线程。
        evidence_store.clear_batch(batch_id)
        pending_service.set_batch_route(batch_id, {})
        queued = evidence_runner.queue_batch(batch_id)
        self.assertFalse(queued)
        summary = pending_service.list_batch_questions(batch_id)["route"].get("evidence_review")
        self.assertEqual(summary["status"], "skipped")
        self.assertGreaterEqual(summary["skipped"], 1)
        self.assertIn("视觉识别(OCR)", summary["reason"])
        self.assertEqual(pending_service.get_pending(pending_id)["id"], pending_id)

    def test_vision_timeout_or_error_is_skipped_not_batch_failure(self) -> None:
        batch_id, _pending_id = self._batch(_doc(
            3, stem=r"求 $\frac{1}{}$ 的值 [公式待核对]。"))
        result = evidence_runner.review_batch(
            batch_id, binding=_binding(),
            client=FakeClient(error=TimeoutError("timed out")))
        self.assertEqual(result["summary"]["checked"], 0)
        self.assertEqual(result["summary"]["skipped"], 2)
        self.assertTrue(all("timed out" in row["reason"] for row in result["items"]))
        self.assertTrue(pending_service.list_batch_questions(batch_id)["items"])

    def test_svg_page_returns_text_only_hint(self) -> None:
        batch_id, _pending_id = self._batch(
            _doc(3, stem=r"求 $\frac{1}{}$ 的值 [公式待核对]。"), svg=True)
        client = FakeClient()
        result = evidence_runner.review_batch(batch_id, binding=_binding(), client=client)
        self.assertEqual(len(client.calls), 0)
        self.assertEqual(result["summary"]["checked"], 0)
        self.assertTrue(all(row["status"] == "text_only" for row in result["items"]))
        self.assertTrue(all("SVG" in row["reason"] for row in result["items"]))
        self.assertEqual(result["summary"]["skipped"], 2)

    def test_manual_item_rerun_replaces_and_clear_recovers(self) -> None:
        batch_id, pending_id = self._batch(_doc(3, stem="普通题干 $x+1=2$。"))
        first = evidence_runner.review_batch(batch_id, binding=_binding(), client=FakeClient())
        self.assertEqual(first["summary"]["findings"], 0)
        # 老师改题后出现疑点：存回同一 pending 行，再单题重核。
        pending_service.save_draft(
            [{"pending_id": pending_id,
              "question": _doc(3, stem=r"改写后 $\frac{1}{}$ [公式待核对]。")}],
            batch_id=batch_id)
        item_result = evidence_runner.review_item(
            pending_id, binding=_binding(), client=FakeClient())
        self.assertEqual(item_result["summary"]["checked"], 2)
        self.assertEqual(len(evidence_store.list_item(pending_id)), 2)
        self.assertGreaterEqual(item_result["batch_summary"]["checked"], 2)
        crops = [crop["name"] for row in evidence_store.list_item(pending_id)
                 for crop in row["crops"]]
        self.assertTrue(any((Path(self.tmp.name) / "pending_assets" / name).is_file()
                            for name in crops))
        cleared = evidence_store.clear_batch(batch_id)
        self.assertEqual(cleared["cleared"], 2)
        self.assertEqual(evidence_store.list_item(pending_id), [])
        self.assertFalse(any((Path(self.tmp.name) / "pending_assets" / name).exists()
                             for name in crops))

    def test_route_signals_are_reviewed_and_api_shape(self) -> None:
        batch_id, _pending_id = self._batch(_doc(3, stem=r"求 $\frac{1}{}$ 的值。"))
        pending_service.set_batch_route(batch_id, {
            "mineru_pages_rejected": [{"page": 1, "issues": ["unknown_type"]}],
            "missing_question_nos": [3],
        })
        client = FakeClient(verdict="uncertain")
        result = evidence_runner.review_batch(batch_id, binding=_binding(), client=client)
        kinds = {row["kind"] for row in result["items"]}
        self.assertIn("page_rejected", kinds)
        self.assertIn("whole_missing", kinds)
        self.assertTrue(all(row["status"] == "uncertain" for row in result["items"]))

        from app.api import evidence as evidence_api
        payload = evidence_api.evidence_batch(batch_id)
        self.assertEqual(payload["batch_id"], batch_id)
        self.assertIn("summary", payload)
        self.assertIn("items", payload)
        rerun = asyncio.run(evidence_api.evidence_batch_rerun(batch_id))
        self.assertIn("summary", rerun)
        cleared = evidence_api.evidence_batch_clear(batch_id)
        self.assertEqual(cleared["batch_id"], batch_id)
        self.assertEqual(evidence_store.list_batch(batch_id), [])


if __name__ == "__main__":
    unittest.main()
