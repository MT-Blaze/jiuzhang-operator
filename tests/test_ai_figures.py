"""云端 AI OCR 配图：figures 解析、千分比裁图、纯图选项与落盘改写。

运行：``.venv/Scripts/python.exe -m unittest tests.test_ai_figures``
"""

from __future__ import annotations

try:  # 录题后端已迁入插件：把模块名挂回历史路径供断言复用
    from tests import editor_v2_support  # noqa: F401
except ModuleNotFoundError:  # 直接按脚本路径运行时补一次仓库根
    import sys as _sys, pathlib as _path
    _sys.path.insert(0, str(_path.Path(__file__).resolve().parents[1]))
    from tests import editor_v2_support  # noqa: F401

import base64
import io
import sqlite3
import threading
import time
import unittest
from pathlib import Path

from app.core.ai.recognition import recognize as ai_recognize
from app.core.ai.recognition import type_guard
from app.core.ingest.recognize import shared as recognize_shared
from tests import data_isolation


def _png_data_url() -> str:
    """200×100 四象限图：色块居中且宽度不足 85%，不会被外扩逻辑误认成框线。"""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (200, 100), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((20, 8, 80, 43), fill=(255, 0, 0))
    draw.rectangle((120, 8, 180, 43), fill=(0, 255, 0))
    draw.rectangle((20, 57, 80, 92), fill=(0, 0, 255))
    draw.rectangle((120, 57, 180, 92), fill=(255, 255, 0))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


PNG = _png_data_url()


def _pixel_at(data_url: str, fx: float, fy: float) -> tuple[int, int, int]:
    """按裁片相对位置取像素：色块居中且裁边会外扩，用比例点证明 bbox 落区。"""
    from PIL import Image

    _head, payload = str(data_url).split(",", 1)
    image = Image.open(io.BytesIO(base64.b64decode(payload + "===")))
    width, height = image.width, image.height
    return image.convert("RGB").getpixel(
        (min(width - 1, int(width * fx)), min(height - 1, int(height * fy))))


def _center_pixel(data_url: str) -> tuple[int, int, int]:
    """兼容旧调用：等同相对位置 (0.5, 0.5)。"""
    return _pixel_at(data_url, 0.5, 0.5)


def _document() -> dict:
    return {
        "type": "single_choice",
        "difficulty": "L2",
        "stem": "如图，求阴影部分面积{{fig:F1}}（  ）",
        "options": [
            {"key": "A", "content": "1"},
            {"key": "B", "content": "选项 B{{fig:F2}}"},
        ],
        "answer": "B",
        "solution": "由图{{fig:F3}}可知，选 B。",
        "figures": [
            {"id": "F1", "role": "stem", "bbox": [0, 0, 500, 500]},
            {"id": "F2", "role": "option", "option_key": "B",
             "bbox": [500, 0, 1000, 500]},
            {"id": "F3", "role": "solution", "bbox": [0, 500, 500, 1000]},
        ],
    }


class FigureNormalizeTest(unittest.TestCase):
    def test_01_three_roles_are_cropped_and_placed(self) -> None:
        warnings: list[str] = []
        assets: list[dict] = []
        question = ai_recognize.normalize_question(
            _document(), {}, warnings, images=[PNG], figure_assets=assets)
        self.assertEqual(warnings, [])
        self.assertEqual(len(assets), 3)
        self.assertTrue(all(item["data_url"].startswith("data:image/png;base64,")
                            for item in assets))
        # 四象限夹具：颜色证明千分比 bbox 是从原图对应区域裁下来的。
        self.assertEqual(
            [_pixel_at(item["data_url"], fx, fy) for item, (fx, fy) in zip(
                assets, ((0.3, 0.25), (0.5, 0.25), (0.4, 0.75)))],
            [(255, 0, 0), (0, 255, 0), (0, 0, 255)])
        images = {image["id"]: image for image in question["images"]}
        self.assertEqual(len(images), 3)
        self.assertEqual(images["img_fig_1_f1"]["role"], "stem")
        # 单选项配图 + 其余选项无图 + 题干「如图」→ 改判题干图（新规则）。
        self.assertEqual(images["img_fig_2_f2"]["role"], "stem")
        self.assertNotIn("option_key", images["img_fig_2_f2"])
        self.assertEqual(images["img_fig_3_f3"]["role"], "solution")
        self.assertIn("![](asset://img_fig_1_f1)", question["stem"])
        self.assertIn("![](asset://img_fig_2_f2)", question["stem"])
        self.assertIn("![](asset://img_fig_3_f3)", question["solution"])
        option_b = [item for item in question["options"] if item["key"] == "B"][0]
        self.assertEqual(option_b["content"], "选项 B")
        self.assertNotIn("image_ids", option_b)
        # bbox 只用于裁图，不许进契约题。
        self.assertNotIn("bbox", question)
        self.assertNotIn("figures", question)

    def test_02_missing_bbox_is_explicit_and_fake_image_is_not_made(self) -> None:
        document = _document()
        document["figures"] = [
            {"id": "F1", "role": "stem", "bbox": None, "note": "图片太糊，无法定位"},
        ]
        document["stem"] = "见图{{fig:F1}}（  ）"
        document["options"] = [{"key": "A", "content": "1"}, {"key": "B", "content": "2"}]
        document["solution"] = ""
        warnings: list[str] = []
        assets: list[dict] = []
        question = ai_recognize.normalize_question(
            document, {}, warnings, images=[PNG], figure_assets=assets)
        self.assertEqual(assets, [])
        self.assertIn("未落盘", question["stem"])
        self.assertIn("图片太糊", question["stem"])
        self.assertTrue(any("F1" in item for item in warnings))
        self.assertNotIn("images", question)

    def test_03_out_of_range_bbox_is_rejected(self) -> None:
        document = _document()
        document["figures"] = [
            {"id": "F1", "role": "stem", "bbox": [0, 0, 1200, 500]},
        ]
        document["stem"] = "见图{{fig:F1}}（  ）"
        document["options"] = [{"key": "A", "content": "1"}, {"key": "B", "content": "2"}]
        document["solution"] = ""
        warnings: list[str] = []
        assets: list[dict] = []
        question = ai_recognize.normalize_question(
            document, {}, warnings, images=[PNG], figure_assets=assets)
        self.assertEqual(assets, [])
        self.assertIn("bbox", "".join(warnings))
        self.assertIn("未落盘", question["stem"])

    def test_03b_broken_source_image_is_explicit(self) -> None:
        document = _document()
        document["figures"] = [{"id": "F1", "role": "stem", "bbox": [0, 0, 500, 500]}]
        document["stem"] = "见图{{fig:F1}}（  ）"
        document["options"] = [{"key": "A", "content": "1"}, {"key": "B", "content": "2"}]
        document["solution"] = ""
        warnings: list[str] = []
        assets: list[dict] = []
        question = ai_recognize.normalize_question(
            document, {}, warnings, images=["data:image/png;base64,AAAA"],
            figure_assets=assets)
        self.assertEqual(assets, [])
        self.assertIn("未落盘", question["stem"])
        self.assertTrue(any("基准图读不出" in item for item in warnings), warnings)

    def test_04_missing_option_key_is_warned_not_silent(self) -> None:
        document = _document()
        document["options"] = [
            {"content": "1"},
            {"key": "B", "content": "2"},
        ]
        document["figures"] = []
        warnings: list[str] = []
        ai_recognize.normalize_question(document, {}, warnings, images=[PNG])
        self.assertTrue(any("没有标号" in item for item in warnings), warnings)

    def test_05_multi_image_without_index_is_rejected(self) -> None:
        document = _document()
        document["figures"] = [{"id": "F1", "role": "stem", "bbox": [0, 0, 500, 500]}]
        document["stem"] = "见图{{fig:F1}}（  ）"
        document["options"] = [{"key": "A", "content": "1"}, {"key": "B", "content": "2"}]
        document["solution"] = ""
        warnings: list[str] = []
        assets: list[dict] = []
        ai_recognize.normalize_question(
            document, {}, warnings, images=[PNG, PNG], figure_assets=assets)
        self.assertEqual(assets, [])
        self.assertTrue(any("image_index" in item for item in warnings), warnings)

    def test_05b_image_index_out_of_range_is_rejected(self) -> None:
        document = _document()
        document["figures"] = [{"id": "F1", "role": "stem", "image_index": 2,
                                "bbox": [0, 0, 500, 500]}]
        document["stem"] = "见图{{fig:F1}}（  ）"
        document["options"] = [{"key": "A", "content": "1"}, {"key": "B", "content": "2"}]
        document["solution"] = ""
        warnings: list[str] = []
        assets: list[dict] = []
        ai_recognize.normalize_question(
            document, {}, warnings, images=[PNG, PNG], figure_assets=assets)
        self.assertEqual(assets, [])
        self.assertTrue(any("image_index=2" in item for item in warnings), warnings)

    def test_06_pure_image_option_counts_as_valid_option(self) -> None:
        options = [{"key": "A", "content": "", "image_ids": ["img_a"]},
                   {"key": "B", "content": "", "image_ids": ["img_b"]}]
        kind, reason = type_guard.resolve_type("single_choice", options=options, answer="B")
        self.assertEqual(kind, "single_choice", reason)


class FigureEndToEndTest(unittest.TestCase):
    def _chat(self, content: str):
        async def fake(_self, **_kwargs):
            return {"content": content, "mock": False, "model": "qwen-vl-max"}
        return fake

    def test_07_recognize_and_save_back_writes_pending_assets(self) -> None:
        import asyncio
        from unittest import mock

        from app.core.ai.platform import center as ai_center
        from app.core import wire
        from app.core.pending import service

        binding = ai_center.TaskBinding(
            task="ocr", account_id="acc_0000000000", name="阿里",
            base_url="https://gateway.test/v1", api_key="fixture-key", model="qwen-vl-max",
        )
        with mock.patch.object(ai_center, "resolve_task", return_value=binding), \
                mock.patch.object(ai_recognize.OpenAICompatibleProvider, "chat_completion",
                                  self._chat(wire.dumps(_document(), ensure_ascii=False))):
            outcome = asyncio.run(ai_recognize.recognize([PNG], {}, "ocr"))
        self.assertTrue(outcome["ok"], outcome)
        self.assertEqual(len(outcome["figure_assets"]), 3)
        self.assertIn("![](asset://img_fig_1_f1)", outcome["question"]["stem"])
        self.assertNotIn("{{fig:", outcome["source"])
        self.assertIn("![](asset://img_fig_1_f1)", outcome["source"])

        document = recognize_shared.document_from_ai(
            outcome["question"], {"images": [{"id": "img_crop_1", "uri": "/static/pending/pimg_old.png"}]},
            task="ocr")
        self.assertIn("img_crop_1", [image["id"] for image in document["images"]])
        self.assertTrue(recognize_shared.save_back(
            {"id": None, "page_no": 1}, document, "", "recognize.ai",
            assets=outcome["figure_assets"]))
        self._settle_dedupe_threads()

        root = data_isolation.current_root()
        self.assertIsNotNone(root)
        con = sqlite3.connect(str(Path(root) / "pending.db"))
        con.row_factory = sqlite3.Row
        try:
            row = con.execute(
                "SELECT doc_json, assets_json FROM pending_questions"
                " ORDER BY updated_at DESC LIMIT 1").fetchone()
        finally:
            con.close()
        self.assertIsNotNone(row, "回填后池子里没有题")
        stored = wire.loads(row["doc_json"])
        self.assertIn("/static/pending/", stored["stem"])
        self.assertIn("/static/pending/", stored["solution"])
        option_b = [item for item in stored["options"] if item["key"] == "B"][0]
        self.assertEqual(option_b["content"], "选项 $B$")
        self.assertNotIn("image_ids", option_b)
        self.assertIn("/static/pending/", stored["images"][1]["uri"])
        asset_names = [item["name"] for item in wire.loads(row["assets_json"])]
        self.assertEqual(len(asset_names), 3)
        for name in asset_names:
            self.assertTrue((Path(root) / "pending_assets" / name).is_file(), name)

    def _settle_dedupe_threads(self, timeout: float = 20.0) -> None:
        stragglers = [thread for thread in threading.enumerate()
                      if getattr(thread, "name", "") == "jzo-dedupe-warm"]
        deadline = time.monotonic() + timeout
        for thread in stragglers:
            thread.join(max(0.1, deadline - time.monotonic()))
        alive = [thread.name for thread in stragglers if thread.is_alive()]
        self.assertFalse(alive, "后台初查线程没收口：" + str(alive))


class SolveFigureTest(unittest.TestCase):
    """【AI 解析】图文混排：只在有输入图时复用看得见的图，图只进 solution。"""

    binding = None

    def setUp(self) -> None:
        from app.core.ai.platform import center as ai_center

        self.ai_center = ai_center
        self.binding = ai_center.TaskBinding(
            task="solve", account_id="acc_0000000001", name="解题档",
            base_url="https://gateway.test/v1", api_key="fixture-key", model="qwen-max",
        )

    def _context(self) -> dict:
        return {
            "type": "single_choice",
            "stem": "如图，求阴影部分面积（  ）",
            "options": [{"key": "A", "content": "1"}, {"key": "B", "content": "2"}],
            "answer": "",
            "question_no": "7",
        }

    def _run(self, content: str, context: dict, images: list[str]) -> dict:
        import asyncio
        import json
        from unittest import mock

        # 解析门禁要求模型给出题型与选项复核；本组用例只测配图，这里补齐门禁字段。
        try:
            parsed = json.loads(content)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            parsed.setdefault("type", "single_choice")
            if "option_checks" not in parsed and parsed.get("answer") in ("A", "B"):
                pick = str(parsed["answer"])
                parsed["option_checks"] = [
                    {"key": key, "verdict": "true" if key == pick else "false",
                     "reason": ("代入选项 %s 计算结果与阴影面积一致" % key) if key == pick
                     else ("代入选项 %s 计算结果与题设阴影面积矛盾" % key)}
                    for key in ("A", "B")]
            content = json.dumps(parsed, ensure_ascii=False)

        async def fake(_self, **_kwargs):
            return {"content": content, "mock": False, "model": "qwen-vl-max"}

        with mock.patch.object(self.ai_center, "resolve_task", return_value=self.binding), \
                mock.patch.object(ai_recognize.OpenAICompatibleProvider, "chat_completion", fake):
            return asyncio.run(ai_recognize.recognize(images, context, "solve"))

    def test_01_solution_figure_is_cropped_and_inlined(self) -> None:
        from app.core import wire

        context = self._context()
        result = self._run(wire.dumps({
            "solution": "如图{{fig:S1}}，由勾股定理得 $c=5$。\n答案：B",
            "answer": "B",
            "figures": [{"id": "S1", "role": "solution", "bbox": [0, 0, 500, 500]}],
        }, ensure_ascii=False), context, [PNG])
        self.assertTrue(result["ok"], result)
        question = result["question"]
        self.assertEqual(question["stem"], context["stem"], "解析不许改题干")
        self.assertEqual(question["options"], context["options"], "解析不许改选项")
        self.assertEqual(question["answer"], "B")
        self.assertIn("![](asset://img_fig_1_s1)", question["solution"])
        self.assertNotIn("{{fig", question["solution"])
        self.assertEqual(len(result["figure_assets"]), 1)
        self.assertEqual(_pixel_at(result["figure_assets"][0]["data_url"], 0.3, 0.25),
                         (255, 0, 0))
        self.assertEqual([image["role"] for image in question["images"]], ["solution"])
        self.assertNotIn("image_ids", question["options"][0], "解析图不许挂到选项")

    def test_02_missing_bbox_is_explicit_and_no_asset(self) -> None:
        from app.core import wire

        result = self._run(wire.dumps({
            "solution": "见图{{fig:S1}}。\n答案：A",
            "answer": "A",
            "figures": [{"id": "S1", "role": "solution", "bbox": None,
                         "note": "图太糊，无法定位"}],
        }, ensure_ascii=False), self._context(), [PNG])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["figure_assets"], [])
        self.assertIn("未落盘", result["question"]["solution"])
        self.assertIn("图太糊", result["question"]["solution"])
        self.assertTrue(any("S1" in item for item in result["warnings"]))

    def test_03_no_input_image_never_fabricates_a_figure(self) -> None:
        from app.core import wire

        result = self._run(wire.dumps({
            "solution": "见图{{fig:S1}}。\n答案：A",
            "answer": "A",
            "figures": [{"id": "S1", "role": "solution", "bbox": [0, 0, 500, 500]}],
        }, ensure_ascii=False), self._context(), [])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["figure_assets"], [])
        self.assertIn("本次没有输入图", result["note"])
        self.assertNotIn("images", result["question"])

    def test_04_question_without_figures_makes_no_asset(self) -> None:
        from app.core import wire

        result = self._run(wire.dumps({
            "solution": "直接计算得 $1$。\n答案：A",
            "answer": "A",
            "figures": [],
        }, ensure_ascii=False), self._context(), [PNG])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["figure_assets"], [])
        self.assertNotIn("images", result["question"])
        self.assertNotIn("配图", result["question"]["solution"])

    def test_05_non_solution_figure_is_rejected(self) -> None:
        from app.core import wire

        result = self._run(wire.dumps({
            "solution": "见图{{fig:S1}}。\n答案：A",
            "answer": "A",
            "figures": [{"id": "S1", "role": "stem", "bbox": [0, 0, 500, 500]}],
        }, ensure_ascii=False), self._context(), [PNG])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["figure_assets"], [])
        self.assertIn("未落盘", result["question"]["solution"])
        self.assertTrue(any("只接受 solution" in item for item in result["warnings"]),
                        result["warnings"])

    def test_06_solve_sends_the_question_screenshot_to_the_model(self) -> None:
        import asyncio
        from unittest import mock

        from app.core import wire

        calls: list[dict] = []

        async def fake(_self, **kwargs):
            calls.append(kwargs)
            return {
                "content": wire.dumps({
                    "type": "single_choice",
                    "solution": "直接计算。\n答案：A", "answer": "A", "figures": [],
                    "option_checks": [
                        {"key": "A", "verdict": "true", "reason": "代入选项 A 结果为 1，与题设一致"},
                        {"key": "B", "verdict": "false", "reason": "代入选项 B 结果为 2，与题设矛盾"},
                    ]}, ensure_ascii=False),
                "mock": False, "model": "qwen-vl-max",
            }

        with mock.patch.object(self.ai_center, "resolve_task", return_value=self.binding), \
                mock.patch.object(ai_recognize.OpenAICompatibleProvider, "chat_completion", fake):
            result = asyncio.run(ai_recognize.recognize([PNG], self._context(), "solve"))
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0]["images"][0].startswith("data:image/png;base64,"))
        self.assertIn("第 0 张是本题题目截图", calls[0]["user_message"])

    def test_07_placeholder_without_figure_is_explicit(self) -> None:
        from app.core import wire

        result = self._run(wire.dumps({
            "solution": "见图{{fig:S1}}。\n答案：A",
            "answer": "A",
            "figures": [],
        }, ensure_ascii=False), self._context(), [PNG])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["figure_assets"], [])
        self.assertIn("（配图 S1 未定义）", result["question"]["solution"])
        self.assertNotIn("{{fig:", result["question"]["solution"])
        self.assertTrue(any("未定义的配图" in item for item in result["warnings"]),
                        result["warnings"])

    def test_08_out_of_range_bbox_is_rejected(self) -> None:
        from app.core import wire

        result = self._run(wire.dumps({
            "solution": "见图{{fig:S1}}。\n答案：A",
            "answer": "A",
            "figures": [{"id": "S1", "role": "solution", "bbox": [0, 0, 1200, 500]}],
        }, ensure_ascii=False), self._context(), [PNG])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["figure_assets"], [])
        self.assertIn("未落盘", result["question"]["solution"])
        self.assertTrue(any("bbox" in item for item in result["warnings"]), result["warnings"])

    def test_09_broken_source_image_is_explicit(self) -> None:
        from app.core import wire

        result = self._run(wire.dumps({
            "solution": "见图{{fig:S1}}。\n答案：A",
            "answer": "A",
            "figures": [{"id": "S1", "role": "solution", "bbox": [0, 0, 500, 500]}],
        }, ensure_ascii=False), self._context(), ["data:image/png;base64,AAAA"])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["figure_assets"], [])
        self.assertIn("未落盘", result["question"]["solution"])
        self.assertTrue(any("基准图读不出" in item for item in result["warnings"]),
                        result["warnings"])


if __name__ == "__main__":
    unittest.main()
