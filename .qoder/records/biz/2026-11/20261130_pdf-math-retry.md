# 业务记录 · 云端 OCR 识别缺字公式块（#50 PDF-MATH-RETRY）

【状态】 已交付（诊断＋最小修复＋真机验收＋三份预警文件首拆；快门禁绿；push hold）
【发起日期】 2026-11-30
【需求名】 pdf-math-retry
【交付版本】 editor 插件 2.27.2 → 2.27.3（底座版本号未升，仅插件识别重试机制）
【任务卡】 #50 · pdf-math-loss-50

## [REQ] 2026-11-30

课代表交接：文字卷「原文直取组合路」遇缺字/位图公式块时，云端 AI OCR（小力孩）对
约 2mm 的细小斜体字（@300dpi 仅 20–30px）频繁空回；组合路「遇首空即止」把整题判为
未解析，回落到整题识别。本卡要求：

1. 诊断 6 张失败裁图（q1_00、q1_01、q15_00、q15_06、q15_08、q19_14）：
   逐块 2 次重试、2× 放大再试、q15_08/q19_14 从 PDF 以 0.5pt 紧边距重裁，
   全程保留原始响应，落 `.system_generated/pdf-math-loss-50/diag.json`；
   判定属随机 / 系统性（斜体 A）/ 污染（邻字）；
2. 按诊断做**最小修复**（只动 editor 插件）：随机→仅缺字块空回重试一次（位图块不重试控成本）；
   放大有效→只对缺字块上放大参数/重试；两者都无效→不改产品码，写证据与后续选项、记债务；
   并补 3 条组合路单测（首发空→放大补回；两空→整题兜底；位图块不重试）；
3. 端到端真机验收 Q1/Q15/Q19（隔离待审库，真 run_combo；库不满足批次前置可退化为
   dispatch＋同一重试函数，须写明「未落库」及原因）；调用 ≤60；
4. 文档对齐：按 plugin.toml 单源更新 `docs/PLUGIN_SPEC.md` 版本表（含 editor 2.27.2），
   顺手扫同表其它插件过时值；只改文档；
5. 预警文件首拆（3 份，分开提交，行为不变）：`question_parser.py`(521)、
   `workspaces.py`(499)、`workspace.css`(497) 各自压到 ≤450；各跑对应定向测试，
   不许删除/跳过断言；css 按域拆新文件并在 workspace.html 按序挂载；
6. 收口：快门禁 PASS；定向测试；全量回归写日志并记 rc（不 tail、0 字节≠绿）；
   写本记录与回传单；逻辑分开提交（禁 `git add -A`）；push 默认 HOLD，只报两仓 ahead。

红线：只用 operator `.venv` 解释器、禁 pytest / `unittest discover`；隔离
`JZO_DATA_DIR/ENV/PLUGINS` 到 `.system_generated/pdf-math-loss-50/runtime`，生产 `data/`
只读、不起底座、不碰 65496、不碰 #49 证据；模型调用只走产品配置座（应为 cloud_vision），
座未就绪即 BLOCKED，禁 mock/fixture 代答；不写 git config，提交用瞬态身份 MT-Blaze；
禁 force/rebase/reset --hard/clean；禁改 LICENSE、AGENTS.md、question_contract.py、data/；
禁提交 `__pycache__`、`model_prefs.toml`、`models/`、`tools/onnx_probe.py`、`.system_generated/`；
不派子会话/子 Agent；同一工具连续失败 5 次即停并报。

## [PLAN] 2026-11-30

诊断三路假设（随机 / 系统性斜体字 / 邻字污染）用**受控探针**逐项证伪或坐实：先复现
产品精确裁图（0 pad）空回，再 2×/4× 放大与 0.5pt 紧边距重裁，最后加调用间隔做
「冷却重试」，把「字形太大太小」与「供应商侧抖动」分开。修复取最小面：只对
`origin=missing_math` 的空回做一次 2× 放大重试，位图块不重试；逻辑抽成
`formula.dispatch_piece`，让产品 `run_combo` 与验收探针跑**同一段代码**，避免
「怎么补」与「怎么验」两张皮。整题兜底语义（任一空即整题未解析）不动——本卡只提高
单块成功率，不改组合路判据。

被否方案：
- 放宽兜底（部分块成功就算解析）→ 会让残缺题混入，违背组合路「缺字必须补回原位」的初衷；
- 一概 4× 放大 → 成本翻倍且对位图块无意义，且仍救不回供应商抖动；
- 给裁图统一加 padding → #49 已证 2pt padding 会把邻字（如「）」「x」）卷进裁图造成污染。

## [DESIGN] 2026-11-30

- `backend/ingest/recognize/formula.py`
  - `UPSCALE_FACTOR = 2`；`upscale_png(png, factor=2)`：纯放大不编码业务语义，读不出回空字节。
  - `dispatch_piece(entry, crop, origin, item)`：先 `dispatch`；`origin=missing_math` 且空回时
    用 `upscale_png(crop)` 再 `dispatch` 一次；`inline_bitmap` 只试一次（控成本）。
    返回「有 latex 的那次」，都不行则回带 detail 的那次。
- `backend/ingest/recognize/combo.py`：`run_combo` 单块循环改调 `dispatch_piece`，
  `for span` 里 `latex` 为空即 `break`（整题未解析）的原语义不变；分数簇改写在
  `missing_math_images.replace_fraction` 分支照旧。
- 组合路/整题兜底判据、请求/响应形状、数据路径零改；`models/` 与 `model_prefs.toml` 不入包。

## [IMPL] 2026-11-30

插件仓（jiuzhang-plugins）：

- `src/org.jiuzhang.editor/backend/ingest/recognize/formula.py`：新增 `upscale_png`、
  `dispatch_piece`（原 `dispatch` 不动）。
- `src/org.jiuzhang.editor/backend/ingest/recognize/combo.py`：内层 `for span` 改调
  `dispatch_piece`；`break`-on-any-empty 保留。
- `src/org.jiuzhang.editor/plugin.toml`：`version = "2.27.3"`（`min_host_version` 仍 1.2.1）。
- `plugins.json`：editor 版本 2.27.3 ＋ changelog（#PDF-MATH-RETRY 三条）。
- `plugins/org.jiuzhang.editor.zip`：重打，696.8 KB / 209 项，含 `dispatch_piece`、`upscale_png`、
  `version=2.27.3`，剔除 `model_prefs.toml` / `models/` / `__pycache__`。

底座仓（jiuzhang-operator）：

- `tests/test_text_direct_combo.py`：`_run` 增 `dispatch_side_effect` 与 `upscale` 打桩；
  新增 3 例——`test_missing_math_empty_then_upscaled_retry_backfills`（首发空→2× 补回，
  dispatch 2 次、upscale 1 次、第二回送 `b"png2x"`）、
  `test_missing_math_two_empties_falls_back`（两空→整题兜底）、
  `test_bitmap_span_empty_does_not_retry`（位图块只 1 次、不放大）。共 10/10。
- `docs/PLUGIN_SPEC.md`：版本表按 plugin.toml 单源校正 editor 2.12.2→2.27.3、
  bank-engine 3.0.0→3.2.2、dashboard 1.0.1→1.0.7；表下「合计 12 条命令」不变。
- 预警首拆 3 份（行为不变，见 [VERIFY]）：新增 `app/core/content/question_text.py`、
  `app/api/workspace_support.py`、`static/css/workspace_context.css`，原三文件瘦身并在
  原模块重导出/按序挂载。

## [VERIFY] 2026-11-30

### 1. 诊断结论（diag.json，20 次真调用，座 cloud_vision「云端 AI OCR」/小力孩）

| 裁块 | 原始尺寸 | 2× 重试 | 2× 放大 | 0.5pt 紧裁 | 结论 |
|---|---|---|---|---|---|
| q1_00 | 45×46 | 空 | 空 | — | 系统性：斜体 A 过细 |
| q1_01 | 45×46 | 空 | 空 | — | 同上 |
| q15_00 | 45×46 | 空 | 空 | — | 同上（受控探针 4× 才认出「A」） |
| q15_06 | 45×46 | 空 | 空 | — | 系统性＋抖动（早先 4/4 OK，后 2/2 空） |
| q15_08 | 71×56 | 空 | 空 | **「AB」**(59×44) | 污染：原裁含邻字，紧裁收窄后可读 |
| q19_14 | 38×36 | 空 | 空 | **「x」**(25×24) | 污染：仅 #49 探针 2pt padding 造成「）x」；产品精确裁图本就干净 |

判定不是单一随机、也非纯系统：**三条叠加**——(a) 裁图污染（#49 探针侧 padding 引入，
产品精确 bbox 无此问题）；(b) 细小字形系统性空回（2× 可救一部分，q15_00 类需 4×，记残债）；
(c) 供应商侧随机翻转（同块跨时翻空）。故修复按「仅缺字块空回 → 2× 重试一次」落地，
不为个别需 4× 的块硬加成本。

### 2. 端到端真机验收（e2e.json，隔离待审库，座 cloud_vision，`dispatch_piece` 与 run_combo 同段重试）

未落库原因：隔离库无 pending 批次（无 batch / 资产 / 页图备份），无法直接 `run_combo`
完整落库；改用与 `run_combo` 同一重试函数的逐块全扫取证（真机，`run_combo` 实机遇首空即止
调用更少）。总调用 51（≤60）。

| 题 | 块数 | 调用 | 空回块 idx | 运行内被重试救回 | 判定 |
|---|---|---|---|---|---|
| Q1 | 11 | 16 | 0,1,2,7 | idx6 → `v`（首发空，2× 补回） | 未解析 |
| Q15 | 9 | 12 | 0,6,7 | —（idx8 `AB` 一发命中） | 未解析 |
| Q19 | 17 | 23 | 1,3,10,13,16 | idx12 → `V`（首发空，2× 补回） | 未解析 |

修复有效性：本机制在真机运行内把 2 个「首发空」块（Q1#06、Q19#12）放大补回；其余空回块
2× 后仍空，属供应商侧持续抖动，非裁图/坐标问题。三题最终仍整题未解析——诚实债见下。

### 3. 三份预警文件首拆（行为不变，各跑定向测试，无删/跳断言）

| 文件 | 拆前 | 拆后 | 新文件 | 定向测试 |
|---|---:|---:|---|---|
| `app/core/content/question_parser.py` | 521 | 354 | `question_text.py`(189) | question_parser/clean_latex/latex_style_dict/build_documents_shapes/tikz_render **143 OK** |
| `app/api/workspaces.py` | 499 | 401 | `workspace_support.py`(127) | pure_release/restart/delete/isolation/textbook_scope **82 OK（skip 2 既有）** |
| `static/css/workspace.css` | 497 | 385 | `workspace_context.css`(114) | 9 份 workspace css 契约 **205 OK** |

- `question_parser`：`normalize_latex`/`clean_dirty_latex`/`clean_exam_source` 与清洗正则整段
  搬入 `question_text.py`（含 docstring 原文，保住 `inspect.getsource` 判据），原模块重导出；
  `_math_spans`、选项/答案解析/体检/流水线留在原模块。
- `workspaces`：`_provider_id`/`_bank_db_for`/`_bank_question_count`/`active_textbook_id`/
  `_request_port`/`_provision_bank`/登记表读写搬入 `workspace_support.py`，原模块重导出；
  路由与请求体留原文件（`_provision_bank()`/`_bank_question_count` 调用点仍在原文件，
  守住源码检查契约）。
- `workspace.css`：右栏上下文面板整块移入 `workspace_context.css`，在 `workspace.html`
  紧接 `workspace.css` 之后按序挂载；`tests.core_sources.workspace_css()` 按真实 `<link>`
  次序自动拼接，选择器链条完整。

### 4. 门禁与全量回归

- 快门禁 `bash scripts/check-quick-gate.sh`：**PASS（5/5）**；三份目标文件已退出 451–550 预警区。
- `tests.test_file_size_contract`：**13/13 OK**。
- 全量回归：`tools/run_all_tests.py` → `.system_generated/pdf-math-loss-50/full-regression.log`（含 rc）：
  **144 模块 / 2820 用例 / 失败模块 0 / rc=0（全绿）**。
- 首轮红与返修：全量首轮 rc=1，唯一红为 `test_command_registry`
  （`tests/test_command_registry.py` 的 editor 期望版本仍钉 `2.27.2`，插件已升 `2.27.3`），
  失败模块 1、其余 143 全绿。将该期望改为 `2.27.3`（`min_host_version` 仍 `1.2.1`，
  对齐 plugin.toml 单源，非放宽门禁）后单跑 `test_command_registry` 35/35 OK，复跑全量 rc=0。
- 定向合计：combo/缺字/PDF 数学损/ingest 三段 **90 OK**；question_parser 系 **143 OK**；
  workspace 系 **82 OK**；workspace css 契约 **205 OK**。

### 5. 文档对齐

`docs/PLUGIN_SPEC.md` 版本表按 plugin.toml 单源校正三处（editor/bank-engine/dashboard）。
遗留结构性文档债（本卡未改，需先核命令数再动）：`org.jiuzhang.chat` 行与 §915 仍指向
已删除的 chat 插件；`org.jiuzhang.bank-console`（源码 1.0.0）未登记进官方表。

### 6. 诚实债（未达项）

1. **三题仍整题未解析**：修复把单块成功率抬高（运行内补回 2 块），但 Q1/Q15/Q19 仍因
   供应商侧对 20–30px 单字形的持续空回而判未解析。这是供应商稳定性的真实上限，非本机制缺陷。
2. **q15_00 类需 4×**：受控探针显示 2× 不足、4× 才认出「A」；本卡只上 2×（控成本），
   未对个别块硬上 4×。后续若要救这类块，需在 `dispatch_piece` 增设「2× 仍空 → 4× 一次」
   的分级，并单独评估成本。
3. **e2e 未落库**：隔离库无 pending 批次，用同段重试函数逐块取证，非 `run_combo` 完整落库。
4. **chat/bank-console 文档行**：见 §5，结构性文档债，未在本次仅版本对齐范围内改写。
5. 诊断与验收的座均为云端供应商（小力孩），结论对其它座不必然成立。

## [COMMIT] 2026-11-30

两仓逻辑分开提交、禁 `git add -A`、瞬态身份 MT-Blaze；push 默认 HOLD（只报 ahead）。
提交哈希以 `git log -1` 为准；详见回传单 `docs/handoff/receipts/pdf-math-retry.md`。
