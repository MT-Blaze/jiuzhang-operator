# 回传单 · 选项行公式原位回填（#BACKFILL-OPTIONS）

【回执编号】 #BACKFILL-OPTIONS
【回执时间】 2026-11-21 12:43:35+08:00
【执行结果】 **成**。#INLINE-BACKFILL 遗留的 I3 全量 85 张里 **20 处
`line_absent`（选项行）全部回填进对应选项 content**：占位枚举可锚 51、
回填 51（题干 31 逐字不变＋选项 20 新增）、留待核 34（行带错配 **0**）。
抽 2 题 **35** 块走本地 PP-M 真识别（**26.7s**），**24** 处端到端原位回填、
**8 个选项槽位** before/after 留证、**错插 0**、ON 题干＋选项与
「OFF 底＋真 latex 锚点组回填」逐字相同、OFF 选项逐字不动；
五卷 ON/OFF 题干＋选项逐字不变量全过。开关 OFF 旧行为逐字保留。
基线 `469c88d`（ahead 5）；本卡一笔本地提交 → ahead 6。**不 push**；
`latex_style_dict.py` 506 行与 `question_contract.py` 零触（只改
options[].content 文本内容）；`data/` 零写（探针隔离 `JZO_DATA_DIR`）；
证据落 `.system_generated/backfill-options-fix/`（gitignore，不进 git）。

## 1. 【改动清单】

| 文件 | 改动 | 行数 |
|---|---|---|
| `app/core/ingest/recognize/inline_backfill.py` | 新增 `backfill_question`（:118，跨 stem＋options 统一命中闸）、`_keep_edges`（:112）；`backfill_stem`（:102）变委托包装（options=[] 调 backfill_question，旧口径逐字保留）；`apply`（:257）扩 options 进出参；模块 docstring 同步 | 218→272 |
| `app/core/ingest/recognize/formula.py` | `run_combo` 三处：:380 取 options、:405-406 apply 三元组、:411-412 changed 时写回 options | 444→447 |
| `tests/test_inline_backfill.py` | 新增 BackfillQuestionTest 11 例＋RunComboTest 3 例；`_run` 加可选 options/stem 参数（既有调用与判据零改） | 351→501 |
| `.system_generated/backfill-options-fix/probe.py` | 新探针（gitignore，不进 git） | 345 |

禁改区自查：`LICENSE`、docs/AGENTS.md 铁律一二、`question_contract.py`、
`latex_style_dict.py`（冻结 506）、`data/` —— `git diff --name-only` 过滤
零命中；未 stage `tools/onnx_probe.py`（他人/前卡在途 untracked，原样不动）。

## 2. 【包结构自检】

不涉及插件，免填。

## 3. 【三查结果】

不涉及插件侧代码，免填。底座改动无新增 `fetch(`/`parent.document`/
`localStorage`；无新增正则（复用 `question_parser._OPTION_LINE` 单源，
该正则无前/后行断言）；无新增请求 id。

## 4. 【测试与探针】（全部当次实测，`.venv/Scripts/python.exe`）

### 4.1 定向单测

| 模块 | 结果 |
|---|---|
| tests.test_inline_backfill | **49/49 OK**（既有 35 判据零改＋新增 14） |
| tests.test_scan_text | 12/12 OK |
| tests.test_formula_route | 39/39 OK |
| tests.test_ingest_scan | 14/14 OK |
| tests.test_pending_meta | 26/26 OK |
| tests.test_file_size_contract | 13/13 OK（硬拦判定；体积预警 22 份全是既有文件） |

新增 14 例：选项命中回填、与 parse_scan_text 真解析对齐、跨 stem/option
多命中拒、串选项拒（A/B 同文）、前缀变体（Ａ．/（B）/C、/D)）、多行选项
折行命中、缝整段落标号里拒、选项首位数字不剥（区别于题干题号）、
标号并入强数学 run（归一前剥）、边界缝平移内容头、标号缝毒化整组拒、
run_combo 选项回填成功摘旗、部分回填留旗＋显性失败账、开关 OFF 选项逐字不动。

### 4.2 I3 真卷探针（`.system_generated/backfill-options-fix/`）

沿用先例口径：`build_pages`（furniture 滤页脚＋`_question_regions`）真代码，
只 mock 持久化（`save_back`/`item_image_bytes`）与 `registry.entry_state`；
识别座**本地 PP-FormulaNet·M**（ONNX CPU，出网铁律守住）。

**A) 全量枚举（85 张，占位 latex 不识别）**

| 口径 | 数 | 说明 |
|---|---|---|
| spans | 85 | 与先例闭合数一致 |
| anchored | 51 | find_gap 过门槛（不变） |
| inserted | **51** | 题干 31（与先例逐字同）＋选项 **20**（新增） |
| pending | 34 | 85−51，全是 gap 层 far/no_right 保守拒，显性留待核 |
| band_mismatch | **0** | 锚行 line_text 与 span 行带逐字一致 |

先例 20 处 `line_absent` 分布：p01q06 选项行 11 处＋p01q07 选项行 9 处，
本卡**全部**回填进选项（选项行归一与 stem 同源 `_line_to_latex`，
剥标号变体见 §5.2）。

**B) 真识别端到端（全部有选项命中的 2 题）**

| 题 | spans(行内) | 回填 | 选项槽位变更 | 留待核题 | 耗时 | ON==backfill_question(OFF) | OFF 选项逐字 |
|---|---|---|---|---|---|---|---|
| p01q06 | 16 | 14 | 4（A/B/C/D） | 1 | 18.4s | True | True |
| p01q07 | 12 | 10 | 4（A/B/C/D） | 1 | 8.4s | True | True |

合计 35 块 dispatch（28 行内＋7 文字层），ok=28，识别净耗时 **26.33s**，
端到端回填 **24** 处、**错插 0**（band_mismatch=0＋ON==OFF 底＋锚点组
逐字断言同先例）。3 例选项 before/after（全 8 例见 `options.md`）：

- p01q06 选项 A：`若 ， ，则` → `若 $\overrightarrow{PA}\cdot\overrightarrow{BC}=0$ ， $\overrightarrow{PC}\cdot\overrightarrow{AB}=0$ ，则`
- p01q06 选项 C：`若 为 的重心，则` → `若 $O$ 为 $\triangle A B C$ 的重心，则`
- p01q07 选项 B：`的图象向右平移 个单位后得到 的图象` → `$f(x)$的图象向右平移 $\frac{\pi}{6}$ 个单位后得到 $y=\sin2x$ 的图象`

公式落对选项槽位（逐槽 before/after 断言＋锚点组重算逐字相同）；
其余待核显性保留（两题各 1 道 inline_pending，`formula_pending` 旗不摘）。

**C) 五卷不变量（ON/OFF 题干＋选项逐字相同）**

| 卷 | 题数 | 行内位图 | ON/OFF 差异 |
|---|---|---|---|
| A2 | 33 | 0 | 0 |
| A3 | 17 | 0 | 0 |
| I1 | 27 | 0 | 0 |
| C3 | 18 | 0 | 0 |
| A1 | 0（纯图卷空真，同先例） | 0 | 0 |

证据落盘：`probe.toml`（stats/recognize/invariant 全量）、`anchors.md`
（逐 span 明细）、`options.md`（8 槽 before/after）、`run.log`（控制台）。

### 4.3 门禁与 git 自查

```
bash scripts/check-quick-gate.sh
→ PASS（6 项全过；22 份体积预警全是既有文件）
git status --short → 仅 3 个卡面文件 M；tools/onnx_probe.py untracked 未 stage
```

体积：inline_backfill 272 / formula 447（+3）/ tests 501（+150，见 §5.4）。
前端零改动，免浏览器验证。

## 5. 【未决问题与偏离】（主动披露）

1. **编排口径**：采「跨 stem＋全部 options 合计恰好命中 1 行」统一闸
   （卡面允许的等价编排），不是「stem 优先、0 命中再试 options」两段式——
   两段式无法发现「锚行同时命中 stem 与 option」的串位风险。副作用：
   若某锚行同时命中题干行与选项行，两边都不插（宁待核不猜）。I3 实测
   题干 31 处与先例逐字相同，未触发此副作用。
2. **剥标号在归一前**（与题干剥题号的「归一后剥」先例不同）：选项标号
   可能与强数学串归一进同一个 `$...$`（如 `A. x=1` → `$A.x=1$`），归一后
   剥不回来；故对原始行用 `question_parser._OPTION_LINE`（单源复用）剥标号、
   缝位平移后重走 `fill_line` 同一套置信闸。题干路径口径逐字未动。
3. **边界缝平移**（卡面设计微调）：首个公式紧贴标号尾空白时（p01q07 全部
   选项行），缝跨 `\s*` 解析边界；find_gap 已证图不压标号字、隙宽相容，
   该缝几何上必属内容头 → 平移到 content 位置 0。整段落在标号里的缝
   （end < 标号止）仍拒，且毒化整组（同组其余缝也不插）。此微调使
   p01q07 的 9 处得以回填；不加则 20 处只能回 11 处。
4. **测试文件 501 行**：落入 451–550 警告区（卡面口径「警告」）。门禁
   体积预警口径不含 tests/（22 份预警全是既有文件），硬拦契约测试
   13/13 绿；拆分别卡另议，本卡守住「扩 tests.test_inline_backfill」卡面。
5. **账本文案零改**：`route["backfill"]` 计数自动含选项回填（run_combo
   汇总口径），`ledger_stats`「N 处行内公式已原位回填」文案对选项同样
   成立，未微调（既有 LedgerStatsTest 判据零改）。
6. **探针首跑空输出**：后台壳层首跑 rc=0 但零输出零产物（环境怪癖，
   非代码问题）；前台重跑两次，本单数字全部来自**第二次前台跑**
   （边界缝修复后），`run.log` 为证。
7. **A1 空真**：纯图卷 0 题块，不变量平凡成立；五卷名单照卡执行不改。
8. 基线 ahead 5 → 本卡一笔提交 ahead 6；push 不授权，待中央枢纽收口。