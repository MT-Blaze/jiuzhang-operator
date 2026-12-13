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
        self.assertIn("answerBlocks.append(block, parsed,", js,
                      "答案块渲染入口只有一处，来源角标随题目扩展键一起传进去")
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

    def test_06_ai_result_carries_answer_source_into_the_item(self) -> None:
        """AI 结果的来源标记必须在画布这一侧并进当前题，否则存池那一步就丢了。"""
        js = read("ui_ai_copilot.js")
        self.assertIn("carryAnswerSource(item, result)", js,
                      "applyResult 必须调用 carryAnswerSource")
        self.assertIn("answer_from", js, "标记键只认 answer_from")
        css = read("layout_canvas.css")
        ai_rule = css_rule(css, '.ed-q-tag[data-from="ai_solved"]')
        self.assertIn("color: var(--amber)", ai_rule, "AI 角标用暖琥珀")
        self.assertNotIn("--danger", ai_rule, "AI 角标绝不用重题裁决那支红")
        self.assertNotIn("red", ai_rule.lower(), "AI 角标绝不用红色字面量")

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


class InlineSolutionImageTest(_BrowserCase):
    """解析里的 Markdown 图片：未落盘的相对路径给占位，/static/pending/ 才出图。"""

    def test_01_relative_image_never_leaks_bare_path(self) -> None:
        page = self.page_with("core_rich.js", "ui_answer_blocks.js")
        try:
            rows = self.render(page, [{
                "analysis": "![](images/79555f582df5317ddb94e716c51772fa076d4d9238404f9e87818dabfb482fe9.jpg)"
                            "由函数的奇偶性，可排除 B。"}])
        finally:
            page.close()
        html = rows[0]["innerHTML"]
        self.assertNotIn("79555f582df5", html, "裸图片地址不许漏到界面")
        self.assertIn("配图未落盘", html)

    def test_02_pending_uri_renders_an_img(self) -> None:
        page = self.page_with("core_rich.js", "ui_answer_blocks.js")
        try:
            rows = self.render(page, [{
                "analysis": "![](/static/pending/pimg_abc.png)由函数图像可知。"}])
        finally:
            page.close()
        html = rows[0]["innerHTML"]
        self.assertIn('class="ed-inline-img"', html)
        self.assertIn("/static/pending/pimg_abc.png", html)


class AnswerProvenanceBadgeTest(_BrowserCase):
    """答案来源角标（2026-12-08 三档）：原件不画、解析抽细字、AI 推算暖琥珀 + 结论句。

    真 Chromium 加载真实 dist 脚本与真实 CSS，读的是渲染出来的 DOM 与计算样式，
    不是源码字面量：颜色必须落在暖琥珀上（绝不是红），悬停才浮出结论句。
    """

    NS = "org.jiuzhang.editor"

    def page_with_style(self, *scripts: str):
        page = self.page_with(*scripts)
        page.add_style_tag(content=read("layout.css"))
        page.add_style_tag(content=read("layout_canvas.css"))
        return page

    def render_badges(self, page, cases: list[dict]) -> list[dict]:
        return page.evaluate(
            """(cases) => {
              const rich = window.JzoEditorRich.create({});
              const blocks = window.JzoAnswerBlocks.create(
                {el: rich.el, appendBody: rich.appendBody});
              return cases.map((item) => {
                const host = document.createElement('div');
                document.body.appendChild(host);
                blocks.append(host, item.parsed || {}, item.extensions);
                const tag = host.querySelector('.ed-q-tag');
                const label = host.querySelector('.ed-q-answer .ed-q-label');
                const after = tag ? getComputedStyle(tag, '::after') : null;
                const out = {
                  label: label ? label.textContent : '',
                  tagText: tag ? tag.textContent : '',
                  tagFrom: tag ? tag.getAttribute('data-from') : '',
                  hint: tag ? (tag.getAttribute('data-hint') || '') : '',
                  color: tag ? getComputedStyle(tag).color : '',
                  fontWeight: tag ? getComputedStyle(tag).fontWeight : '',
                  fontSize: tag ? getComputedStyle(tag).fontSize : '',
                  pseudoDisplay: after ? after.display : '',
                  pseudoContent: after ? after.content : '',
                };
                host.remove();
                return out;
              });
            }""", cases)

    def test_07_badge_only_for_solution_and_ai(self) -> None:
        cases = [
            {"parsed": {"answer": "B", "analysis": "由 $3 \\in A$ 得 B 正确。"},
             "extensions": {self.NS: {"answer_from": "original"}}},
            {"parsed": {"answer": "C", "analysis": "代入得 $x=1$，故选 C。"},
             "extensions": {self.NS: {"answer_from": "solution"}}},
            {"parsed": {"answer": "5", "analysis": "由韦达定理得 $x_1+x_2=5$，故答案为 $5$。"},
             "extensions": {self.NS: {"answer_from": "ai_solved"}}},
            {"parsed": {"answer": "A", "analysis": "直接代入。"}},
            {"parsed": {"answer": "A", "analysis": "直接代入。"},
             "extensions": {self.NS: {"answer_from": "generated"}}},
            {"parsed": {"answer": "A", "analysis": "直接代入。"},
             "extensions": {"org.example.other": {"answer_from": "ai_solved"}}},
        ]
        page = self.page_with_style("core_rich.js", "ui_answer_blocks.js")
        try:
            rows = self.render_badges(page, cases)
        finally:
            page.close()
        self.assertEqual(rows[0]["tagText"], "", "original 最可信：答案块不许出角标")
        self.assertEqual(rows[1]["tagText"], "解析抽", "solution 只给一句细字")
        self.assertEqual(rows[1]["tagFrom"], "solution")
        self.assertEqual(rows[2]["tagText"], "AI 推算", "ai_solved 要给警示但不刺眼的一句细字")
        self.assertEqual(rows[2]["tagFrom"], "ai_solved")
        self.assertEqual(rows[3]["tagText"], "", "无标记＝未知：不画角标")
        self.assertEqual(rows[4]["tagText"], "", "认不出的取值不当已知来源")
        self.assertEqual(rows[5]["tagText"], "", "别的插件的扩展键不参与渲染")

    def test_08_ai_badge_is_amber_not_red(self) -> None:
        cases = [
            {"parsed": {"answer": "5", "analysis": "故答案为 $5$。"},
             "extensions": {self.NS: {"answer_from": "ai_solved"}}},
            {"parsed": {"answer": "C", "analysis": "故选 C。"},
             "extensions": {self.NS: {"answer_from": "solution"}}},
        ]
        page = self.page_with_style("core_rich.js", "ui_answer_blocks.js")
        try:
            rows = self.render_badges(page, cases)
            # --danger 是重题裁决专用的那支红：把它渲染成 rgb 来对照，别比十六进制字符串。
            danger = page.evaluate(
                """() => {
                  const probe = document.createElement('span');
                  probe.style.color = 'var(--danger)';
                  document.body.appendChild(probe);
                  const color = getComputedStyle(probe).color;
                  probe.remove();
                  return color;
                }""")
        finally:
            page.close()

        def rgb(text: str) -> tuple:
            nums = re.findall(r"\d+", text)
            return tuple(int(value) for value in nums[:3])

        amber = rgb(rows[0]["color"])
        self.assertEqual(amber, (192, 138, 46), "AI 角标必须用 --amber（#c08a2e）")
        self.assertNotEqual(rows[0]["color"], danger,
                            "--danger 是重题裁决的专用红，答案角标一颗都不许用")
        red, green, blue = amber
        self.assertGreater(green, red * 0.5, "暖琥珀的三通道：绿分量不许像纯红那样贴地")
        self.assertGreater(blue, 0, "暖琥珀不是纯红（红 #f00 的蓝分量是 0）")
        self.assertEqual(rows[0]["fontWeight"], "400", "角标是细字，不许跟标题一起加粗")
        self.assertEqual(rows[0]["fontSize"], "11px", "角标比标题再小一档")
        self.assertEqual(rows[1]["fontWeight"], "400", "解析抽同样是细字")

    def test_09_hint_shows_conclusion_only_on_ai_and_only_on_hover(self) -> None:
        cases = [
            {"parsed": {"answer": "5", "analysis": "由韦达定理得 $x_1+x_2=5$，故答案为 $5$。"},
             "extensions": {self.NS: {"answer_from": "ai_solved"}}},
            {"parsed": {"answer": "5", "analysis": "由题意直接写出。"},
             "extensions": {self.NS: {"answer_from": "ai_solved"}}},
            {"parsed": {"answer": "C", "analysis": "故选 C。"},
             "extensions": {self.NS: {"answer_from": "solution"}}},
        ]
        page = self.page_with_style("core_rich.js", "ui_answer_blocks.js")
        try:
            rows = self.render_badges(page, cases)
            page.evaluate(
                """(payload) => {
                  const rich = window.JzoEditorRich.create({});
                  const blocks = window.JzoAnswerBlocks.create(
                    {el: rich.el, appendBody: rich.appendBody});
                  const host = document.createElement('div');
                  host.id = 'probe';
                  document.body.appendChild(host);
                  blocks.append(host, payload.parsed, payload.extensions);
                }""",
                {"parsed": {"answer": "5",
                            "analysis": "由韦达定理得 $x_1+x_2=5$，故答案为 $5$。"},
                 "extensions": {self.NS: {"answer_from": "ai_solved"}}})
            before = page.evaluate(
                "() => getComputedStyle(document.querySelector('#probe .ed-q-tag'),"
                " '::after').display")
            page.hover("#probe .ed-q-tag")
            page.wait_for_timeout(120)
            after = page.evaluate(
                "() => { const node = document.querySelector('#probe .ed-q-tag');"
                " return {display: getComputedStyle(node, '::after').display,"
                " content: getComputedStyle(node, '::after').content}; }")
        finally:
            page.close()

        self.assertIn("故答案为", rows[0]["hint"], "AI 推算要给出解析里的结论句")
        self.assertLessEqual(len(rows[0]["hint"]), 121, "结论句过长要截断")
        self.assertEqual(rows[1]["hint"], "", "解析里没有结论句：不挂悬停内容")
        self.assertEqual(rows[2]["hint"], "", "解析抽不需要可核对悬浮")
        self.assertEqual(rows[1]["pseudoContent"], "none", "没有结论句就什么都不弹")
        self.assertEqual(before, "none", "不悬停不占位、不显示")
        self.assertEqual(after["display"], "block", "悬停才浮出结论句")
        self.assertIn("故答案为", after["content"])


class ManualAnswerClearsProvenanceTest(_BrowserCase):
    """老师手工改过答案 → 来源标记作废（2026-12-08 主公裁，判据不新增字段）。

    真 Chromium 加载真 core_save.js，直接调 questionFromParsed（三条保存链共用的
    重建函数），读它产出的 extensions：AI 写回保留标记、手工改答案删标记、
    只改题干不动答案时保留、没标记时什么都不加。
    """

    NS = "org.jiuzhang.editor"
    SOURCE = ("\\begin{question}\n下列各数中最小的是\\paren\n\\begin{choices}\n"
              "  \\item $-3$\n  \\item $-1$\n\\end{choices}\n\\end{question}\n\n"
              "\\begin{solution}\n答案：B\n负数里绝对值大的更小。\n\\end{solution}\n")

    def build_page(self):
        page = self.page_with("core_save.js")
        page.evaluate(
            """() => {
              const coreState = {
                DIFFICULTY_VALUES: ['L1', 'L2', 'L3', 'L4', 'L5'],
                DRAFT_META_KEY: 'draft',
                OPTION_KEYS: ['A', 'B', 'C', 'D'],
                STEM_MAX: 8000,
                POINT_LIMIT: 32,
                TYPE_VALUES: ['single_choice', 'multiple_choice', 'fill_blank',
                              'solution', 'proof'],
                panel: {}, state: { items: [] },
              };
              window.__probeSave = window.JzoEditorSave.create({
                coreState: coreState,
                dom: {},
                keepExtensions: function (raw) {
                  const out = {};
                  Object.keys(raw && typeof raw === 'object' ? raw : {}).forEach(function (k) {
                    out[k] = raw[k];
                  });
                  return out;
                },
              });
            }""")
        return page

    def rebuild(self, page, cases):
        return page.evaluate(
            """(cases) => {
              const api = window.__probeSave;
              return cases.map((item) => {
                const parsed = {
                  type: item.type || 'single_choice',
                  stem: '下列各数中最小的是',
                  choices: ['$-3$', '$-1$'],
                  answer: item.sourceAnswer,
                  analysis: '负数里绝对值大的更小。',
                  errors: [],
                };
                const meta = item.meta || {
                  type: parsed.type, difficulty: 'L2', module_code: 'M01',
                  prompt: '', ordinal: 1, knowledge_point_ids: [], grade: '' };
                const doc = api.questionFromParsed({
                  key: 'k1',
                  source: item.sourceText,
                  aiSource: item.aiSource,
                  question: item.question,
                }, parsed, meta);
                const own = (doc.extensions || {})['org.jiuzhang.editor'] || {};
                return {
                  hasMarker: Object.prototype.hasOwnProperty.call(own, 'answer_from'),
                  marker: own.answer_from || '',
                  answer: doc.answer ? (doc.answer.final || doc.answer.content || '') : '',
                };
              });
            }""", cases)

    def item(self, answer_from=None, stored_answer="A", source_answer="B"):
        question = {"answer": {"kind": "choice", "choice_keys": [stored_answer],
                               "final": stored_answer}}
        if answer_from:
            question["extensions"] = {self.NS: {"answer_from": answer_from}}
        return question

    def test_01_manual_answer_edit_drops_the_marker(self) -> None:
        page = self.build_page()
        try:
            cases = [
                # 手工改答案：源码已不是上次 AI 落地的那一份 → 标记作废。
                {"sourceText": self.SOURCE, "aiSource": self.SOURCE + "%edited%",
                 "sourceAnswer": "B", "question": self.item("ai_solved", "A")},
                # 解析抽的答案被手工改过，同样作废。
                {"sourceText": self.SOURCE, "aiSource": None,
                 "sourceAnswer": "B", "question": self.item("solution", "A")},
                # 扩展键里只有 answer_from 这一格（没有 grade/module_code）：
                # 删完就是空壳，extras 里那份带标记的对象也必须一起摘掉。
                {"sourceText": self.SOURCE, "aiSource": None,
                 "sourceAnswer": "B", "question": self.item("ai_solved", "A"),
                 "meta": {"type": "single_choice", "difficulty": "L2", "module_code": "",
                          "prompt": "", "ordinal": 1, "knowledge_point_ids": [],
                          "grade": ""}},
            ]
            rows = self.rebuild(page, cases)
        finally:
            page.close()
        for index, row in enumerate(rows):
            self.assertFalse(row["hasMarker"], "第 %d 组：手工改过答案，标记必须删掉" % index)
            self.assertEqual(row["answer"], "B")

    def test_02_ai_writeback_keeps_the_marker(self) -> None:
        page = self.build_page()
        try:
            rows = self.rebuild(page, [
                {"sourceText": self.SOURCE, "aiSource": self.SOURCE,
                 "sourceAnswer": "B", "question": self.item("ai_solved", "A")},
            ])
        finally:
            page.close()
        self.assertTrue(rows[0]["hasMarker"], "AI 刚落地的这一份：标记照留")
        self.assertEqual(rows[0]["marker"], "ai_solved")

    def test_03_editing_elsewhere_keeps_the_answer_marker(self) -> None:
        page = self.build_page()
        try:
            rows = self.rebuild(page, [
                # 只改了题干/解析：答案没动，来源说法仍然成立。
                {"sourceText": self.SOURCE, "aiSource": self.SOURCE + "%stem%",
                 "sourceAnswer": "A", "question": self.item("ai_solved", "A")},
            ])
        finally:
            page.close()
        self.assertTrue(rows[0]["hasMarker"], "答案没改就不许撤来源")

    def test_04_no_marker_never_invents_one(self) -> None:
        page = self.build_page()
        try:
            rows = self.rebuild(page, [
                {"sourceText": self.SOURCE, "aiSource": None,
                 "sourceAnswer": "B", "question": self.item(None, "A")},
            ])
        finally:
            page.close()
        self.assertFalse(rows[0]["hasMarker"], "无标记＝未知：不许凭空补一个来路")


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
