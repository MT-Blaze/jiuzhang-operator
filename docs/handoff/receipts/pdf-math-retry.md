# 回传单 · 云端 OCR 识别缺字公式块（#50 PDF-MATH-RETRY）

【回执编号】 #PDF-MATH-RETRY-01
【回执时间】 2026-11-30
【执行结果】 机制落地并验证通过（诊断坐实、最小修复生效、三份预警文件首拆、快门禁绿）；
　　　　　　　诚实债：Q1/Q15/Q19 仍整题未解析（供应商侧对细小单字的持续空回），见【未决问题与偏离】。
【基线】 operator / plugins 两仓均 `ahead=0`（本地提交前）。提交用瞬态身份
`git -c user.name=MT-Blaze -c user.email=tianxiulaoshi@163.com`；不 push。

## 【改动清单】

插件仓（jiuzhang-plugins）：

- 修改 `src/org.jiuzhang.editor/backend/ingest/recognize/formula.py`
  - 新增 `UPSCALE_FACTOR = 2`、`upscale_png(png, factor=2)`（纯放大，读不出回空字节）、
    `dispatch_piece(entry, crop, origin, item)`（缺字块空回→2× 重试一次；位图块不重试；
    原 `dispatch` 不动）。
- 修改 `src/org.jiuzhang.editor/backend/ingest/recognize/combo.py`
  - `run_combo` 内层 `for span` 改调 `dispatch_piece`；`break`-on-any-empty 语义保留。
- 修改 `src/org.jiuzhang.editor/plugin.toml`：`version 2.27.2 → 2.27.3`，`min_host_version` 仍 1.2.1。
- 修改 `plugins.json`：editor 版本 2.27.3 ＋ changelog（#PDF-MATH-RETRY 三条）。
- 修改 `plugins/org.jiuzhang.editor.zip`：重打。

底座仓（jiuzhang-operator）：

- 修改 `tests/test_text_direct_combo.py`：`_run` 增 `dispatch_side_effect` / `upscale` 打桩；
  新增 3 例（首发空→2× 补回；两空→整题兜底；位图块不重试）。
- 修改 `docs/PLUGIN_SPEC.md`：版本表按 plugin.toml 单源校正 editor 2.12.2→2.27.3、
  bank-engine 3.0.0→3.2.2、dashboard 1.0.1→1.0.7。
- 新增 `app/core/content/question_text.py`(189)；修改 `app/core/content/question_parser.py`(521→354)。
- 新增 `app/api/workspace_support.py`(127)；修改 `app/api/workspaces.py`(499→401)。
- 新增 `static/css/workspace_context.css`(114)；修改 `static/css/workspace.css`(497→385)、
  `static/workspace.html`（按序挂载新样式）。

禁改区自查：`LICENSE`／`docs/AGENTS.md`／`app/core/question_contract.py`／`data/` 零触碰；
`app/core/content/latex_style_dict.py`（冻结 506）零改；`tools/onnx_probe.py`（他人未跟踪）
未 stage／未改；`model_prefs.toml`／`models/`／`__pycache__`／`.system_generated/` 未入库。

## 【包结构自检】

`plugins/org.jiuzhang.editor.zip`：696.8 KB / 209 项；含 `dispatch_piece`、`upscale_png`、
`version = "2.27.3"`；剔除 `model_prefs.toml` / `models/` / `__pycache__`（实测四项排除均为 True）。

## 【三查结果】

改动插件源与前端/新文件实测（`grep -cF`）：

| 文件 | 行数 | `fetch(` | `parent.document` | `localStorage` |
|---|---:|---:|---:|---:|
| `recognize/formula.py`（插件） | 354 | 0 | 0 | 0 |
| `recognize/combo.py`（插件） | 179 | 0 | 0 | 0 |
| `tests/test_text_direct_combo.py` | 215 | 0 | 0 | 0 |
| `app/core/content/question_text.py` | 189 | 0 | 0 | 0 |
| `app/api/workspace_support.py` | 127 | 0 | 0 | 0 |
| `static/workspace.html` | 289 | 0 | 0 | 0 |
| `static/css/workspace_context.css` | 114 | 0 | 0 | 0 |

请求 id：本卡不新增插件请求，不涉及 `^[A-Za-z0-9_-]{1,80}$` 校验。

## 【测试与探针】

单测（解释器一律 .venv `-m unittest`，逐模块）：

| 模块 | 结果 |
|---|---|
| `test_text_direct_combo`（新增 3 例） | **10/10 OK** |
| `test_missing_math_images` / `test_pdf_math_loss` / `test_ingest_triage` / `test_ingest_scan` / `test_ingest_routing` | 合集 **90 OK** |
| `test_question_parser` / `test_clean_latex` / `test_latex_style_dict` / `test_build_documents_shapes` / `test_tikz_render` | **143 OK** |
| `test_workspace_pure_release` / `restart` / `delete` / `isolation` / `textbook_scope` | **82 OK（skip 2 既有）** |
| workspace css 契约 9 份（dock_copy/interaction/settings_page/sidebar_right_slot/splitpane/stage_canvas/stage_tab_group/fold_state/workspace_sidebar） | **205 OK** |
| `test_file_size_contract` | **13/13 OK** |

快门禁：`bash scripts/check-quick-gate.sh` → **PASS（5/5）**；三份目标文件已退出 451–550 预警区。

全量回归（真跑 `tools/run_all_tests.py`，日志含 rc，未 tail/未截断）：
`.system_generated/pdf-math-loss-50/full-regression.log` → **144 模块 / 2820 用例 / 失败模块 0 / rc=0（全绿）**。
首轮红如实记录：首轮 rc=1，唯一红 `test_command_registry`（editor 期望版本钉 `2.27.2`，插件已 `2.27.3`），
改为 `2.27.3`（`min_host_version` 仍 `1.2.1`，对齐单源、非放宽）后单跑 35/35 OK，复跑全量 rc=0。

真机探针（隔离 `JZO_DATA_DIR/ENV/PLUGINS`，座 cloud_vision「云端 AI OCR」/小力孩，真调用）：

- 诊断 `diag.json`（20 次）：6 块逐块重试/2× 放大/0.5pt 紧裁，原始响应全留。
- e2e `e2e.json`（51 次，`dispatch_piece` 与 run_combo 同段重试；隔离库无 pending 批次，
  未落库）：Q1 16 调用（空 idx0,1,2,7；idx6 重试补回 `v`）、Q15 12 调用（空 idx0,6,7）、
  Q19 23 调用（空 idx1,3,10,13,16；idx12 重试补回 `V`）；三题均未解析。

## 【诊断结论摘要】

三条叠加，非单一随机/系统：(a) 裁图污染仅 #49 探针 2pt padding 引入，产品精确 bbox 本就干净
（q19_14 干净 `x`；q15_08 紧裁得 `AB`）；(b) 细小斜体字系统性空回（2× 可救一部分，q15_00 类需 4×）；
(c) 供应商侧跨时随机翻转（同块早先 OK 后空）。修复取「仅缺字块空回→2× 重试一次」，不硬上 4×。

## 【未决问题与偏离】

1. **三题仍整题未解析**：机制提高单块成功率（运行内补回 2 块），但供应商对 20–30px 单字形
   持续空回，Q1/Q15/Q19 仍判未解析——供应商稳定性真实上限，非机制缺陷。
2. **q15_00 类需 4×**：受控探针示 2× 不足、4× 才认出「A」；本卡只上 2×（控成本）。后续可在
   `dispatch_piece` 增设「2× 仍空→4× 一次」分级并单独评成本。
3. **e2e 未落库**：隔离库无 pending 批次（无 batch/资产/页图备份），用同段重试函数逐块取证，
   非 `run_combo` 完整落库。
4. **文档结构性债**：`docs/PLUGIN_SPEC.md` 的 `org.jiuzhang.chat` 行与 §915 仍指向已删除插件；
   `org.jiuzhang.bank-console` 未入官方表。属本次仅版本对齐范围外，需先核命令数再改。
5. 诊断/验收座均为云端供应商（小力孩），结论对其它座不必然成立。
6. push 默认 HOLD，仅报两仓 ahead（见提交节）。
