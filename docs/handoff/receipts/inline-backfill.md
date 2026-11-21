# 回传单 · 行内位图公式识别结果原位回填（#INLINE-BACKFILL）

【回执编号】 #INLINE-BACKFILL
【回执时间】 2026-11-21 12:19:24+08:00
【执行结果】 **成**。新增独立纯函数模块 `inline_backfill.py`（218 行），把行内
位图公式的真识别 LaTeX 按字符缝原位插回题干；I3 全量 **85** 张枚举：可锚 **51**、
题干可回填 **31**、留待核 **54**（行带错配 **0**）。抽 4 题 **52** 块走本地
PP-M 真识别（**28.5s**），**16** 处端到端原位回填、**错插 0**、ON 题干与
「OFF 题干＋真 latex 锚点组回填」逐字相同；五卷 ON/OFF 题干逐字不变量全过。
识别失败/无锚点/开关 OFF 一律回旧「公式待核」，显性不静默。
基线 `1a38cc1`（ahead 4）；本卡一笔本地提交 → ahead 5。**不 push**；
`latex_style_dict.py` 506 行与 `question_contract.py` 零触；`data/` 零写
（探针隔离 `JZO_DATA_DIR`）；证据落 `.system_generated/inline-backfill-fix/`
（gitignore，不进 git）。

## 1. 消费链与接入点（先读后改）

- 题干唯一组装点：`app/core/ingest/render/regions.py:276`
  `text = "\n".join(part["text"] for part in body)`；2-up 分栏
  （`twoup.column_regions`）交回同一函数，单源不破。
- 归一链：`local.build_document` → `scan_text.parse_scan_text`
  （剥题号→切大节尾→拆答案解析→`split_options` 拆选项→逐行
  `_line_to_latex` 包 `$...$`）。回填只改 stem 文本内容，契约结构零触。
- 识别编排：`formula.py:355 run_combo()` 逐 span `dispatch`；行内位图
  span 无文字锚 → 旧路 `replace_fragment` 返 None → `mark_pending`
  落 `formula_pending=True`。本卡在 dispatch 成功后改道：
  `formula.py:393-396` 收 `(span, latex)` 对，`formula.py:403-406`
  调 `inline_backfill.apply` 原位回填。
- 汇总复用既有账本通道：`router.py:236-239` 把 `backfilled/inline_pending`
  挂 `route["backfill"]`；`route.py:163-169 ledger_stats` 追加
  「N 处行内公式已原位回填」（ok）与「N 道题行内公式留待核」（warn）两行，
  **零新通道**，`service.py` 既有调用点自动带出。

## 2. 锚点纯函数与置信门槛（`inline_backfill.py`）

| 函数 | 职责 | 门槛（任一不过 → 该 span 留待核） |
|---|---|---|
| `find_gap(line, image)` | 行内找插入缝 | 行文字/字符盒非空；图中心 y 落行带；左右邻字不压图（`left < img_right and right > img_left` 即拒）；左邻 right ≤ 图左、右邻 left ≥ 图右且各取最近；同边缘多字歧义拒；两侧余缝合计 > 2×`ADJACENT_GAP_PT`(24pt) 拒；缝内已有文字拒 |
| `fill_line(line_text, inserts)` | 单行多缝按 x 序一次插入 | 归一前后缀一致性：`_line_to_latex(行)` 必须以 `_line_to_latex(前缀)` 开头、`_line_to_latex(后缀)` 结尾（同源归一，不抄第二份逻辑）；缝映射到归一行后中间只许空白；多缝映射区间不许重叠；latex 空或含 `$` 拒 |
| `backfill_stem(stem, fills)` | 题干行命中 | 锚行归一后（含剥题号变体）在 stem 里**恰好命中 1 行**，0 行或多行都拒；保留命中行首尾空白 |
| `anchor_spans(...)` | span → 行＋缝 | 优先 `span["page_box"]`（真 PDF pt 坐标），缺则 bbox 逆换算；按中心 y 找行带，逐行 `find_gap` |
| `apply(...)` | 编排 | 跳过 None 锚/空 latex/含 `$`；按行分组一次回填 |

字符盒同源：`regions._pdf_text_lines(page, want_boxes=True)`
（`regions.py:79,118-128,167-168`）新增**可选**参数，默认 False 旧调用方
逐字不变；盒记 `(文本起, 文本止, 左pt, 右pt)`，空格与缺字占位不记盒，
箭头绑定 run 按整体记。

## 3. 合成单测（`tests/test_inline_backfill.py`，35 例全绿）

- FindGapTest 10：正常缝、中心不在行带、压字、左/右邻缺失、歧义并列、
  远缝、缝内有字、空行、图宽于缝、贴边。
- FillLineTest 7：单缝、同行多缝 x 序不漂移、前后缀归一不一致拒、
  映射重叠拒、空 latex 拒、含 `$` 拒、空缝（无空白）紧贴插入。
- BackfillStemTest 5：命中一行、剥题号变体命中、0 命中拒、多命中拒、
  首尾空白保留。
- PdfTextLinesBoxesTest 3：FakeTextpage 验字符盒区间/缺字占位/箭头 run。
- AnchorSpansTest 2：page_box 优先与 bbox 逆换算（mock PdfDocument）。
- RunComboTest 6：真 run_combo 接线（mock 持久化/registry/dispatch）——
  回填成功摘待核旗、部分回填留旗＋显性失败账、无锚留旗、识别失败留旗、
  开关 OFF 全留旗、账本计数。
- LedgerStatsTest 2：`route["backfill"]` → ledger ok/warn 两行。

## 4. I3 真卷探针（`.system_generated/inline-backfill-fix/`）

探针 `probe.py` 按生产口径造页图（200dpi＋`furniture.filter_pages` 剥页眉
页脚＋`_question_regions`），只 mock 持久化（`save_back`/`item_image_bytes`）
与 `registry.entry_state`；`discover_spans`/`dispatch`/`crop_pdf_regions`
全走真代码，识别座 **本地 PP-FormulaNet·M**（ONNX CPU，出网铁律守住）。

### 4.1 全量枚举（85 张，占位 latex 不识别）

| 口径 | 数 | 说明 |
|---|---|---|
| spans | 85 | 与刀 B/2UP-CUT 闭合数一致 |
| anchored | 51 | find_gap 过门槛 |
| inserted | 31 | 锚行在 stem 命中且插入成功 |
| pending | 54 | 显性留待核 |
| band_mismatch | **0** | 每处锚行 line_text 与 span 行带逐字一致 |

拒因分布（`analyze.py` → `reasons.txt`）：gap 层 ok=51 / far=15（两侧余缝
>24pt）/ no_right=19（行尾无右邻字）；stem 层 inserted=31 / line_absent=20
（**选项行**：`split_options` 已把 A/B/C/D 行移入 options，stem 里无此行——
本卡面只回填题干，选项行留待核，见 §9）。无 over_char/tie/ambiguous/fill_reject。

### 4.2 真识别端到端（≥10 处达标：16 处）

选题放宽到「inserted>0」（不限文字层 span 数），按序取前 4 题预算 ≥12：

| 题 | spans(行内) | 文字层 | 回填 | 留待核题 | 耗时 | ON==backfill(OFF) |
|---|---|---|---|---|---|---|
| p01q01 | 7 | 5 | 3 | 1 | 14.4s* | True |
| p01q02 | 7 | 5 | 3 | 1 | 4.0s | True |
| p01q03 | 5 | 5 | 1 | 1 | 3.5s | True |
| p01q04 | 13 | 5 | 9 | 1 | 7.3s | True |

合计 52 块 dispatch（32 行内＋20 文字层），ok=32，识别净耗时 **28.52s**，
端到端 **29.18s**（*首题含 ONNX 引擎冷启动；稳态约 0.3–0.6s/块）。
16 个可锚行内块**全部**识别成功并回填（断言 `n == result["backfilled"] == 16`）；
16 个无锚块无论识别与否都留待核。每题 OFF 复跑走旧待核/文字层替换路。

**错插零断言（双重）**：①每处回填锚行 line_text == span 行带（band_mismatch=0）；
②ON 题干 == `backfill_stem(OFF 题干, 真 latex 锚点组)` 逐字相同且计数相等
（OFF 题干正是生产里文字层替换后的回填底，混合题同样成立）。misinsert=**0**。

### 4.3 前后样张（3 例，公式落对槽位）

- p01q03：`…母线与底面的夹角为 ，则该圆台的体积为（ ）` →
  `…母线与底面的夹角为 $\frac{\pi}{4}$ ，则该圆台的体积为（ ）`
- p01q02：`若复数 满足 ，则 的虚部为（ ）` →
  `若复数 $z$ 满足 $(1+2\mathrm{i})z=2-\mathrm{i}$ ，则 $z$ 的虚部为（ ）`
- p01q01：`集合 ， ，则 （ ）` →
  `集合 $A=\left\{x\left|x^{2}-4x-5<0\right.\right\}$ ， $B=\left\{x\left|\frac{x-1}{x-3}\leq0\right.\right\}$ ，则 $A\bigcap B=$ （ ）`

全量 before/after/after_off 见 `probe.toml [[recognize.case]]`；逐 span 锚点
明细见 `anchors.md`；运行日志 `run.log`。

## 5. 五卷不变量（无行内位图卷 ON/OFF 逐字相同）

| 卷 | 题块数 | 行内位图 | ON/OFF 题干 diff |
|---|---|---|---|
| A2 | 33 | 0 | 0 |
| A3 | 17 | 0 | 0 |
| I1 | 27 | 0 | 0 |
| C3 | 18 | 0 | 0 |
| A1 | 0 | 0 | 0 |

A1 为纯图扫描卷（无文字层 → 0 题块），不变量空真成立，如实披露（§9）。
探针用 fake dispatch（ok/"X"）隔离识别变量，只验开关对题干的影响。

## 6. 失败语义与待核保留（照旧，显性不静默）

- 识别失败/空 latex/无锚/门槛拒 → 该 span 不回填；题内仍有未回填行内块时
  `formula_pending=True` 保留（`formula.py:407-418`），并 `_surface`
  「识别·行内回填」失败账：「N 处行内公式无锚点或未认出，保留公式待核」。
- 全部回填成功 → 摘旗（与旧文字层全成功同口径）。
- 待核清单显性保留：I3 全量 54 处、微批 4 题各留待核旗，探针断言在案。

## 7. 可下架说明

- 一处开关：`inline_backfill.ENABLE_INLINE_BACKFILL = False`
  （`inline_backfill.py:22`）→ run_combo 行内块全走旧 `replace_fragment`
  → None → 待核，五卷不变量即此态验证。
- 整块移除：删 `inline_backfill.py`＋`formula.py` 三处接线
  （import/收集对/apply 调用）＋`router.py:236-239`＋`route.py:163-169`
  即净；`regions.py want_boxes` 与 `inline_formula_images.py page_box`
  均为**增量可选**字段，默认路径不消费，留着不碍旧行为。

## 8. 命令与 rc

```
.venv/Scripts/python.exe -m unittest -v tests.test_inline_backfill \
  tests.test_inline_formula_images tests.test_ingest_scan tests.test_page_render \
  tests.test_pending_meta tests.test_twoup tests.test_scan_text tests.test_formula_route
→ Ran 218 tests, OK (skipped=4 既有)

.venv/Scripts/python.exe .system_generated/inline-backfill-fix/probe.py
→ exit=0（stats/recognize/invariant 三段断言全过）

bash scripts/check-quick-gate.sh
→ PASS（6 项全过；22 份体积预警全是既有文件）
```

体积：inline_backfill 218 / tests 351 / regions 446（基线 433）/
formula 444（基线 414+刀B）/ router 279 / route 406 /
inline_formula_images 245（+2）——均 ≤450。

## 9. 偏离与未决（主动披露）

1. **刀 B 文件增量**：`inline_formula_images.py:191` span 增 `page_box`
   （真 PDF pt 盒）。起因：bbox 在题块边缘被 `max(0.0,…)` 截断，I3 页首
   校名位图逆换算中心落错行带（首跑 band_mismatch=2）；真坐标修复后 0。
   纯增量字段，旧消费方不读。
2. **选项行 20 处留待核**：`split_options` 把 A/B/C/D 行移入 options，
   stem 无此行 → line_absent。本卡面「题干原位回填」不含选项内容回填，
   留待核显性保留；如需选项回填另开卡。
3. **保守门槛**：far=15（余缝>24pt）/no_right=19（行尾）宁可待核不猜插，
   与卡「置信不足保留待核」同向；阈值引用刀 B `ADJACENT_GAP_PT` 单源。
4. **独立 `$latex$` 插入**：不与相邻数学 run 合并（`$a=$ $1$` 而非
   `$a=1$`），渲染等价、归一风险最小；合并优化另议。
5. **A1 空真**：纯图卷 0 题块，不变量平凡成立；五卷名单照卡执行不改。
6. **探针口径**：`build_pages` 传 `words=None`（不走 Poppler 词级兜底），
   与刀 B 探针同口径；生产页图若带 words 富化，题干文字可能微差，
   锚点按行带＋字符盒仍同源。
7. **混合题回填底**：文字层＋行内同题时，回填在文字层替换后的 stem 上进行
   （生产顺序如此）；错插零断言 §4.2 ②已覆盖此态。
8. 基线 ahead 4 → 本卡一笔提交 ahead 5；push 不授权，待中央枢纽收口。