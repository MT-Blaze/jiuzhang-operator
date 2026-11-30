"""图片 TikZ 字段契约：渲染优先级与安全边界。

守的底线：
1. 读路径给图片补 ``tikz_uri`` 时**不改写** ``uri``/``path``，插件回写不会污染原图地址；
2. 渲染失败只记 ``tikz_error``，前端回退原图；危险 LaTeX 命令在编译前就拒掉。

v7 → v8 的库迁移属于题库引擎插件，深测试在插件仓 ``tests/test_migrate_v8.py``。

运行：``.venv/Scripts/python.exe -m unittest tests.test_tikz_render``
"""

from __future__ import annotations

import unittest
from unittest import mock

from fastapi import HTTPException

# tikz 路由随后端一起迁入 editor 插件；别名挂回 app.api.tikz 供本模块沿用旧路径。
from tests import editor_v2_support  # noqa: E402,F401

from app.api import tikz as tikz_api
from app.core.content import question_parser, tikz_render


class ResolveImageTest(unittest.TestCase):
    def test_no_code_leaves_image_untouched(self) -> None:
        image = {"id": "img1", "uri": "/static/uploads/a.png"}
        self.assertEqual(tikz_render.resolve_image(image), image)
        self.assertNotIn("tikz_uri", image)

    def test_code_prefers_vector_but_keeps_original_uri(self) -> None:
        image = {"id": "img1", "uri": "/static/uploads/a.png",
                 "path": "/static/uploads/a.png", "tikz_code": "\\draw (0,0)--(1,1);"}
        with mock.patch.object(tikz_render, "render",
                               return_value="/static/uploads/tikz/x.svg"):
            tikz_render.resolve_image(image)
        self.assertEqual(image["tikz_uri"], "/static/uploads/tikz/x.svg")
        self.assertEqual(image["uri"], "/static/uploads/a.png")
        self.assertEqual(image["path"], "/static/uploads/a.png")

    def test_render_failure_falls_back_to_original(self) -> None:
        image = {"id": "img1", "uri": "/static/uploads/a.png", "tikz_code": "\\bad"}
        with mock.patch.object(tikz_render, "render",
                               side_effect=tikz_render.TikzError("坏了")):
            tikz_render.resolve_image(image)
        self.assertNotIn("tikz_uri", image)
        self.assertEqual(image["tikz_error"], "坏了")
        self.assertEqual(image["uri"], "/static/uploads/a.png")

    def test_resolve_images_maps_lists(self) -> None:
        images = [{"uri": "/u/a.png"}, {"uri": "/u/b.png", "tikz_code": "x"}]
        with mock.patch.object(tikz_render, "render",
                               return_value="/static/uploads/tikz/y.svg"):
            result = tikz_render.resolve_images(images)
        self.assertNotIn("tikz_uri", result[0])
        self.assertEqual(result[1]["tikz_uri"], "/static/uploads/tikz/y.svg")


class NormalizeTest(unittest.TestCase):
    def test_raw_draw_is_wrapped(self) -> None:
        text = tikz_render._normalize("\\draw (0,0)--(1,1);")
        self.assertTrue(text.startswith("\\begin{tikzpicture}"))
        self.assertTrue(text.endswith("\\end{tikzpicture}"))

    def test_existing_picture_is_kept(self) -> None:
        code = "\\begin{tikzpicture}\\draw (0,0)--(1,1);\\end{tikzpicture}"
        self.assertEqual(tikz_render._normalize(code), code)

    def test_blank_and_document_env_rejected(self) -> None:
        with self.assertRaises(tikz_render.TikzError):
            tikz_render._normalize("   ")
        with self.assertRaises(tikz_render.TikzError):
            tikz_render._normalize("\\begin{document}x\\end{document}")

    def test_dangerous_commands_rejected(self) -> None:
        for code in ("\\input{secret}", "\\openout1=x", "\\usepackage{shellesc}",
                     "\\write18{rm -rf /}"):
            with self.assertRaises(tikz_render.TikzError, msg=code):
                tikz_render._normalize(code)

    def test_status_shape(self) -> None:
        status = tikz_render.status()
        self.assertEqual(set(status), {"available", "engine", "detail"})
        self.assertIsInstance(status["available"], bool)


class TikzApiTest(unittest.TestCase):
    def test_render_returns_uri(self) -> None:
        with mock.patch.object(tikz_render, "render",
                               return_value="/static/uploads/tikz/z.svg"):
            body = tikz_api.tikz_render_code({"code": "\\draw (0,0)--(1,1);"})
        self.assertEqual(body["uri"], "/static/uploads/tikz/z.svg")
        self.assertEqual(body["engine"], tikz_render.ENGINE_LABEL)

    def test_missing_code_is_400(self) -> None:
        with self.assertRaises(HTTPException) as caught:
            tikz_api.tikz_render_code({"code": "  "})
        self.assertEqual(caught.exception.status_code, 400)

    def test_unavailable_is_503(self) -> None:
        with mock.patch.object(tikz_render, "render",
                               side_effect=tikz_render.TikzUnavailable("没有 TeX")):
            with self.assertRaises(HTTPException) as caught:
                tikz_api.tikz_render_code({"code": "\\draw (0,0)--(1,1);"})
        self.assertEqual(caught.exception.status_code, 503)

    def test_rejected_is_422(self) -> None:
        with mock.patch.object(tikz_render, "render",
                               side_effect=tikz_render.TikzError("含不允许的命令")):
            with self.assertRaises(HTTPException) as caught:
                tikz_api.tikz_render_code({"code": "\\input{x}"})
        self.assertEqual(caught.exception.status_code, 422)


class RoundTripTest(unittest.TestCase):
    def test_derived_fields_stripped_but_code_kept(self) -> None:
        document = {
            "stem": "题",
            "images": [{
                "id": "img1",
                "role": "stem",
                "uri": "/static/uploads/a.png",
                "tikz_code": "\\draw (0,0)--(1,1);",
                "tikz_uri": "/static/uploads/tikz/x.svg",
                "tikz_engine": tikz_render.ENGINE_LABEL,
                "tikz_error": "旧错误",
            }],
        }
        cleaned, _ = question_parser.clean_question(document)
        image = cleaned["images"][0]
        self.assertEqual(image["tikz_code"], "\\draw (0,0)--(1,1);")
        self.assertEqual(image["uri"], "/static/uploads/a.png")
        for key in ("tikz_uri", "tikz_engine", "tikz_error"):
            self.assertNotIn(key, image)

    def test_contract_accepts_tikz_code(self) -> None:
        from app.core import question_contract

        document = {
            "schema_version": "2.1",
            "id": "q_rt00000001",
            "type": "solution",
            "stem": "题",
            "difficulty": "L2",
            "meta": {
                "created_at": "2026-11-10T00:00:00Z",
                "updated_at": "2026-11-10T00:00:00Z",
                "revision": 1,
                "status": "draft",
            },
            "images": [{"id": "img_a1", "role": "stem",
                        "uri": "/static/uploads/a.png",
                        "tikz_code": "\\draw (0,0)--(1,1);"}],
        }
        parsed = question_contract.Question.from_document(document)
        self.assertEqual(parsed.images[0].tikz_code, "\\draw (0,0)--(1,1);")
        self.assertEqual(parsed.as_document()["images"][0]["tikz_code"],
                         "\\draw (0,0)--(1,1);")


if __name__ == "__main__":
    unittest.main()
