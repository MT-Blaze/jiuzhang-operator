# 组卷排版插件（org.jiuzhang.paper-gen）参考复用说明

- 日期：2026-12-24
- 参考项目：`JudgePeach/math-question-bank`（只读克隆于本机工作目录，AGPL-3.0-only）
- 授权：用户 2026-12-24 明确放开 `docs/AGENTS.md` §1 的干净房间铁律，允许复用参考项目代码/样式/逻辑，但必须保留版权与来源说明并在 `NOTICE`/docs 记录。
- 复用范围仅限插件仓 `org.jiuzhang.paper-gen` 与底座为该插件补的通用转发；底座其他业务未搬运参考项目代码。

## 文件与来源对照

| 本仓库文件 | 参考来源（节选思路/片段） | 本项目的改造 |
| --- | --- | --- |
| `jiuzhang-plugins/src/org.jiuzhang.paper-gen/backend/papergen/latex_content.py` | `paper_helper.py` 的文本清洗、Markdown 图片/TikZ 收集、选择括号/填空作答位、答题卡图提取 | 改为 Question 3.2 契约（options/answer/solution/solutions/images）与一题多解主解优先；去掉参考私有模块依赖 |
| `.../backend/papergen/latex_gen.py` | `paper_helper.py::build_latex_document` 的 exam-zh 导言、绝密卷头、注意事项、19 题固定起点、留白宏、答案/集中答案结构 | 组件模板全参数化（边距/字体/字号行距/页眉页脚/答案方式），独立集中答案与附卷末；按本项目组件清单实现 |
| `.../backend/papergen/answer_sheet.py` | `paper_helper.py::build_answer_sheet_latex` 的 A3 横版 ctexart、粉色圆角框、黑色定位块、考生号填涂格、注意事项 | 把写死的 19 题坐标改为按题型/题量动态排布并支持多页续框；支持自定义标题/字段 |
| `.../backend/papergen/latex_compile.py` | `paper_helper.py::compile_tex_to_pdf` 的临时目录、两遍编译、`-no-shell-escape`、受限 kpathsea 环境、失败诊断、LRU 缓存；2026-12-27 接入 `latex_preflight.repair_latex_before_compile` 与 `latex_diagnostics.build_local_latex_diagnostic` | 额外把子进程 TEMP 指向本次临时目录（规避 Windows 上 xdvipdfmx 因系统 TEMP 崩溃）；返回结构化结果；编译前自愈提示并入 warnings，失败结果附 `diagnostic` 本地诊断 |
| `.../backend/papergen/preview_store.py` | `paper_pdf_preview.py` 的有界预览字典与按页取 PNG | 不依赖 PyMuPDF，改用 TeX Live 自带 `pdfinfo` / `pdftoppm`；无工具时显式报错 |
| `.../backend/papergen/export_service.py` | `paper_export_api.py` 与 `create_tex_zip_package` / `create_full_bundle_zip_package` 的产物组织 | 重排为 student/explain/inplace/answers/sheet/tex/word/bundle 目标，统一错误与诊断 |
| `.../backend/papergen/word_export.py` | `word_export_helper.py` 的「pandoc 只做公式转换、缺失降级」原则 | 不依赖 python-docx/lxml：pandoc 可用走 Markdown→docx；缺失用标准库写最小 OOXML，公式转纯文本并在响应/UI 明确提示 |
| `.../dist/core_selection.js` | `paper_blueprint.py` 的候选池 + 最小代价增广路分配、组间去重、按比例/缺额回报 | 改为前端调用增强后的 `bank.list` 收集候选，字段名「主要考点」换成「知识点」，不耗 AI |
| `.../dist/ui_sheet.js`、`layout.css`/`cards.css`/`paper.css` | 参考「智能组卷」工作台的筛选/题卡/工作台结构与交互思路 | 按本项目底座视觉重写为原生 HTML/CSS/JS（无 Tailwind CDN、无外部依赖），并接入宿主 MathJax 与后端 XeLaTeX 预览 |

## 未复用项（明确排除）

- 参考项目的 `templates/exam-zh/*.sty` 与字体：直接使用本机 TeX Live 自带的 `exam-zh` / `ctexart`。
- 参考项目的数据库、题库数据、图片资产、题库录入/识别/导出其他业务模块。
- 参考项目 PyMuPDF 预览、SQLAlchemy 模型、Flask/其他框架代码。
- 参考项目的 `word_export_helper.py` 大段代码（仅借用「pandoc 缺失时显式降级」的原则，代码为独立实现）。

## 外部工具

- TeX Live 2026（`xelatex`、`pdfinfo`、`pdftoppm`、`exam-zh`、`ctexart`）：本机已装，不随插件分发。
- pandoc 3.15：为本任务下载便携版至用户目录 `C:\Users\15972\bin\pandoc.exe`（另存副本 `C:\Users\15972\bin\pandoc\bin\pandoc.exe`），不随插件 zip 分发；插件运行期自动探测，缺失时显式降级。
