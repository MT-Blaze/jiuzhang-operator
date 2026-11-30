# #52 识别回填清洗（折行/记号/作答位）＋两栏对齐复现修复

- 日期：2026-11-30
- 版本：editor 2.27.4 → 2.27.5（底座版本未升）
- 结论：全绿；push HOLD。

## 绿（达成项）

- **清洗单源**：作答位/折行/记号规则统一落在 `app/core/content/question_text.py`（本卡新增 190 行，规则段 198–379 行）：`clean_answer_slot`（选择→`\paren`，多选先加「（多选）」再补 `\paren`，即 `（多选）\paren`；填空空括号/空下划线/连续下划线→`\fillin`；解答/证明不动）、`merge_wrapped_lines`（句末标点/新编号/环境/选项为界，≤4 位数字碎片不并＋警告）、`normalize_math_symbols`（仅数学段，`\Delta ABC→\triangle ABC`、`\cosC→\cos C`，`\cosh/\sinh/\tanh` 不动）、`clean_recognized_text`（幂等，二过 changed=False）。
- **SDK 门面**：`jzo_plugin_sdk/content/question_text.py`（11 行，与 latex_norm 同款 `__getattr__` 转发）＋ `content/__init__.py` 的 `__all__` 登记，插件零复制复用。
- **三处接入**：插件 `backend/ingest/intake/text.py`（`_document`/`build_documents` 带 warnings）、`backend/ai/recognition/recognize.py`（`normalize_question`/`recognize`/`solve`）、`backend/ai/recognition/exam_source.py`（`ensure_choice_bracket` 改调底座单源）；`dist/core_exam_source.js` 同步 `（多选）\paren` 实现。
- **对齐修复**：`dist/ui_columns.js`（800 行上限内）行高先清后量（`cell.style.minHeight=""` 再测）＋三栏捕获阶段 `load/error` 监听＋`requestAnimationFrame` 单帧合并重排。假宿主＋Playwright 复现：修前三栏 absTop 错一行（timeline3），修后 t0/30/120/400/1200 逐行相等（fixed/report.json）。快门禁改动后复跑 PASS 5/5。
- **定向回归**：8 模块 329 例全 OK（directed.log 末行 OK，rc=0）。
- **8 真红修复**：7 条 `test_build_documents_shapes` 快照（`tests/fixtures/bdp01/before.toml` q1/q2/q4/q5/q7/q8/q9 题干）改为 `（多选）\paren` 新口径；1 条 `test_editor_contract` 旧 JS 字符串断言（DUP_BRACKET/「（  ）」）换成新实现断言（EMPTY_BRACKET/PAREN_TOKEN/`if (!kept) text += "\\paren"`）。
- **发行物版本四处一致 2.27.5**：`src/org.jiuzhang.editor/plugin.toml`、`plugins.json` 条目、zip 内 `plugin.toml`、命令注册表 `tests/test_command_registry.py`＋`docs/PLUGIN_SPEC.md` 版本表。
- **全量回归**：干净单进程 `tools/run_all_tests.py` → 145 模块 / 2835 用例 / 失败模块 0 / 全绿 / rc=0（full2.log）。

## 失败（历史，已处置，无残留红）

- 首次全量 full.log RC=1：100 红（failures=13, errors=87, skipped=11）中，**92 红为并发双开互踩 tmp pending 库**（PendingError「结构版本 99 超支持 11」、占位守卫计数 57!=1 等），相关模块单跑全部复绿；其余 8 红为口径旧断言（见上「8 真红修复」）。后续全量一律单进程运行，禁并发 discover。
- 旧 full.log 作废，以 full2.log 为准（sha256 2c90aea98684437f4ce08671e21200dc206105db18505ac9d740652acb754fa0）。

## 阻塞

- **push 仍 HOLD**：#49/#50/#51/#52 均未推（operator ahead 5、plugins ahead 3）。
- 旧欠账与本卡无关：#33 变量恢复、q15_00 4×重试、Vulkan RDNA1 大图 hang。

## 附

- 提交：
  - operator `c81ee85` feat(editor): 2.27.5 识别回填清洗统一（#52）（11 文件，+431/−19）
  - plugins `a68757e` feat(editor): 2.27.5 识别回填清洗统一（#52）（8 文件，+105/−47）
- 证据哈希：
  - zip `1fc438712cd6795cddb5d9b4f19525a9eb28a9085012674e5b45fb89d6abae9b`（714194 B，209 条目，无 pycache/pyc/db）
  - full2.log `2c90aea98684437f4ce08671e21200dc206105db18505ac9d740652acb754fa0`
  - directed.log `d173d91e73ae18fdf98b7b3b9a3e827ede7e4b456a9526218bca32d39a538e29`
  - quick_gate2.log `fd3888137c5d849ce6cb57a3c137f799c2f8dcf192a80f52f25fe68cae98ba56`
- 证据路径（`.system_generated/ingest-cleanup-52/`）：`harness.html`、`repro_align.py`、`smoke_clean.py`、`before/`、`before2/`、`imgcase/`、`timeline/`、`timeline2/`、`timeline3/`、`fixed/`（report.json＋align_*.png）、`full.log`、`full2.log`、`directed.log`、`quick_gate.log`、`quick_gate2.log`、`status.txt`。
- 组卷 `\paren` 导出仅报告：`ui_rich.js:131` 以行内 `mathNode` 渲染，安全，未改动。
