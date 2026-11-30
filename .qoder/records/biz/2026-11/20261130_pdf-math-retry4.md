# 业务记录 · 缺字公式块 4× 分级重试（#53 pdf-math-retry4）

【状态】 已交付（代码＋单测＋真机复验＋回归＋两仓提交；push HOLD）
【发起日期】 2026-11-30
【需求名】 pdf-math-retry4
【交付版本】 editor 插件 2.27.5 → 2.27.6（底座版本号未升）
【任务卡】 #53 · pdf-math-retry4-33（清 #50 残债「q15_00 类需 4×」）

## [REQ] 2026-11-30

#50 结论：缺字块 2× 放大重试能救一部分硬空回，q15_00 一类需 4× 才认出；
当时为避免给所有块硬加成本，只上 2×，并明确记债「后续需在 dispatch_piece 增设
2× 仍空 → 4× 一次的分级」。本卡要求：

1. formula.py 新增 RETRY_UPSCALE_FACTOR = 4，dispatch_piece 改分级：
   missing_math 首发空 → 2× 再试 → 仍空 → 4× 再试一次（最多 3 次调用），
   任一次非空 latex 立即返回；位图块保持 1 次；docstring 说明成本。
2. 不改整题兜底语义，不做部分回填。
3. 单测补 4 例并同步修正旧 2 次调用断言，禁删/跳旧断言。
4. 版本五处同步（plugin.toml / plugins.json+changelog / zip / PLUGIN_SPEC 版本表 /
   test_command_registry EXPECTED）。
5. 真机复验 Q1/Q15/Q19，复用产品同一 dispatch_piece（怎么补＝怎么验），
   记录每块原始尺寸、首发/2×/4× 结果、救回与调用数；上限 120 次调用、基线 51。
6. 收口：定向＋快门禁＋单进程全量；两仓分别提交；push HOLD。

## [PLAN] 2026-11-30

分级而非「一概 4×」：放大只在空回时发生，首发命中不花额外调用、2× 命中不试 4×，
成本只落在硬空回块上；仍不碰整题兜底判据（任一空即整题未解析），避免残缺题混入。
真机侧沿用 #50 的隔离库取图逻辑（300dpi 精确 page_box 裁块，不加 padding），
外层包一层计数/留包 wrapper 记录每一档回包，内部仍调用产品 dispatch_piece 本体。

## [DESIGN] 2026-11-30

`backend/ingest/recognize/formula.py`
- `RETRY_UPSCALE_FACTOR = 4`；`upscale_png(png, factor)` docstring 改「逐级放大」。
- `dispatch_piece`：首发 dispatch → 有 latex 或非 missing_math 或空裁图即返回；
  否则 `for factor in (UPSCALE_FACTOR, RETRY_UPSCALE_FACTOR)` 逐级放大再 dispatch，
  任一次非空即返回，全空返回最后一次 outcome。最多 3 次调用。
- combo.py 调用点、整题兜底、请求/响应形状、数据路径零改。

## [IMPL] 2026-11-30

插件仓（jiuzhang-plugins）：
- `src/org.jiuzhang.editor/backend/ingest/recognize/formula.py`：+RETRY_UPSCALE_FACTOR，
  dispatch_piece 分级重试（357 行）；sha256 `1dd6358cbd5c1e7155538862b9ad22572f6a3253a04cf46568abda036cd72026`。
- `src/org.jiuzhang.editor/plugin.toml`：2.27.6（min_host_version 仍 1.2.1）。
- `plugins.json`：editor 2.27.6 ＋ changelog「缺字块 2× 仍空再试 4× 一次」。
- `plugins/org.jiuzhang.editor.zip`：重打 209 条目 / 714293 B，zip 内 plugin.toml=2.27.6，
  含分级代码；无 `__pycache__`/`.pyc`/`.db`/`model_prefs.toml`/`models/`；
  sha256 `9186d315ff99c8b0a10334b0e4c6e2d7d3a0e831a25025286b2af9fb7f8784aa`。

底座仓（jiuzhang-operator）：
- `tests/test_text_direct_combo.py`：upscale 打桩改按 factor 返回（2×→png2x、4×→png4x）；
  旧「两空整题兜底」改三空三调用；新增 `DispatchPieceRetryTest` 4 例——
  4× 补回（恰 3 调用、送 png2x/png4x）、2× 命中不试 4×（恰 2 调用）、
  位图块只 1 调用、三次全空返回最后一次 outcome。
- `tests/test_command_registry.py`：editor 期望版本 2.27.6。
- `docs/PLUGIN_SPEC.md`：版本表 editor 2.27.6。

## [VERIFY] 2026-11-30

### 1. 真机复验（e2e.json / diag.json，座 cloud_vision「云端 AI OCR」/小力孩）

隔离 runtime：`JZO_DATA_DIR` 指 `.system_generated/pdf-math-retry4-33/runtime/data`
（内含生产 config.toml 副本，无密钥），`JZO_ENV_FILE` 只读指向生产
`data/workspaces/default/.env`；生产 `.env` sha256 运行前后一致
（`074bc410…1831b4`），未复制、未打印密钥。逐块调用产品 `dispatch_piece` 本体
（与 run_combo 同一函数），外层仅计数/留包。总调用 **58**（上限 120；2026-11-30 基线 51，**+7**）。

| 题 | 块数 | 调用 | 首发命中 | 2× 救回 | 4× 救回 | 空回块 | 判定 |
|---|---:|---:|---:|---|---|---|---|
| Q1 | 11 | 17 | 8 | — | — | 0,1,7 | unresolved |
| Q15 | 9 | 13 | 6 | 0,7（→A、B） | 1（→B） | — | **filled** |
| Q19 | 17 | 28 | 11 | 12（→V） | — | 1,3,10,13,16 | unresolved |

- 4× 实打实救回 **Q15#1**：裁块 29×29 → 58×58 → 116×116，三档依次
  「空回 / 空回 / B」。这是 2× 上限下 Q15 会整题兜底的那一块，4× 把 **Q15 从整题兜底
  拉成可解析（9/9 块全部回填）**。
- 成本：走到 4× 的块共 9 个（Q1 3、Q15 1、Q19 5），每个多花 1 次调用，即比 2× 上限多 9 次；
  命中 2× 的 3 块不多试 4×，首发命中的 25 块零额外调用。
- 与基线 51 的 +7 属供应商侧翻空差异（基线 Q1#06 靠 2× 救回，本次首发即中；
  基线 Q15 空块 0/6/7，本次 0/7 靠 2×、1 靠 4× 全部救回）。
- **仍有系统空回**：Q1#0/#1/#7（29×29、28×29、20×27）与 Q19#1/#3/#10/#13/#16
  （≈19×20）三档全空，返回「模型没认出题干；题图可能太糙或不是题目。」——
  属供应商对极小单字形的系统性上限，非裁图/坐标问题；Q1、Q19 仍整题兜底（如实记残债）。
- 未落库原因：隔离库无 pending 批次（无 batch/资产/页图备份），无法直接 run_combo
  完整落库；用同一 dispatch_piece 逐块全扫取证（run_combo 实机遇首空即止，调用更少）。

### 2. 定向与门禁

- 定向：`test_pdf_math_loss`＋`test_text_direct_combo`＋`test_ai_recognize`＋
  `test_command_registry` 共 **84 例 OK**；`test_ingest_scan` **16 例 OK**（.venv 解释器）。
- 快门禁 `bash scripts/check-quick-gate.sh`：**PASS（5/5）**，日志 `quick_gate.log`
  sha256 `5b5606449f62d2b8e6007adc6c92c7d2e101508009ce9c459ac970eb529ae09e`。

### 3. 全量回归

先 `wmic` 确认无残留 run_all/unittest 进程；单跑
`tools/run_all_tests.py > .system_generated/pdf-math-retry4-33/full.log 2>&1`：
**145 模块 / 2839 用例 / 失败模块 0 / rc=0（全绿）**；
full.log 7344 B，sha256 `926802dc0427be100d3369b36229c201d05af431951f4855e521c7242d80d5c7`。

### 4. 证据

- `.system_generated/pdf-math-retry4-33/e2e.json`（sha256 `ed97717c…0b1`，逐块三档原始回包）
- `.system_generated/pdf-math-retry4-33/diag.json`（sha256 `04d1b6dd…ef5c`，三题汇总/基线差）
- `.system_generated/pdf-math-retry4-33/log.txt`（探针原始输出，rc=0）
- `.system_generated/pdf-math-retry4-33/full.log`、`quick_gate.log`、`status.txt`

### 5. 诚实债（未达项）

1. **Q1 仍有 3 块、Q19 仍有 5 块三档全空**：供应商对 ≈20px 单字形持续空回，4× 也救不回；
   两题仍整题兜底。这是供应商稳定性的真实上限，不是本机制缺陷，也不是「变量已恢复」。
2. **Q15 的 filled 属当次真机实测**：供应商侧存在跨时随机翻转，换时段复跑不保证逐块复现。
3. **e2e 未落库**：隔离库无 pending 批次，用同段 dispatch_piece 逐块取证。
4. 结论只对云端座（小力孩）成立，不必然推广到本地公式座。

## [COMMIT] 2026-11-30

两仓逻辑分开提交、逐条 add、瞬态身份 MT-Blaze（仅 plugins）、不写 git config、push HOLD。
提交哈希见 status.txt 与回单。
