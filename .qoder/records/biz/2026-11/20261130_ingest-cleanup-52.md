# 业务记录 · 识别回填清洗统一与两栏对齐修复（#52 INGEST-CLEANUP-52）

【状态】 已交付（口径变更＋对齐修复＋单进程全量全绿＋两仓分别提交；push HOLD）
【发起日期】 2026-11-30
【需求名】 ingest-cleanup-52
【交付版本】 editor 插件 2.27.4 → 2.27.5（底座版本号未升）
【任务卡】 #52 · 识别回填清洗（折行/记号/作答位）＋两栏对齐复现修复

## [REQ] 2026-11-30

课代表交接四条：

1. 识别回填的作答位按题型统一为 exam-zh 命令：选择题 `\paren`（多选先补「（多选）」）、
   填空题 `\fillin`（空括号 / 空 `\underline` / 连续下划线都算空）、解答证明不追加；
   规则只能有一份，插件经 `jzo_plugin_sdk.content` 门面复用底座实现。
2. 题干/选项/解析的折行合并：上一行未以句末标点收尾、下一行不是新编号/新环境/新选项
   就并回；空行分段保留；≤4 位纯数字孤立行视为分数碎片不并、必须显式警告。
3. 只在数学段内收敛漏网记号：`\Delta`+两个以上大写字母 → `\triangle`，
   `\cosC` → `\cos C`，`\cosh/\sinh/\tanh` 不动。
4. 复现并修复「整题重认后中栏源码行与右栏渲染行错开一行」：用本地假批次夹具、
   不许调云端模型；给出前后截图与像素行证据；需要真批次才能复现则记 BLOCKED。
5. 发版 2.27.5、重打 zip、三处索引一致、`tests/test_command_registry.py` 与
   `docs/PLUGIN_SPEC.md` 版本表同步；新增 `tests/test_answer_slot_cleanup.py`；
   定向＋快门禁＋单进程全量，回执三桶、写记录与 status。

红线：不碰 `data/`、生产 65496、`LICENSE`、`docs/AGENTS.md`、`question_contract.py`；
禁提交缓存/密钥/`model_prefs.toml`/`models/`；插件仓瞬态身份 MT-Blaze；push HOLD；
不派子会话；不改宽门禁；500 行红线与插件 JS 800 行上限照旧。

## [PLAN] 2026-11-30

- 单源放底座 `app/core/content/question_text.py`，SDK 只加 `__getattr__` 门面；
- `intake/text.py::_document` 作为文字直取/exam-zh 的最终出口接入，保留入库时
  `\fillin → ＿＿＿＿` 的存量口径；警告经 `warnings` 参数原样上交 `build_documents`；
- `recognize.py::normalize_question`/`solve` 接入同一函数，警告并入 `note` 并新增
  `warnings` 键；`exam_source.ensure_choice_bracket` 改为委托单源；
- 前端 `core_exam_source.js::ensureChoiceBracket` 同步为「删净空括号→保留一个
  `\paren`→没有才补」，多选标记固定在 `\paren` 之前；
- 对齐修复：`ui_columns.js` 行高先清后量＋题图 load/error 单帧合并重排。

## [IMPL] 2026-11-30

底座（operator 仓）：

- `app/core/content/question_text.py`：新增 `_choice_slot`(:234)、`clean_answer_slot`(:262)、
  `merge_wrapped_lines`(:292)、`normalize_math_symbols`(:336)、`clean_recognized_text`(:357)，
  `PAREN/FILLIN` 常量与题型别名表；数学段定位复用 `latex_style_dict.math_spans`。
- `jzo_plugin_sdk/content/question_text.py`（新）＋ `__init__.py` 的 `__all__` 增员。

插件（plugins 仓）：

- `backend/ingest/intake/text.py::_document`：先定题型再统一清洗题干/选项/解析，
  再接 `_FILLIN_RE → ＿＿＿＿`；`warnings` 贯穿 exam-zh 与题号切分两条路。
- `backend/ai/recognition/recognize.py`：`normalize_question(..., warnings)` 与 `solve`
  走同一清洗；`note` 追加警告，返回值新增 `warnings` 列表。
- `backend/ai/recognition/exam_source.py::ensure_choice_bracket`：删本地两张正则表，委托单源。
- `dist/core_exam_source.js::ensureChoiceBracket`：空括号删净、保留首个 `\paren`、
  缺则补 `\paren`，多选追加「（多选）」在作答位之前。
- `dist/ui_columns.js`：行高 `minHeight` 每轮先清后量；`watchAsyncImages` 用捕获阶段
  监听三栏 `load/error`，`requestAnimationFrame` 合并重排（文件恰 800 行，未破上限）。

测试与文档：

- 新增 `tests/test_answer_slot_cleanup.py`（15 例：选择/多选、填空、解答不动、
  折行、数字碎片警告、记号、幂等、非字符串入参）。
- 口径同步：`tests/test_ai_recognize.py`（3 条 `\paren`）、`tests/test_ingest_scan.py`
  （壳题 stem）、`tests/fixtures/bdp01/before.toml`（对照 7 题只改题干结尾）、
  `tests/test_editor_contract.py`（JS 断言改新实现三句）、版本表与 `test_command_registry`；
  `docs/PLUGIN_SPEC.md` 版本表与 `plugin.toml`、`plugins.json`、zip 内清单统一为 2.27.5。

## [VERIFY] 2026-11-30

- 定向：8 模块 329 例 OK（`directed.log`，sha256 d173d91e…38e29）。
- 快门禁：PASS 5/5，复跑于全部改动之后（`quick_gate2.log`，sha256 fd388813…8ba56）。
- 干净全量（单进程 `tools/run_all_tests.py`，逐模块顺序执行）：
  **模块 145 / 用例 2835 / 失败模块 0 / 全绿 / rc=0**（`full2.log`，
  sha256 2c90aea9…54fa0）。
- 旧 `full.log` 的 2835 例 FAILED(failures=13, errors=87, skipped=11)、RC=1 作废：
  92 例为当时两个 discover 并发共享 tmp 中转库的污染（PendingError「结构版本 99」、
  approve_guard 计数漂移等；单跑各自复验为绿），另 8 例是 #52 口径变更后的旧断言，
  现已按新口径同步（7 条快照＋1 条 JS 断言）。
- 对齐复现（本地假批次夹具，零模型调用）：修前 src 固定
  `[33,448,831.25,1215.03,1598.28]`，render 在题图解码后跳成
  `[33,448,831.25,2006.72,2389.97]`；修后全部采样点（0/30/120/400/1200ms）
  三栏逐行相等。证据：`.system_generated/ingest-cleanup-52/timeline3/`（修前，
  `report.json`＋`align_*.png`）与 `fixed/`（修后）。
- 发版核对：`plugins/org.jiuzhang.editor.zip` 内 `plugin.toml` = 2.27.5，
  209 条目、无 `__pycache__`/`.pyc`/`.db`；`plugins.json` 与 changelog 一致；
  operator 仓无根 `plugins.json`，未造。
- 旁证（只报不改）：paper-gen `dist/ui_rich.js` 把 `\paren` 当作**行内公式**交给
  `mathNode()` 渲染（:131），即使它落在 `$…$` 之外也能出排版，故新口径在组卷侧安全。

## [RELEASE] 2026-11-30

- operator 仓：底座单源＋SDK 门面＋测试/文档同步，常规身份提交；
- plugins 仓：editor 2.27.5（源码＋zip＋索引），瞬态身份 MT-Blaze 提交；
- push 两仓均 HOLD，只报 ahead；未写 git config、未 force/rebase/reset/clean；
- 证据目录留档 `.system_generated/ingest-cleanup-52/`（full.log / full2.log /
  directed.log / quick_gate*.log / timeline3 / fixed / harness.html / repro_align.py）。
