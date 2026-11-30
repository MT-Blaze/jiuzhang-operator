# 回传单 · 原文直取数学缺字与分数错位（#PDF-MATH-LOSS-01）

【回执编号】 #PDF-MATH-LOSS-01-01
【回执时间】 2026-11-22
【实际耗时】 未计时（会话压缩后续作）
【执行结果】 成功（A 已单独提交；B 结构/伪模型测试绿，真模型回填欠账如实列后）

基线：operator `07b4aed`。本卡两笔本地提交，**不 push**：

| 笔 | 提交信息 | 哈希 |
|---|---|---|
| A（止血） | `fix(ingest): #PDF-MATH-LOSS-01 数学缺字检测与原文直取回退` | `22cb4e4` |
| B（补准） | `feat(ingest): #PDF-MATH-LOSS-01 缺字与分数公式图回填` | 以 `git log -1` 为准 |

真实靶卷：`E:\15972\Desktop\模拟1.pdf`（只读，未复制、未改动）。基线事实：5 页、
19 题；文本层 `text_chars=2487`、`missing_chars=458`（15.5%）、15 道题可直取。

## 【改动清单】

### A（止血，`22cb4e4`）

| 文件 | 改动 |
|---|---|
| `app/core/ingest/render/pdf.py` | `pdf_text_health` 增加 `missing_lines` / `max_line_missing` / `math_loss`；新增 `math_loss_of`：缺字 ≥20、缺字行 ≥3、缺字占比 ≥5% 三条同时满足才判数学缺字 |
| `app/core/ingest/route.py` | `route_payload` / `scan_route` 带 `math_loss` 与 `missing_lines`；数学缺字卷按无文本层处理，原文直取停用，提示改走切图识别 |
| `app/core/ingest/service.py` | `math_loss=true` 时 `auto_split_pages(..., text_direct=False)`，先落占位壳再交切图识别 |
| `tests/test_pdf_math_loss.py` | 合成健康数据覆盖 458/15.5% 判真、干净卷判假、19/20 与 4.9%/5.0% 边界、路由回退 |

### B（补准，本笔）

| 文件 | 改动 |
|---|---|
| `app/core/ingest/recognize/missing_math_images.py`（新增，381 行） | 用真实字形框检测同行连续缺字与上下堆叠分数簇；输出与既有公式 span 同形（`bbox/page_box/origin="missing_math"/line_text/text/latex`），分数簇附 `fraction_lines` 目标；`replace_fraction` 整簇原位替换，位置不唯一返回 `None`，绝不猜 |
| `app/core/ingest/render/regions.py` | `_pdf_text_lines(want_boxes=True)` 记 `missing_boxes`，纯缺字行（分数分母常独立成行）保留坐标；默认模式不产出空行、缺字计数与旧行框不变 |
| `app/core/ingest/recognize/formula.py` | `discover_spans` 把缺字 span 并进 `inline_formula_images.merge_spans`；`run_combo` 先回填单行缺字，再按簇替换分数；分数定位失败整题进 `no_coord_indexes` 走整题重认并显性记失败，不静默丢变量 |
| `app/core/ingest/recognize/inline_backfill.py` | 锚点扫描遇到纯缺字空行不再提前 `break`，继续找有字的相邻行，避免新增空行挡住既有行内公式缝位 |
| `app/core/ingest/intake/boundaries.py`（新增，65 行） | 边界单源：页脚 `数学试题第 N 页（共 N 页）`、节标题 `一、选择题/二、多选题/三、填空题/四、解答题` 整行剥除；主问题题号只认行首 `1.`/`1、`/`第 1 题`，`（1）` 小问不再冒充题号 |
| `app/core/ingest/intake/text.py` | `_split_numbered` 优先按主问题题号成串切段，只有整卷全是小问标号时才退回旧口径；切前剥页脚/节标题，根治 15 题以后被并题与页脚入题干 |
| `app/core/ingest/route_flags.py`（新增，39 行） | 从 `route.py` 原样拆出 `route_payload`，让 `route.py` 回到 394 行，守引擎模块 ≤400 行门禁；行为零改 |
| `tests/test_pdf_math_loss.py` | 增加页脚/节标题剥离、小问不切段、题干与选项无导航污染三例 |
| `tests/test_missing_math_images.py`（新增，313 行） | 19 例：缺字框、纯缺字行、同行合并、分数配对/拒绝（间距、重叠、选项标签）、span 形状与去重、原文/归一题干整簇替换、`discover_spans` 合并、`run_combo` 分数回填与定位失败整题兜底 |

禁改区自查：`LICENSE`、`AGENTS.md` 铁律、`question_contract.py`、`data/`、
`test_papers/`、`engines/`、插件仓、冻结 `latex_style_dict.py`、`tools/onnx_probe.py`
均未触碰；`tools/onnx_probe.py`（他人未跟踪）未 stage、未改、未删。

## 【包结构自检】

本次不涉及插件（底座解析链内部改动，插件仓零改）。

## 【三查结果】

本次 B 新增/修改的 Python 文件不含前端代码；`fetch(`、`parent.document`、
`localStorage` 命中均为 0，不涉及请求 id。

## 【测试与探针】

解释器一律 `.venv/Scripts/python.exe -m unittest`。

| 模块 | 结果 |
|---|---|
| `tests.test_missing_math_images`（新增） | **19/19 OK** |
| `tests.test_ingest_triage` + `tests.test_pdf_math_loss` | **36/36 OK**（含新增边界 3 例） |
| `tests.test_inline_backfill` + `test_inline_formula_images` + `test_missing_math_images` + `test_formula_route` | **127/127 OK** |
| `tests.test_page_render`（单独跑） | **64/64 OK（skipped=4）** |
| 其余沾边模块 `test_ingest_scan` / `test_ingest_routing` / `test_ingest_failure_surface` / `test_ingest_worker` / `test_a2_image_ingest` | **58/58 OK** |

说明：上述六个模块合并成一次命令时，`test_page_render.BatchPageImageTest`
3 例在 Windows 临时目录清理 `pending.db` 时报 `PermissionError`；单独跑
`test_page_render` 64 例全绿。属既有测试夹具清理时序问题，不是本卡逻辑失败。

`bash scripts/check-quick-gate.sh`：**PASS（6 项全过）**；`formula.py=473`、
`regions.py=459` 在 451–550 预警带（只预警不拦），`missing_math_images.py=381`、
`route.py=394`、`route_flags.py=39`、`boundaries.py=65` 均在 450 行内。

真机探针：未跑。按卡不开子会话/不启底座/不跑 UI/不出网；本卡证据为只读 PDF 结构探针
＋伪模型单测。

## 【验收样例逐条】

### A：不再产出 15 道残缺题

| 判据 | 实测 |
|---|---|
| 真实卷健康值 | `text_chars=2487`、`missing_chars=458`（15.5%）、`has_text_layer=true`、`math_loss=true` |
| 原文直取入口 | 数学缺字卷按无文本层处理，`text_direct=false`，改走切图识别 |
| 干净卷 / 边界 | 458/15.5% 判真；19 个缺字、4.9% 判假；20 个、5.0% 判真 |
| 回退形态 | 切图路径先落占位壳，题干不拿残缺文本当成品；批次 note 明示缺字个数、行数与占比 |

### B：真实卷只读探针（`.system_generated/pdf-math-loss-01/`）

脚本 `b_probe.py`，输出 `b_evidence.txt`：

```
pages=5 regions=19
region numbers: [1..19]
text_direct docs=19
furniture pollution: none
summary: single=194 frac=4 anchored=151
```

| 验收点 | 实测 |
|---|---|
| 19 题全拆 | `regions=19`、`text_direct docs=19`，题号 1–19 连续 |
| Q1 变量缺字 | 检出 11 个单行缺字 span，9 个有行内锚点（`x` 有缝可原位回填） |
| Q4 分数错位 | 检出 2 个分数簇 + 1 个单字；单字锚点回填 1 处；两簇按期望 LaTeX 整簇替换均为 `True` |
| Q4 替换结果 | `已知 $x$ $\in (0, 1)$，则 $\frac{1}{x}$` / `$+$` / `$\frac{2}{1-x}$` / `的最小值为（ ）` |
| Q15/Q19 变量 | 分别检出 9/17 个缺字 span，锚点 7/15；变量位置不丢，由识别结果回填 |
| Q5/Q8/Q11/Q12/Q14 页脚/节标题 | `furniture pollution: none`，页脚与节标题不进题干/选项 |
| Q11 选项误配 | 选项行 `C. +` 与下一行 `+` 不再被错配成分数；分数簇由 6 降为 4 |

**真模型欠账（不得当成已通过）**：本环境云端无 token、卡内禁出网/禁跑模型，
Q4 的 `\frac{1}{x}`、`\frac{2}{1-x}` 是**人工期望 LaTeX**代入验证回填焊点，
不是模型实际输出；Q1/Q15/Q19 的变量能否由模型逐字认回、Q9/Q10 是否真分数，
均未做真模型验收。结构、坐标、锚点、整簇替换与失败兜底已由伪模型单测覆盖。

## 【未决问题与偏离】

1. **真模型回填未验收**：无 token、禁出网，Q4 用期望 LaTeX；Q1/Q15/Q19 变量恢复
   与 Q9/Q10 分数真伪留作环境欠账，需有模型环境的轮次补跑，不能据此宣称
   “19 题全部正确”。
2. **分数簇阈值是结构启发式**：上下行 x 重叠 ≥50%、垂直间距 ≤8pt、簇高 ≤48pt、
   排除选项行；真实卷仍检出 Q9/Q10 两个待核簇，未用模型确认。
3. **无锚点单字**：Q1/Q15/Q19 各有少量缺字 span 没有行内锚点，`run_combo` 会保留
   span 并按现有公式待核口径标 pending，不硬插文字。
4. **B 的失败兜底是整题重认**：分数簇位置不唯一时整题进 `no_coord_indexes`，
   会多花一次整题识别；这是“宁可不插也不猜”的显性代价。
5. A/B 均未 push；B 提交哈希以 `git log -1` 为准。

---

# 补记 · 2026-11-30 恢复接线（#33 收口）

【回执编号】 #PDF-MATH-LOSS-01-02
【执行结果】 成功（恢复原文直取混合路；定向测试与快门禁全绿；真模型仍欠账）

## 背景

`#SCAN-ONLY` 曾把 PDF 一律改成原卷扫描，`run_combo` 与 `missing_math_images`
的合并入口被拔掉；`#SPLIT-02` 又把录题后端整体迁入 `org.jiuzhang.editor` 插件，
B 的检测/替换代码仍在，但没有任何生产路径调用它。主公明确要求“把 33 原文直取
做完”，本笔恢复并接线，不改变 A 的缺字体检阈值。

## 【改动清单】

| 文件 | 改动 |
|---|---|
| `backend/ingest/recognize/formula.py` | 重新导入 `missing_math_images`；`discover_spans` 合并缺字 span；新增 `discover_missing_spans`：组合路只取行内位图与缺字，文本层已读得出的公式不再送模型；`mark_pending` 带 origin |
| `backend/ingest/recognize/combo.py`（新增 179 行） | `run_combo`：逐题裁缺字/位图公式，分数簇整簇替换、单行缺字走 `inline_backfill`；座未就绪只标待核；转写失败/定位不唯一/缺锚点/写回失败进 `unresolved_indexes` 交整题兜底 |
| `backend/ingest/recognize/router.py` | 新增 `fill_text_batch`/`_auto_text`/`_combo_fill`；文字卷自动档用 `auto_formula_seat`，纯图卷仍用 `_auto_image` |
| `backend/ingest/route.py` | `scan_route`/`fill_scan_batch` 增加 `text_direct`；文字卷调 `fill_text_batch`，扫描卷调 `fill_batch` |
| `backend/ingest/service.py` | `use_text = has_text_layer and not garbled`，同一值贯穿路由、落池、回填；数学缺字卷不再强制占位壳 |
| `backend/ingest/route_flags.py` | `math_loss` 两套提示：有文本层＝正文先直取、缺字按坐标补；无文本层＝原文直取停用、改切图识别 |
| `tests/test_pdf_math_loss.py` | 路由断言改为文字直取/显式扫描双路，新增 `math_loss` 两套提示例 |
| `tests/test_text_direct_combo.py`（新增） | 7 例：无公式不送模型、行内回填、分数簇替换、失败整题兜底、座未就绪只标待核、`fill_scan_batch` 双路分派 |

禁改区自查：未触 `data/`、`.system_generated/` 追踪文件、`LICENSE`、
`question_contract.py`、教师本机 `model_prefs.toml`、`models/`、`tools/onnx_probe.py`。

## 【测试与探针】

| 项 | 结果 |
|---|---|
| `tests.test_text_direct_combo` | **7/7 OK** |
| `tests.test_pdf_math_loss` | **14/14 OK** |
| 定向合并（pdf_math_loss / ingest_routing / ingest_triage / ingest_scan / auto_split / missing_math_images / inline_backfill / formula_route / text_direct_combo） | **159/159 OK** |
| `test_ingest_triage`＋`test_ingest_scan`＋`test_auto_split`＋`test_ingest_routing` | **54/54 OK** |
| `bash scripts/check-quick-gate.sh` | **PASS（5 项全过）** |

行数：`service.py=400`、`route.py=397`、`router.py=276`、`combo.py=179`、
`formula.py=314`，均在 450 行内。

只读探针 `.system_generated/pdf-math-loss-33/evidence.txt`（真实卷
`E:\15972\Desktop\模拟1.pdf`，不出网、不跑模型）：

```
health: 5 页 / text_chars=2487 / missing_chars=458 / missing_lines=57 / math_loss=True
use_text_direct=True route.text_layer=True channel=scan_image
pages=5 regions=19
region numbers: [1..19]
text_direct docs=19
furniture pollution: none
summary: spans=198 frac=4 anchored=151
Q4 frac expected \frac{1}{x} replaced=True
Q4 frac expected \frac{2}{1-x} replaced=True
```

与旧 B 探针的差异：旧证据为 `single=194`（只算单行缺字），本笔按生产入口
`discover_missing_spans` 统计，把行内位图一并计入，故 `spans=198`；分数簇仍 4 个，
锚点仍 151 个，题数与污染结论不变。

## 【仍欠账】

- **真模型未跑**：本环境无云端 token／本机无可用公式座；Q4 的 LaTeX 是人工期望
  代入，不是模型输出；Q1/Q15/Q19 变量恢复与 Q9/Q10 分数簇真伪未验收。
- 公式座为 `auto_formula_seat`（当前 catalog 默认 `cloud_vision`）；未指派时题面
  保留原文直取并标公式待核，不静默换座。
- 本笔不 push；插件仓与底座仓各一笔本地提交。
