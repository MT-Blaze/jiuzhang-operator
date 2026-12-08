# -*- coding: utf-8 -*-
"""答案 / 解析分块渲染契约：数据两个字段，渲染两块标题（2026-12-08）。

判据分两层：
1. 静态：入口按次序加载 ui_answer_blocks.js；答案块不再带强调底色与左边框；
2. 真行为：在 Chromium 里加载**真实的** dist 脚本（core_rich.js / core_exam_source.js /
   ui_answer_blocks.js），按四种数据组合渲染，读真实 DOM 的标题与块数——
   只有 answer 就只出「答案」；只有 solution 就只出「解析」；两个都空一块都不出；
   答案很长也只算答案（绝不按长短猜成解析）。

运行：`.venv/Scripts/python.exe -m unittest tests.test_answer_solution_split`
"""
from __future__ import annotations

import os
import re
import shutil
import sys as _sys
import tempfile
import unittest
from pathlib import Path as _path

_sys.path.insert(0, str(_path(__file__).resolve().parents[1]))

from app.core.config import plugin_source_root  # noqa: E402

ROOT = _path(__file__).resolve().parents[1]
PLUGIN_SOURCE_DIR = plugin_source_root() or (ROOT / "plugins")
DIST = PLUGIN_SOURCE_DIR / "org.jiuzhang.editor" / "dist"


def read(name: str) -> str:
    return (DIST / name).read_text(encoding="utf-8")


def css_rule(css: str, selector: str) -> str:
    """取某个选择器自己的样式块（多选择器共用一块时也能取到）。"""
    pattern = re.compile(re.escape(selector) + r"[^{}]*\{([^}]*)\}")
    found = pattern.search(css)
    return found.group(1) if found else ""


class AnswerSolutionMarkupTest(unittest.TestCase):
    """静态契约：入口加载次序、样式克制、画布只留一处渲染入口。"""

    def test_01_module_is_loaded_before_its_user(self) -> None:
        html = read("index.html")
        self.assertIn('<script src="ui_answer_blocks.js"></script>', html,
                      "新模块必须挂进入口，否则整包不会加载它")
        self.assertLess(html.index('<script src="ui_answer_blocks.js"></script>'),
                        html.index('<script src="ui_columns.js"></script>'),
                        "模块必须先于使用它的三栏渲染加载")

    def test_02_one_render_entry_only(self) -> None:
        js = read("ui_columns.js")
        self.assertIn("answerBlocks.append(block, parsed)", js)
        self.assertNotIn('createTextNode("答案：")', js, "答案与解析不许再挤进同一段")
        self.assertNotIn("appendRich(answer, parsed.answer)", js,
                         "答案不再单独拼「答案：」前缀，改由两块各自出标题")

    def test_03_headings_are_quiet_grey_text(self) -> None:
        css = read("layout_canvas.css")
        label = css_rule(css, ".ed-q-label")
        self.assertIn("font-size: 12px", label, "标题是小灰字")
        self.assertIn("font-weight: 700", label, "标题加粗")
        self.assertIn("color: var(--ink-soft)", label, "标题走次级文字色，不抢正文")
        for selector in (".ed-q-answer", ".ed-q-analysis"):
            body = css_rule(css, selector)
            self.assertNotIn("background", body, f"{selector} 不许上底色")
            self.assertNotIn("border-left", body, f"{selector} 不许加粗边框")
        merged = css_rule(css, ".ed-q-answer,\n.ed-q-analysis")
        self.assertIn("margin: 10px 0 0", merged, "两块之间要靠上边距分开")

    def test_04_block_gap_between_the_two_blocks(self) -> None:
        css = read("layout_canvas.css")
        self.assertIn(".ed-q-answer > .ed-line:last-child", css,
                      "正文最后一行的下边距要收掉，块间距只由块自己给")
        self.assertIn("margin-bottom: 0;", css_rule(
            css, ".ed-q-answer > .ed-line:last-child,\n.ed-q-analysis > .ed-line:last-child"))

    def test_05_empty_answer_never_swallows_the_solution(self) -> None:
        """解析器口径：`答案：` 后面直接换行 = 空答案，不许把解析首行吞成答案。"""
        js = read("core_exam_source.js")
        self.assertIn(r"/^答案[ \t]*[:：][ \t]*([^\n]*)([\s\S]*)$/", js)
        self.assertNotIn(r"/^答案\s*[:：]\s*([^\n]*)([\s\S]*)$/", js,
                         "旧的 \\s* 会把换行吃掉，空答案就会吞掉解析首行")


class _BrowserCase(unittest.TestCase):
    """起一个真 Chromium，把 dist 里的真脚本跑起来。"""

    @classmethod
    def setUpClass(cls) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as error:  # pragma: no cover - 环境缺 playwright
            raise unittest.SkipTest("没装 playwright：" + str(error))
        cls._tmp = _path(__file__).resolve().parent / ".answer_solution_tmp"
        if cls._tmp.exists():
            shutil.rmtree(cls._tmp, ignore_errors=True)
        cls._tmp.mkdir(parents=True, exist_ok=True)
        # Chromium 起 profile 要 mkdtemp：把临时目录钉在本仓库里，跑完原样还回去，
        # 绝不把进程级 tempfile.tempdir 留给后面的测试模块（别人还要建临时目录）。
        cls._old_tempdir = tempfile.tempdir
        cls._old_env = {key: os.environ.get(key) for key in ("TEMP", "TMP")}
        for key in ("TEMP", "TMP"):
            os.environ[key] = str(cls._tmp)
        tempfile.tempdir = str(cls._tmp)
        cls._player = sync_playwright().start()
        try:
            cls._browser = cls._player.chromium.launch()
        except Exception as error:  # pragma: no cover - 环境缺浏览器
            cls._player.stop()
            tempfile.tempdir = cls._old_tempdir
            for key, value in cls._old_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            shutil.rmtree(cls._tmp, ignore_errors=True)
            raise unittest.SkipTest("Chromium 起不来：" + str(error))

    @classmethod
    def tearDownClass(cls) -> None:
        cls._browser.close()
        cls._player.stop()
        tempfile.tempdir = cls._old_tempdir
        for key, value in cls._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def page_with(self, *scripts: str):
        page = self._browser.new_page()
        page.set_content('<!doctype html><meta charset="utf-8"><body></body>')
        for name in scripts:
            page.add_script_tag(path=str(DIST / name))
        return page

    def render(self, page, cases: list[dict]) -> list[dict]:
        return page.evaluate(
            """(cases) => {
              const rich = window.JzoEditorRich.create({});
              const blocks = window.JzoAnswerBlocks.create(
                {el: rich.el, appendBody: rich.appendBody});
              return cases.map((item) => {
                const host = document.createElement('div');
                document.body.appendChild(host);
                blocks.append(host, item);
                const out = {
                  labels: [...host.querySelectorAll('.ed-q-label')].map((n) => n.textContent),
                  classes: [...host.children].map((n) => n.className),
                  kinds: [...host.children].map((n) => n.getAttribute('data-ed-block')),
                  answer: [...host.querySelectorAll('.ed-q-answer')].map((n) => n.innerText),
                  analysis: [...host.querySelectorAll('.ed-q-analysis')].map((n) => n.innerText),
                  body: [...host.querySelectorAll('.ed-line')].map((n) => n.innerText),
                  innerHTML: host.innerHTML,
                };
                host.remove();
                return out;
              });
            }""", cases)


class AnswerSolutionBlocksTest(_BrowserCase):
    """四种数据组合 + 长答案的真行为判据。"""

    def test_01_both_present_renders_two_labelled_blocks(self) -> None:
        page = self.page_with("core_rich.js", "ui_answer_blocks.js")
        try:
            rows = self.render(page, [{"answer": "B", "analysis": "由 $3 \\in A$ 可得 B 正确。"}])
        finally:
            page.close()
        row = rows[0]
        self.assertEqual(row["labels"], ["答案", "解析"])
        self.assertEqual(row["kinds"], ["answer", "analysis"])
        self.assertEqual(row["classes"], ["ed-q-answer", "ed-q-analysis"])
        self.assertEqual(row["body"][0], "B", "答案块只放答案本身")
        self.assertIn("由", row["body"][1], "解析块放解题过程")
        self.assertNotIn("B", row["body"][1].replace("B 正确", ""))

    def test_02_answer_only_never_shows_the_analysis_heading(self) -> None:
        page = self.page_with("core_rich.js", "ui_answer_blocks.js")
        try:
            rows = self.render(page, [{"answer": "2", "analysis": ""}])
        finally:
            page.close()
        row = rows[0]
        self.assertEqual(row["labels"], ["答案"])
        self.assertEqual(row["analysis"], [], "没有解析就不许出现解析块（空标题也不行）")
        self.assertNotIn("解析", row["innerHTML"])

    def test_03_solution_only_never_shows_the_answer_heading(self) -> None:
        page = self.page_with("core_rich.js", "ui_answer_blocks.js")
        try:
            rows = self.render(page, [{"answer": "", "analysis": "配方得 $y=(x-1)^2+2$。"}])
        finally:
            page.close()
        row = rows[0]
        self.assertEqual(row["labels"], ["解析"])
        self.assertEqual(row["answer"], [], "没有答案就不许出现答案块")
        self.assertNotIn("答案", row["innerHTML"])

    def test_04_both_empty_renders_nothing_at_all(self) -> None:
        page = self.page_with("core_rich.js", "ui_answer_blocks.js")
        try:
            rows = self.render(page, [
                {"answer": "", "analysis": ""},
                {"answer": "   ", "analysis": "\n\n "},
                {},
                {"answer": None, "analysis": None},
            ])
        finally:
            page.close()
        for index, row in enumerate(rows):
            self.assertEqual(row["labels"], [], f"第 {index} 组：两个都空不许出标题")
            self.assertEqual(row["classes"], [], f"第 {index} 组：两个都空不许出块")
            self.assertEqual(row["innerHTML"], "", f"第 {index} 组：DOM 必须是空的")

    def test_05_a_long_answer_is_still_the_answer(self) -> None:
        long_answer = ("（1）当 $a = 0$ 时，原不等式化为 $x \\geqslant 0$；"
                       "（2）当 $a > 0$ 时，得 $-\\dfrac{1}{a} < x < 1$；"
                       "（3）当 $a < 0$ 时，按 $-1$、$0$ 与 $a$ 的大小关系分类讨论。"
                       "综上，实数 $a$ 的取值范围是 $\\left\\{ a \\mid a \\geqslant \\dfrac{1}{3} \\right\\}$。")
        page = self.page_with("core_rich.js", "ui_answer_blocks.js")
        try:
            rows = self.render(page, [{"answer": long_answer, "analysis": ""}])
        finally:
            page.close()
        row = rows[0]
        self.assertEqual(row["labels"], ["答案"], "一段话的答案仍只算答案")
        self.assertEqual(len(row["answer"]), 1)
        self.assertIn("综上，实数", row["answer"][0], "长答案必须整段落进答案块，不许被截掉")

    def test_06_answer_block_keeps_rich_text_and_display_math(self) -> None:
        page = self.page_with("core_rich.js", "ui_answer_blocks.js")
        try:
            rows = self.render(page, [{"answer": "$$x^2$$", "analysis": "$$y^2$$"}])
        finally:
            page.close()
        row = rows[0]
        self.assertEqual(row["labels"], ["答案", "解析"])
        self.assertIn("ed-math-block", row["innerHTML"], "公式仍走 MathJax 通道")


class ParsedFieldsTest(_BrowserCase):
    """源码解析口径：空答案不再吞解析首行（这正是「答案：+ 解析首行」的病根）。"""

    @staticmethod
    def doc(answer, solution: str) -> dict:
        item = {"type": "fill_blank", "stem": "求最小值\\fillin",
                "solution": solution}
        if answer is not None:
            item["answer"] = {"kind": "expression", "content": answer, "final": answer}
        return item

    def parse(self, docs: list[dict]) -> list[dict]:
        page = self.page_with("core_exam_source.js")
        try:
            return page.evaluate(
                """(docs) => {
                  const api = window.JzoEditorExamSource.create({});
                  return docs.map((doc) => {
                    const parsed = api.parseExamSource(api.buildExamSource(doc));
                    return {answer: parsed.answer, analysis: parsed.analysis,
                            errors: parsed.errors};
                  });
                }""", docs)
        finally:
            page.close()

    def test_01_both_fields_survive_the_round_trip(self) -> None:
        rows = self.parse([self.doc("2", "由均值不等式可得 $2$。")])
        self.assertEqual(rows[0]["answer"], "2")
        self.assertEqual(rows[0]["analysis"], "由均值不等式可得 $2$。")

    def test_02_missing_answer_does_not_steal_the_first_solution_line(self) -> None:
        rows = self.parse([self.doc(None, "配方得 $y=(x-1)^2+2$。\n\n所以最小值为 $2$。")])
        self.assertEqual(rows[0]["answer"], "", "空答案必须留空")
        self.assertEqual(rows[0]["analysis"], "配方得 $y=(x-1)^2+2$。\n\n所以最小值为 $2$。",
                         "解析整段都归解析，不许被切走首行")

    def test_03_no_solution_leaves_the_analysis_empty(self) -> None:
        rows = self.parse([self.doc("2", "")])
        self.assertEqual(rows[0]["answer"], "2")
        self.assertEqual(rows[0]["analysis"], "")


if __name__ == "__main__":
    unittest.main()
