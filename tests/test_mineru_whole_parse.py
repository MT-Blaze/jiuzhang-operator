"""MinerU 整卷 Markdown 一次拆题 + 后处理移植 + 插图归属修复（假模型，不出网）。

覆盖：
1. 参考项目 system prompt 契约（整卷一次拆题 / choices / fillin / cases / JSON）；
2. 后处理核心：解析泄漏截断、选项找回/合成、题型纠正、缺选项/缺图告警、答案静默净化；
3. 插图归属修复 R1/R2/R4 与 GEO 坐标仲裁；
4. 整卷一次调用（temperature=0.2 / json_object / max_tokens=65536 / 关闭思考）→ 后处理 → 契约映射；
5. MinerU 结果包 content_list → content_blocks/page_texts → `_run_whole` 落池挂图。
运行：``.venv/Scripts/python.exe -m unittest tests.test_mineru_whole_parse``
"""

from __future__ import annotations

try:
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:
    import sys as _sys
    import pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import asyncio
import io
import json
import re
import unittest
import zipfile
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from app.core.ingest.recognize import (mineru_extract, mineru_stitch, mineru_whole,
                                       shared as recognize_shared, whole_parse)
from app.core.ingest.reference import (figure_layout, figure_repair,
                                       parsing_pipeline, pdf_prompts)


class PromptAndClientTest(unittest.TestCase):
    def test_prompt_keeps_reference_core_rules(self) -> None:
        text = pdf_prompts.build_pdf_parse_system_prompt([], False, [])
        for token in ("\\begin{choices}", "\\fillin", "\\begin{cases}",
                      "【答案】", "【解析】", "[EXTRACTED_ORIGINAL]",
                      "严禁主动生成", '"questions"', "paper_question_no",
                      "referenced_images", "MATHBANK_PDF_PAGE"):
            self.assertIn(token, text)
        self.assertNotIn("__CURRICULUM__", text)
        with_answers = pdf_prompts.build_pdf_parse_system_prompt([], True, [])
        self.assertIn("自动推导生成", with_answers)

    def test_client_payload_supports_json_format_and_disable_thinking(self) -> None:
        from app.core.ai.platform.client import build_chat_payload
        user = {"role": "user", "content": "整卷 Markdown"}
        deepseek = build_chat_payload(
            "deepseek-v4.1-flash", "sys", user, 0.2, max_tokens=65536,
            base_url="https://api.deepseek.com/v1",
            response_format={"type": "json_object"}, disable_thinking=True,
            reasoning_effort="high")
        self.assertEqual(deepseek["response_format"], {"type": "json_object"})
        self.assertEqual(deepseek["max_tokens"], 65536)
        self.assertEqual(deepseek["thinking"], {"type": "disabled"})
        self.assertNotIn("reasoning_effort", deepseek)
        bailian = build_chat_payload(
            "qwen-plus", "sys", user, 0.2, base_url="https://dashscope.aliyuncs.com/v1",
            disable_thinking=True)
        self.assertIs(bailian["enable_thinking"], False)


class PostProcessRulesTest(unittest.TestCase):
    def test_sanitize_answers_clears_unmarked_and_keeps_original(self) -> None:
        questions = [
            {"answer_markdown": "[EXTRACTED_ORIGINAL]【答案】A"},
            {"answer_markdown": "【答案】B（模型自己算的）"},
        ]
        parsing_pipeline._sanitize_answers(questions, False)
        self.assertEqual(questions[0]["answer_markdown"], "【答案】A")
        self.assertEqual(questions[1]["answer_markdown"], "")
        self.assertTrue(questions[1].get("_answer_sanitized"))
        preserved = [{"answer_markdown": "【答案】A"}]
        parsing_pipeline._sanitize_answers(preserved, False, preserve_extracted_answers=True)
        self.assertEqual(preserved[0]["answer_markdown"], "【答案】A")
        generated = [{"answer_markdown": "【答案】B"}]
        parsing_pipeline._sanitize_answers(generated, True)
        self.assertEqual(generated[0]["answer_markdown"], "【答案】B")

    def test_truncate_ai_solution_when_source_has_no_solution(self) -> None:
        source = "1. 题干一\n2. 题干二\n【解析】原卷解析\n"
        questions = [
            {"paper_question_no": "1", "answer_markdown": "【答案】A\n\n【解析】AI 编造"},
            {"paper_question_no": "2", "answer_markdown": "【答案】B\n\n【解析】原卷解析"},
        ]
        parsing_pipeline.post_process_pdf_parsed_questions(
            questions, source_text=source, generate_answers_bool=False)
        self.assertEqual(questions[0]["answer_markdown"], "【答案】A")
        self.assertIn("原卷解析", questions[1]["answer_markdown"])

    def test_stem_leakage_moves_to_answer_and_promotes_choice_types(self) -> None:
        q = {
            "content": ("下列说法正确的是（ ）\nA. 甲\nB. 乙\nC. 丙\nD. 丁\n\n"
                        "【解析】甲、丙正确。"),
            "answer_markdown": "【答案】AC",
            "question_type": "single_choice",
            "paper_question_no": "1",
        }
        out = parsing_pipeline.post_process_pdf_parsed_questions([q], source_text="")
        item = out[0]
        self.assertNotIn("【解析】", item["content"])
        self.assertIn("甲、丙正确", item["answer_markdown"])
        self.assertIn("【答案】AC", item["answer_markdown"])
        self.assertEqual(item["question_type"], "multi_choice")

    def test_option_image_backfill_and_synthesis(self) -> None:
        from app.core.ingest.reference import parsing_structures as ps
        content = "题干（ ）\nA.\nB.\nC.\nD."
        filled, used = ps.backfill_choice_images(
            content, ["images/a.jpg", "images/b.jpg", "images/c.jpg", "images/d.jpg"],
            "single_choice")
        self.assertEqual(len(used), 4)
        for letter, url in zip("ABCD", used):
            self.assertIn("%s. ![](%s)" % (letter, url), filled)
        synthesized, used2 = ps.synthesize_image_choices(
            "看图选择（ ）", ["images/a.jpg", "images/b.jpg"], "single_choice")
        self.assertIn("A. ![](images/a.jpg)", synthesized)
        self.assertIn("B. ![](images/b.jpg)", synthesized)
        self.assertEqual(len(used2), 2)

    def test_missing_options_and_figures_are_flagged(self) -> None:
        source = ("1. 如图所示，则（ ）\nA. 1\nB. 2\nC. 3\nD. 4\n"
                  "![](images/a.jpg)\n![](images/b.jpg)\n")
        q = {
            "paper_question_no": "1", "question_type": "single_choice",
            "content": "如图所示，则（ ）\nA. 1\nB. 2",
            "answer_markdown": "【答案】A",
        }
        out = parsing_pipeline.post_process_pdf_parsed_questions([q], source_text=source)
        review = str(out[0].get("review") or "")
        self.assertIn("选项疑似缺失", review)
        self.assertIn("配图疑似缺失", review)

    def test_figure_repair_r2_r4_and_geo(self) -> None:
        r2 = {"question_type": "single_choice",
              "content": "如图 ![](images/a.jpg) 则（ ）\nA. 1\nB. 2",
              "answer_markdown": "【答案】A\n\n【解析】\n![](images/a.jpg)\n由题。",
              "image_paths": ["images/a.jpg"]}
        notes = figure_repair.repair_parsed_questions([r2])
        self.assertTrue(any("R2" in note for note in notes))
        self.assertNotIn("![](images/a.jpg)", r2["answer_markdown"])

        r4 = {"question_type": "single_choice",
              "content": "如图所示，则（ ）\nA. 1\nB. 2",
              "answer_markdown": "【答案】A\n\n【解析】见上",
              "image_paths": ["images/b.jpg"]}
        notes = figure_repair.repair_parsed_questions([r4])
        self.assertTrue(any("R4" in note for note in notes))
        self.assertIn("![](images/b.jpg)", r4["content"])

        blocks = [
            {"seq": 0, "type": "text", "text": "如图所示，则（）",
             "page_idx": 0, "bbox": [10, 10, 400, 40]},
            {"seq": 1, "type": "image", "img_path": "images/a.jpg",
             "page_idx": 0, "bbox": [10, 50, 200, 200]},
            {"seq": 2, "type": "text", "text": "A. 1 B. 2",
             "page_idx": 0, "bbox": [10, 210, 400, 240]},
            {"seq": 3, "type": "text", "text": "【答案】A 由题",
             "page_idx": 0, "bbox": [10, 250, 400, 280]},
        ]
        layout = figure_layout.build_figure_layout(
            blocks, {"images/a.jpg": "images/a.jpg"})
        geo_q = {"question_type": "single_choice",
                 "content": "如图所示，则（）\nA. 1\nB. 2",
                 "answer_markdown": "【答案】A\n\n【解析】由题。",
                 "image_paths": ["images/a.jpg"]}
        notes = figure_repair.repair_parsed_questions([geo_q], figure_layout=layout)
        self.assertTrue(any("GEO" in note and "题干" in note for note in notes))
        self.assertIn("![](images/a.jpg)", geo_q["content"])

    def test_r1_moves_leading_answer_images_into_empty_options(self) -> None:
        q = {"question_type": "single_choice",
             "content": "看图选择（ ）\nA.\nB.\nC.\nD.",
             "answer_markdown": ("【答案】A\n\n【解析】\n![](mineru_1_1.jpg)\n"
                                 "![](mineru_1_2.jpg)"),
             "image_paths": ["mineru_1_1.jpg", "mineru_1_2.jpg"]}
        notes = figure_repair.repair_parsed_questions([q])
        self.assertTrue(any("R1" in note for note in notes))
        self.assertIn("![] (mineru_1_1.jpg)".replace(" ", ""), q["content"])
        self.assertNotIn("mineru_1_1.jpg", q["answer_markdown"])

    def test_failsafe_assigns_page_image_and_inserts_into_content(self) -> None:
        q = {"paper_question_no": "1", "question_type": "single_choice",
             "content": "如图所示，则阴影面积为（ ）\nA. 1\nB. 2",
             "answer_markdown": "【答案】A\n\n【解析】由题。"}
        layout = [{"path": "images/a.jpg", "page_idx": 0,
                   "bbox": [0.1, 0.5, 0.5, 0.8]}]
        out = parsing_pipeline.post_process_pdf_parsed_questions(
            [q], source_text="1. 如图所示，则阴影面积为（ ） A.1 B.2",
            layout=layout, image_assets={"images/a.jpg": b"IMG"},
            page_texts=["1. 如图所示，则阴影面积为（ ） A.1 B.2"])
        item = out[0]
        self.assertEqual(item["image_paths"], ["images/a.jpg"])
        self.assertIn("![](images/a.jpg)", item["content"])
        self.assertIn("failsafe", item.get("_image_review") or [])
        self.assertEqual(item["_source_page"], 0)

    def test_table_block_is_not_used_as_failsafe_question_image(self) -> None:
        """B-237 第 9 题回归：同页 table 块的表格图不能当题图挂到邻题。"""
        q = {"paper_question_no": "9", "question_type": "multiple_choice",
             "content": "下列说法正确的是（ ）\nA. 甲\nB. 乙",
             "answer_markdown": "【答案】AB\n\n【解析】由题。"}
        layout = [{"path": "images/table_10.jpg", "type": "table",
                   "page_idx": 0, "bbox": [0.1, 0.2, 0.9, 0.6]}]
        out = parsing_pipeline.post_process_pdf_parsed_questions(
            [q], source_text="9. 下列说法正确的是（ ） A.甲 B.乙",
            layout=layout, image_assets={"images/table_10.jpg": b"IMG"},
            page_texts=["9. 下列说法正确的是（ ） A.甲 B.乙"])
        item = out[0]
        self.assertEqual(item.get("image_paths") or [], [])
        self.assertNotIn("table_10.jpg", item.get("content") or "")
        self.assertNotIn("failsafe", item.get("_image_review") or [])


class WholeParseAsyncTest(unittest.IsolatedAsyncioTestCase):
    def _binding(self):
        return SimpleNamespace(api_key="k", base_url="https://ai.test/v1",
                               model="mock", name="Mock", reasoning_effort="",
                               is_configured=True, task="solve")

    async def test_whole_markdown_is_sent_once_and_post_processed(self) -> None:
        markdown = (
            "## 一、选择题\n\n"
            "1. 已知 $x=1$，则 $x=$（ ）\nA. 1\nB. 2\nC. 3\nD. 4\n"
            "【答案】A\n【解析】由 $x=1$ 得。\n\n"
            "2. 下列说法正确的是（ ）\nA. 甲\nB. 乙\nC. 丙\nD. 丁\n"
            "【答案】AC\n【解析】甲丙正确。\n")
        calls: list[dict] = []

        async def fake_model(_binding, system, user, **_kwargs):
            calls.append({"system": system, "user": user})
            ids = iter(re.findall(r'<mathbank-math id="([^"]+)">', user))

            def obey(match):
                try:
                    return "[[%s]]" % next(ids)
                except StopIteration:
                    return match.group(0)

            rows = [
                {"content": re.sub(r"\$[^$]+\$", obey,
                                   "已知 $x=1$，则 $x=$（ ）\n\\begin{choices}"
                                   "\\item 1 \\item 2 \\item 3 \\item 4\\end{choices}"),
                 "answer_markdown": re.sub(
                     r"\$[^$]+\$", obey,
                     "[EXTRACTED_ORIGINAL]【答案】A\n\n【解析】由 $x=1$ 得。"),
                 "question_type": "single_choice", "paper_question_no": "1"},
                {"content": ("下列说法正确的是（ ）\n\\begin{choices}"
                             "\\item 甲 \\item 乙 \\item 丙 \\item 丁\\end{choices}"),
                 "answer_markdown": "[EXTRACTED_ORIGINAL]【答案】AC\n\n【解析】甲丙正确。",
                 "question_type": "single_choice", "paper_question_no": "2"},
            ]
            return {"content": json.dumps({"questions": rows}, ensure_ascii=False),
                    "usage": {"prompt_tokens": 2000, "completion_tokens": 600},
                    "cache": {"hit_tokens": 0, "miss_tokens": 2000},
                    "finish_reason": "stop", "model": "mock"}

        route: dict = {}
        with mock.patch.object(whole_parse, "catalog_data",
                               return_value={"modules": [], "difficulties": []}), \
                mock.patch.object(whole_parse, "_resolve_binding",
                                  return_value=self._binding()), \
                mock.patch.object(whole_parse, "_call_model", side_effect=fake_model):
            result = await whole_parse.parse_paper_text(
                markdown, route=route, label="B-WHOLE")
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(calls), 1, "整卷 Markdown 只调一次模型，不分 8 题块")
        # 公式先按参考项目 content_locks 加锁再送模型，公式原文在标签内保持可见。
        self.assertIn('<mathbank-math id="MBM_', calls[0]["user"])
        self.assertIn("$x=1$", calls[0]["user"])
        self.assertIn("\\begin{choices}", calls[0]["system"])
        self.assertIn("公式锁定协议", calls[0]["system"])
        questions = result["questions"]
        self.assertEqual(len(questions), 2)
        first, second = questions
        self.assertNotIn("\\begin{choices}", first["content"])
        self.assertIn("A. 1", first["content"])
        self.assertIn("B. 2", first["content"])
        self.assertEqual(first["answer_markdown"], "【答案】A\n\n【解析】由 $x=1$ 得。")
        self.assertEqual(second["question_type"], "multi_choice",
                         "答案 AC 且为选择题 → 强制改多选")
        self.assertEqual(result["answer_coverage"]["with_answer"], 2)
        self.assertEqual(route["stats"]["ai_usage"]["calls"], 1)
        self.assertEqual(route["stats"]["ai_backfill"]["strategy"],
                         "whole_markdown_single_call")

    async def test_unmarked_answer_is_cleared_and_warned(self) -> None:
        markdown = "1. 已知 $x=1$，求 $x$。\n"

        async def fake_model(_binding, _system, _user, **_kwargs):
            row = {"content": "已知 $x=1$，求 $x$。", "answer_markdown": "【答案】1",
                   "question_type": "detailed_answer", "paper_question_no": "1"}
            return {"content": json.dumps({"questions": [row]}, ensure_ascii=False),
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                    "cache": {"hit_tokens": 0, "miss_tokens": 100},
                    "finish_reason": "stop", "model": "mock"}

        with mock.patch.object(whole_parse, "catalog_data",
                               return_value={"modules": [], "difficulties": []}), \
                mock.patch.object(whole_parse, "_resolve_binding",
                                  return_value=self._binding()), \
                mock.patch.object(whole_parse, "_call_model", side_effect=fake_model):
            result = await whole_parse.parse_paper_text(markdown)
        self.assertTrue(result["ok"])
        self.assertEqual(result["questions"][0]["answer_markdown"], "")
        self.assertTrue(any("未标注原卷来源" in note for note in result["warnings"]))

    async def test_run_whole_uses_content_list_failsafe_and_attaches_stem_figure(self) -> None:
        image = Image.new("RGB", (200, 200), "white")
        for x in range(60, 140):
            image.putpixel((x, 60), (0, 0, 0))
            image.putpixel((x, 140), (0, 0, 0))
        for y in range(60, 140):
            image.putpixel((60, y), (0, 0, 0))
            image.putpixel((140, y), (0, 0, 0))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        png = buffer.getvalue()

        markdown = ("1. 如图所示，则长度为（ ）\nA. 1\nB. 2\nC. 3\nD. 4\n"
                    "【答案】A\n【解析】由题意可得正确选项为 A，故答案为 A。\n")
        outcome = {
            "ok": True, "markdown": markdown,
            "images": {"images/a.jpg": png},
            "layout": [{"path": "images/a.jpg", "page_idx": 0,
                        "bbox": [0.2, 0.2, 0.7, 0.8]}],
            "content_blocks": [
                {"type": "text", "text": "1. 如图所示，则长度为（ ）",
                 "page_idx": 0, "bbox": [10, 10, 900, 100], "seq": 0},
                {"type": "image", "img_path": "images/a.jpg",
                 "page_idx": 0, "bbox": [200, 200, 700, 800], "seq": 1},
            ],
            "page_texts": ["1. 如图所示，则长度为（ ）A. 1 B. 2 C. 3 D. 4"],
        }
        saved: list[tuple[dict, list]] = []

        def save(item, document, _batch_id, _origin, _failure=None, *, assets=None):
            saved.append((document, list(assets or [])))
            return True

        async def fake_model(_binding, _system, _user, **_kwargs):
            row = {"content": "如图所示，则长度为（ ）\nA. 1\nB. 2\nC. 3\nD. 4",
                   "answer_markdown": "[EXTRACTED_ORIGINAL]【答案】A\n\n【解析】由题意可得正确选项为 A，故答案为 A。",
                   "question_type": "single_choice", "paper_question_no": "1"}
            return {"content": json.dumps({"questions": [row]}, ensure_ascii=False),
                    "usage": {"prompt_tokens": 900, "completion_tokens": 200},
                    "cache": {"hit_tokens": 0, "miss_tokens": 900},
                    "finish_reason": "stop", "model": "mock"}

        items = [{"id": "p1", "page_no": 1,
                  "question": {"stem": "旧题干", "source": {"question_no": "1"}}}]
        binding = SimpleNamespace(base_url="https://mineru.test", api_key="k",
                                  model="mineru")
        route: dict = {}
        with mock.patch.object(mineru_extract, "extract_batch",
                               return_value=[outcome]), \
                mock.patch.object(mineru_whole.ai_backfill, "mode", return_value="ai"), \
                mock.patch.object(whole_parse, "catalog_data",
                                  return_value={"modules": [], "difficulties": []}), \
                mock.patch.object(whole_parse, "_resolve_binding",
                                  return_value=self._binding()), \
                mock.patch.object(whole_parse, "_call_model", side_effect=fake_model), \
                mock.patch.object(recognize_shared, "save_back", side_effect=save), \
                mock.patch.object(mineru_whole, "region_anchors", return_value={}):
            result = await mineru_whole._run_whole(
                "B-IMG", items, [0], binding, route, None,
                {"ok": True, "name": "原卷.pdf", "data": b"%PDF", "pages": 1})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["filled"], 1)
        document, assets = saved[0]
        self.assertIn("![](asset://img_fig_stem_1_0)", document["stem"])
        self.assertIn({"id": "img_fig_stem_1_0", "role": "stem", "uri": ""},
                      document.get("images") or [])
        self.assertEqual([row["id"] for row in assets], ["img_fig_stem_1_0"])
        self.assertEqual((document.get("answer") or {}).get("final"), "A")
        self.assertIn("正确选项为", str(document.get("solution") or ""))
        self.assertEqual(route["ai_backfill"]["strategy"], "whole_markdown_single_call")
        self.assertEqual(route["ai_backfill"]["calls"], 1)
        self.assertTrue(route["mineru_figure_crops"]["refs"] >= 1)


class MineruPackageContentTest(unittest.TestCase):
    def test_content_list_yields_content_blocks_and_page_texts(self) -> None:
        from app.core.ingest.recognize import mineru_download
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("full.md", "1. 甲\n![](images/a.jpg)\n")
            archive.writestr("images/a.jpg", b"\x89PNG\r\n\x1a\nimg")
            archive.writestr("content_list.json", json.dumps([
                {"type": "text", "text": "1. 甲", "page_idx": 0,
                 "bbox": [0, 0, 500, 100]},
                {"type": "image", "img_path": "images/a.jpg", "page_idx": 0,
                 "bbox": [10, 20, 300, 400]},
                {"type": "text", "text": "2. 乙", "page_idx": 1,
                 "bbox": [0, 0, 500, 100]},
            ]))
        outcome = mineru_download.download_markdown(
            "https://m/zip", sleep=lambda _s: None,
            fetch=lambda *_args: buffer.getvalue())
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(len(outcome["content_blocks"]), 3)
        self.assertEqual([row["page_idx"] for row in outcome["content_blocks"]],
                         [0, 0, 1])
        self.assertIn("1. 甲", outcome["page_texts"][0])
        self.assertIn("2. 乙", outcome["page_texts"][1])

    def test_chunk_stitch_shifts_content_blocks_and_page_texts(self) -> None:
        chunks = [{"page_start": 1, "page_end": 2, "pages": 2},
                  {"page_start": 3, "page_end": 4, "pages": 2}]
        outcomes = [
            {"ok": True, "markdown": "1. 甲", "images": {"images/a.jpg": b"A"},
             "layout": [], "content_blocks": [
                 {"type": "text", "text": "1. 甲", "page_idx": 0, "seq": 0}],
             "page_texts": ["1. 甲", ""]},
            {"ok": True, "markdown": "3. 丙", "images": {"images/b.jpg": b"B"},
             "layout": [], "content_blocks": [
                 {"type": "image", "img_path": "images/b.jpg", "page_idx": 0,
                  "seq": 0}],
             "page_texts": ["3. 丙", ""]},
        ]
        result = mineru_stitch.stitch_outcomes(chunks, outcomes)
        self.assertTrue(result["ok"], result)
        self.assertEqual([row["page_idx"] for row in result["content_blocks"]],
                         [0, 2])
        self.assertEqual(result["content_blocks"][1]["img_path"],
                         "images/c2_b.jpg")
        self.assertEqual(len(result["page_texts"]), 4)
        self.assertEqual(result["page_texts"][2], "3. 丙")


class AnswerSplitAndTruncateTest(unittest.TestCase):
    def test_truncate_keeps_ai_solution_when_source_has_any_solution_area(self) -> None:
        """B-222 第 17/18 题回归：整卷 Markdown 重复两遍、解析块没带题号，
        原文整体有解析区时不能因为某题命中的试卷版段没有解析标记就把 AI 抽出的解析裁掉。"""
        from app.core.ingest.reference import parsing_structures as ps

        source = ("17. 数列题题干\n\n18. 椭圆题题干\n\n"
                  "17. 数列题题干\n\n17. 【解析】Q17 的解析过程\n\n"
                  "18. 椭圆题题干\n\n18. 【解析】Q18 的解析过程\n")
        questions = [{"paper_question_no": "17",
                      "answer_markdown": "【答案】见解析\n\n【解析】Q17 的解析过程"},
                     {"paper_question_no": "18",
                      "answer_markdown": "【答案】见解析\n\n【解析】Q18 的解析过程"}]
        out = ps.truncate_ai_solutions(questions, source, False)
        self.assertIn("Q17 的解析过程", out[0]["answer_markdown"])
        self.assertIn("Q18 的解析过程", out[1]["answer_markdown"])

    def test_truncate_still_strips_when_source_has_no_solution_marker(self) -> None:
        from app.core.ingest.reference import parsing_structures as ps

        source = "1. 题干\n\n【答案】C\n"
        questions = [{"paper_question_no": "1",
                      "answer_markdown": "【答案】C\n\n【解析】模型编的解析"}]
        out = ps.truncate_ai_solutions(questions, source, False)
        self.assertEqual(out[0]["answer_markdown"], "【答案】C")

    def test_split_answer_fields_keeps_multiline_subanswers(self) -> None:
        """B-223 第 15 题回归：【答案】(1)…\\n\\n(2)… 多行小问答案不能只留第一行。"""
        answer, solution = whole_parse._split_answer_fields(
            "【答案】(1) $\\frac{n}{2n+1}$\n\n(2) $b_n=2^n$\n\n【解析】裂项相消。",
            "detailed_answer")
        self.assertIn("(1)", answer)
        self.assertIn("(2)", answer)
        self.assertIn("裂项相消", solution)
        self.assertNotIn("【解析】", solution)

    def test_split_answer_fields_multiline_answer_without_solution_marker(self) -> None:
        answer, solution = whole_parse._split_answer_fields(
            "【答案】(1) $\\frac{1}{2}$\n\n(2) $4$", "detailed_answer")
        self.assertIn("(2) $4$", answer)
        self.assertEqual(solution, "")


if __name__ == "__main__":
    unittest.main()
