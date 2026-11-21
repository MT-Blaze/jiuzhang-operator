# 回传单 · 数值＋单位归一（#UNIT-NORM-01）

【回执编号】 #UNIT-NORM-01-01
【回执时间】 2026-11-21 22:20:59+08:00
【实际耗时】 未计时（会话压缩后续作，起止时间未保留）
【执行结果】 成功（行数压缩后全量复跑绿）

基线：operator `9daf4d7`。本卡一笔本地提交（只含本卡源码/测试/docs），不 push；
提交哈希以 `git log -1` 为准。

## 【改动清单】

- 新增：`app/core/content/unit_norm.py` ×1 —— 数值＋单位纯函数归一（449 行，含表与规则）。
- 新增：`tests/test_unit_norm.py` ×1 —— 53 例 golden，逐条精确断言 A–G 与两条接线。
- 修改：`app/core/ingest/recognize/local.py`
  - `:11` import 加 `unit_norm`；
  - `:25-26` `parse_scan_text` 之后 `normalize_question(parsed, unit_pending)`；
  - `:41-44` `unit_pending` 非空时落 `extensions["org.jiuzhang.editor"]["unit_pending"]`。
- 修改：`app/core/ingest/recognize/vlm_local.py`
  - `:23` import 加 `unit_norm`；
  - `:198-200` `vlm_notation.normalize_question` 之后接 `unit_norm.normalize_question`，
    `answer` 不经过本模块。
- 删除：无。
- 禁改区自查：
  - `LICENSE` / `AGENTS.md` 铁律一二：未触碰。
  - `app/core/question_contract.py`：未触碰。
  - `app/core/content/latex_style_dict.py`：未触碰（冻结 506 零改）。
  - `data/`：零写；`test_papers/`、`engines/`、插件仓：零改。
  - `tools/onnx_probe.py`：他人未跟踪文件，未 stage、未改、未删。

## 【包结构自检】

本次不涉及插件（底座内容层纯函数＋两条识别路径接线，插件仓零改）。

## 【三查结果】

本次 4 个改动文件实测（`grep -cF`）：

| 文件 | `fetch(` | `parent.document` | `localStorage` |
|---|---|---|---|
| `app/core/content/unit_norm.py` | 0 | 0 | 0 |
| `tests/test_unit_norm.py` | 0 | 0 | 0 |
| `app/core/ingest/recognize/local.py` | 0 | 0 | 0 |
| `app/core/ingest/recognize/vlm_local.py` | 0 | 0 | 0 |

请求 id：本卡不新增插件请求，不涉及 `^[A-Za-z0-9_-]{1,80}$` 校验。

## 【测试与探针】

单测（解释器一律 `.venv/Scripts/python.exe -m unittest`）：

| 模块 | 结果 |
|---|---|
| `tests.test_unit_norm`（新增） | **53/53 OK** |
| `tests.test_scan_text`（既有，判据零改写） | **18/18 OK** |
| `tests.test_vlm_notation`（既有，判据零改写） | **41/41 OK** |
| `tests.test_question_parser`（既有，判据零改写） | **49/49 OK** |
| `tests.test_build_documents_shapes`（代卡内 `tests.test_shapes`） | **23/23 OK** |
| `tests.test_pending_api`（既有） | **35/35 OK** |

六模块合计 **219 例 OK（skipped=5）**；加跑 `tests.test_file_size_contract` 后
一次命令汇总 **232 例 OK（skipped=5）**。新文件按契约 `splitlines()` 计 **449 行**
（449 ≤ 450，无预警）。

快门禁：`bash scripts/check-quick-gate.sh` → **PASS（6 项全过）**，仅 22 份既有文件
处于 451–550 行预警区，`unit_norm.py` 不在其中。

真机探针：未跑（本卡纯规则、零模型、零出网、不启底座）；两条接线用 fake 传输层单测覆盖。
前端改动：无。

## 【验收样例逐条】

| 规则 | 输入 → 输出（实测断言） |
|---|---|
| A 符号单位 | `3cm` / `3 cm` → `$3\,\mathrm{cm}$`；`2.5cm` → `$2.5\,\mathrm{cm}$` |
| A 全表 | mm/km/dm/kg/mg/mol/min/mL/Pa/kPa/MPa/Hz/kHz/MHz 各自整段进公式 |
| A 百分号 | `85%` → `$85\,\%$`；`80%分位数`、`50%的同学` 不动 |
| A 复合 | `3m/s` → `$3\,\mathrm{m/s}$`；`3kg/m³` → `$3\,\mathrm{kg/m^{3}}$` |
| B 中文单位 | `3厘米` / `3 厘米` → `3\u00a0厘米`；`150分钟` 按最长匹配 |
| B 年份 | `2025年` → `2025\u00a0年`（数字不动，仅连 NBSP） |
| C 符号范围 | `3~5cm`、`3～5cm`、`3-5cm`、`3–5cm`、`3cm~5cm` → `$3\sim5\,\mathrm{cm}$` |
| C 中文连接词 | `3至5cm` → `$3$ 至 $5\,\mathrm{cm}$`；`3至5厘米` → `3\u00a0厘米 至 5\u00a0厘米` |
| C 公差 | `3.0±0.1cm` → `$3.0\pm0.1\,\mathrm{cm}$`；中文单位 → `3.0±0.1\u00a0厘米` |
| C 尺寸 | `3cm×5cm` → `$3\,\mathrm{cm}\times5\,\mathrm{cm}$`；中文 → `3\u00a0厘米×5\u00a0厘米` |
| C 裸范围 | `3～5`、`3~5`、`3-5` 不动 |
| D 角度/温度 | `30°` → `$30^\circ$`；`25°C` / `25℃` / `25 °C` → `$25\,^{\circ}\mathrm{C}$`；`25°F` 同理 |
| E 变量声明 | `已知 m>0，3m`、`m∈R，3m`、`方差记为 s²，2 s` 不动 |
| E 冲突待核 | `已知 m>0，长 3m` 不动，pending=`unit_conflict/m/3m/["scalar"]` |
| E 局部证据 | `长 3m` → `长 $3\,\mathrm{m}$`；`速度为 3 m`；`3m`、`5 A` 无证据不动 |
| E 函数/点 | `g(x) 且质量 5 g` → `...$5\,\mathrm{g}$`；`点 A，速度为 3 A` → `...$3\,\mathrm{A}$` |
| E 比值/函数名 | `3m/4m` 不动；`min(a,b)` 不动，`3 min` → `$3\,\mathrm{min}$` |
| F 公式保护 | 既有 `$3\,\mathrm{cm}$`、`$85\,\%$`、`$x=3$` 不重包；`$3cm$`、`$3\mathrm{cm}$` 仅补细空 |
| F `\text`/URL/代码 | `$\text{3cm}$`、`https://example.com/3cm`、`` `3cm` `` 不动 |
| F 题号/日期 | `第3题`、`第3～5题`、`第3页`、`第3年` 不动；`2026-11-21`、`2026年11月21日` 不动 |
| F 选项/纯数 | `A. 3cm` → `A. $3\,\mathrm{cm}$`；`12.`、`3.14` 不动 |
| G 幂等 | 20 组验收输出跑两遍逐字相同 |
| 字段范围 | 只改 stem/solution/options[].content；`answer="3cm"` 原样；输入不被改；开关关闭全原样 |

## 【未决问题与偏离】

- 欠账：MinerU 路径未接。该路径无单一最终题目 dict 入口，走
  `shapes.normalize → _split_numbered → question_parser.parse_question → _document`；
  按卡「有单一入口才接，否则报缺口，不硬接」处理。
- 冲突 1（下游削 `$`）：文字直取路径 `build_document` 之后经
  `app/core/ingest/intake/text.py:201` 的 `dollar_number.unwrap_bare_number_dollars`，
  会把中文连接词范围里的 `$3$` 拆回 `3`：卡内规则 `3至5cm → $3$ 至 $5\,\mathrm{cm}$`，
  下游实得 `3 至 $5\,\mathrm{cm}$`。未改口径、未改下游，按要求列样例。
- 冲突 2（上游已转义）：文字直取上游 `parse_scan_text` 会把原文 `$3cm$` 先转成
  `\$3cm\$`；`unit_norm` 只认真正的 `$...$`，因此把中间 `3cm` 收成公式后得到
  `\$$3\,\mathrm{cm}$\$`。VLM 路径的真实 `$...$` 不受影响；未改规则。
- 解释性口径：
  - 「年份/分值/页码不动」按不包公式、数字不改执行；中文单位仍按 B 加 NBSP
    （`2025年 → 2025\u00a0年`）。完整 `YYYY年M月D日` 整段保护。
  - 中文单位的范围保留原连接符并保持文本：`3\u00a0厘米～5\u00a0厘米`。
  - `%` 紧跟中文按正文处理（`50%的同学` 不动）；`%` 进公式必须 `\%`。
- 偏离：卡内 `tests.test_shapes` 在本仓不存在，代以实际存在的
  `tests.test_build_documents_shapes`（23 例，同为题目文档形状守卫）。
- 未验证：真机识别链路、MinerU、浏览器 UI——按红线不启底座、不跑模型、不出网。

---

# 补充 · UNIT-NORM-02（2026-11-21）

【回执编号】 #UNIT-NORM-02-01
【执行结果】 成功（4 处验收欠账已改，两库合抽 10 题/24 片段全过，门禁绿）
【基线】 operator `ec6608a`；本卡一笔本地提交，不 push。
【提交信息】 `feat(content): #UNIT-NORM-02 修正单位归一验收欠账`（哈希以 `git log -1` 为准）

## 【改动文件与行数】

| 文件 | 行数 | 改动 |
|---|---:|---|
| `app/core/content/unit_norm.py` | 450 | +71/−70；规则修正（未超 450） |
| `app/core/content/unit_lexicon.py` | 82 | 新增；纯词表/维度证据，避免 `unit_norm.py` 超 450 |
| `tests/test_unit_norm.py` | 431 | +69/−11；57 例，改写错误口径并补 golden |

关键落点：

- `unit_norm.py:14-18` 改为引用 `unit_lexicon`；`:70-75` 新增 `_unary_sign`；
  `:180-189` 百分位名词保护；`:219-241` 单字母维度交集判定；
  `:250-259` 中文范围不复制左单位；`:295-331` 负号进入数量；
  `:398-404` 一元正负号入口。
- `unit_lexicon.py:17` 百分位名词；`:20` 单字母维度表；`:29` 局部量词表；
  `:44` 速度合成维度；`:47` `letter_dimension`；`:72` `dimension_evidence`。
- `tests/test_unit_norm.py:79/85/137/215/242/258/274/280` 分别覆盖
  百分位保护、百分数+中文名词、中文范围、点 A、正确维度、维度不符、
  负数入公式、二元减号不吞。
- `local.py` / `vlm_local.py` 沿用 #UNIT-NORM-01 接线，本卡未再改。

## 【四处修正前后样例】

| # | 修正前（错误口径） | 修正后（实测断言） |
|---|---|---|
| 1 百分数+中文 | `50%的同学` 不动；`80%分位数` 误包 | `50%的同学` → `$50\,\%$的同学`；`85%的通过率` → `$85\,\%$的通过率`；`80%分位数`、`50%百分位`、`50%分位点` 仍不动 |
| 2 中文范围 | `3至5厘米` → `3␠厘米 至 5␠厘米`（凭空复制左单位）；`2020～2025年` 空格错 | `3至5厘米` → `3 至 5<NBSP>厘米`；`3～5厘米` → `3 ～ 5<NBSP>厘米`；`2020～2025年` → `2020～2025<NBSP>年`；`2020至2025年` → `2020 至 2025<NBSP>年` |
| 2b 左单位真实存在 | `3厘米至5厘米` 被改写 | `3<NBSP>厘米 至 5<NBSP>厘米`；`3厘米～5厘米` → `3<NBSP>厘米 ～ 5<NBSP>厘米` |
| 3 负数 | `-5°C` 的负号留在公式外 | `-5°C` → `$-5\,^{\circ}\mathrm{C}$`；`−5°C` → `$−5\,^{\circ}\mathrm{C}$`；`+3cm` → `$+3\,\mathrm{cm}$`；`-5厘米` → `-5<NBSP>厘米` |
| 3b 二元减号 | `x-3cm` 有被吞风险 | `x-3cm` → `x-$3\,\mathrm{cm}$`；`3-5cm` → `$3\sim5\,\mathrm{cm}$` |
| 4 单字母维度 | `质量为 3 m` 误当长度；`速度为 3 A` 误当安培 | `质量为 3 g`/`时间为 3 s`/`长为 3 m`/`体积 3 L`/`重力 5N`/`功率 5W`/`电压 5V`/`电流 5A`/`做功 5J` 均进公式；`质量为 3 m`、`速度为 3 A`、`长为 3 g` 不动并记 `unit_dim_mismatch` |
| 4b 角色冲突保留 | — | `已知 m>0，长 3m` 不动并记 `unit_conflict`；`点 A，速度为 3 A` 不动并记 `unit_dim_mismatch`（证据“速度”） |

`<NBSP>` 为 `\u00a0`；`␠` 仅用于展示错误口径里的普通空格。

## 【真题实测 10 题（只读，两库合抽）】

源目录：A=`E:\Math\高中\题库\期中期末真题`；
B=`E:\Math\高中\高三专用\模拟考试`（均只读，不修改/移动/删除原件）。
A 库按全量做解析审计（此前已完成）；B 库只做 24 份有限抽样审计，不扩成全量处理。
PDF 用仓库 `pdf_page_lines` 抽文本层，docx 用 `extract_docx_text`；原文子串校验后，
在内存跑 `unit_norm.normalize_question`，不启动底座、不出网、不跑模型、不写 `data/`。
共 10 题（A 库 7、B 库 3）、24 个片段，失败 0；`dollar_number` 二次改动 0；最终链路
（`question_parser.normalize_latex` → `dollar_number`）改动 0；pending 0。
完整逐片段表与脚本：`.system_generated/unit-norm-real-04/`
（`real_bank_table.md`、`real_bank_report.json`、`parse_audit.md`、
`run_real_bank_combined.py`、`scan_second.py`）。

| 源目录 | 相对路径 | 题号 | 输入片段 | 归一后 | 判定 |
|---|---|---|---|---|---|
| A | `高一/下/期末/【数学】黑龙江省实验中学2023-2024学年高一下学期期末测试试题（含答案解析）.pdf` | Q7 | `海拔高度为 10000 m`；`速度为 50m/s`；`经过 420s`；`俯角为 45°` | `海拔高度为 $10000\,\mathrm{m}$`；`速度为 $50\,\mathrm{m/s}$`；`420s` 不动；`俯角为 $45^\circ$` | 通过（单字母 `s` 无局部时间量词，保守保留） |
| A | `高一/下/期末/【数学】黑龙江省实验中学2023-2024学年高一下学期期末测试试题（含答案解析）.pdf` | Q9 | `临界点为50%．`；`2022 年10月…49.2%…0.9 个百分点` | `临界点为$50\,\%$．`；`2022<NBSP>年10<NBSP>月…$49.2\,\%$…0.9 个百分点` | 通过 |
| A | `高一/下/期末/【数学】黑龙江省实验中学2023-2024学年高一下学期期末测试试题（含答案解析）.pdf` | Q15 | `100 名…50%分位数`；`抽取 5 人` | 第一段不动（`50%分位数` 保护）；`5<NBSP>人` | 通过 |
| A | `高二/下/【数学】哈九中2023-2024学年高二下学期期末考试试题（含答案）.pdf` | Q16 | `课间 10 分钟`；`温度为−8℃`；`（5 天）` | `10<NBSP>分钟`；`温度为$−8\,^{\circ}\mathrm{C}$`；`5<NBSP>天` | 通过 |
| A | `高一/下/期末/【数学】大庆实验中学2021-2022学年高一下学期期末考试.pdf` | Q10 | `这个角接近 30°`；`底面边长为 24m` | `$30^\circ$`；`$24\,\mathrm{m}$` | 通过（单字母 `m` 取到“边长”长度证据） |
| A | `高二/下/【数学】大庆铁人中学2021-2022学年高二下学期期末考试试题.pdf` | Q12 | `40%的人`；`20%的学生…超过 1 h`；`50%.` | `$40\,\%$的人`；`$20\,\%$的学生…1 h` 不动；`$50\,\%$.` | 通过（`1 h` 无局部时间量词，保守保留） |
| A | `高一/上/期末/【数学】哈师大附中2024-2025学年高一上学期期末考试试题（含答案解析）.pdf` | Q7 | `128m`；`8m`；`24min`；`60m`；`16min`；`38m`（摩天轮） | 六处全部进公式：`$128\,\mathrm{m}$`、`$8\,\mathrm{m}$`、`$24\,\mathrm{min}$`、`$60\,\mathrm{m}$`、`$16\,\mathrm{min}$`、`$38\,\mathrm{m}$` | 通过（`min` 取到“时间”证据） |
| B | `三模/2025/【数学】2025届东北三省教育教学联合体高三下学期5月联考模拟预测试题（含答案）【微信搜_龙考网查看更多】.pdf` | Q10 | `该积木由 9 个棱长为 1cm 的正方体构成`；`在边长为 5cm 的正方形木板上挖出下列四种形状的孔洞` | `该积木由 9 个棱长为 $1\,\mathrm{cm}$ 的正方体构成`；`在边长为 $5\,\mathrm{cm}$ 的正方形木板上挖出下列四种形状的孔洞` | 通过 |
| B | `一模/2025/【数学】辽宁省沈阳市东北育才学校2025-2026学年高三上学期第一次模拟考试试卷（含答案解析）.pdf` | Q18 | `是否有 99.9%的把握认为村民的性别与参与管理的意愿具有相关性？` | `是否有 $99.9\,\%$的把握认为村民的性别与参与管理的意愿具有相关性？` | 通过 |
| B | `三模/2026/【数学】哈九中2025-2026学年高三下学期第三次模拟考试试题（含答案解析）.pdf.pdf` | Q4 | `用分层随机抽样的方法抽取 1%的学生进行调查` | `用分层随机抽样的方法抽取 $1\,\%$的学生进行调查` | 通过 |

语料审计：A 库 PDF 121 份——文本层可解析 65、纯图/读不出 56、解析失败 0；
docx 2 份可解但 OMML 公式对象丢失，`.doc` 2 份旧格式不支持。
B 库有限抽样 PDF 24 份（共 151 份）——文本层可解析 17、纯图/读不出 7、失败 0；
docx 4 份中可解 2 份，同样因 OMML 丢失未选；`.doc` 0 份。
两库 `range/tolerance/dimension` 三类命中均为 **0**；证据：
`.system_generated/unit-norm-real-04/parse_audit.md`。
按卡“不得伪造”，真题表只覆盖语料实际存在的多字符单位、中文单位、百分比、
负数温度与单字母上下文；范围/公差/尺寸由单测 golden 覆盖。

## 【测试与门禁】

- 指定 8 模块：`254` 例 `OK (skipped=5)`，合计 12.117s。
  - `test_unit_norm` 57、`test_scan_text` 18、`test_vlm_notation` 41、
    `test_question_parser` 49、`test_build_documents_shapes` 23、
    `test_pending_api` 35、`test_clean_latex` 18、`test_file_size_contract` 13。
- `bash scripts/check-quick-gate.sh`：**PASS（6 项全过）**；
  `ERROR 0 · WARN 35 · INFO 3`，451–550 行预警 22 份，`unit_norm.py` 不在其中。
- 行数（splitlines）：`unit_norm.py` **450**、`unit_lexicon.py` 82、
  `test_unit_norm.py` 431；冻结 `latex_style_dict.py` **506 零改**。
- 禁改区：`data/` 零写，`test_papers/`、`engines/`、插件仓零改，
  `LICENSE`、AGENTS 铁律、`question_contract.py` 未触碰；
  `tools/onnx_probe.py` 他人未跟踪文件未 stage/改/删。

## 【未决项】

1. 单字母覆盖偏保守：真题 `经过 420s`、`超过 1 h`、`购买10g 黄金` 因 ±8 字内
   没有“时间/质量”名词而不归一。是否把“经过/超过/黄金”等扩进量词表，需按误收
   风险拍板；本卡不擅自放宽。
2. VLM 路径仍不回传 `unit_conflict`：`document_from_ai` 没有安全的 extensions 位置，
   按卡只报缺口，不硬接。文字直取路径已落
   `extensions["org.jiuzhang.editor"]["unit_pending"]`。
3. MinerU 仍未接（无单一最终题目 dict 入口）。
4. 下游 `dollar_number` 对 `$3$` 的拆分：本卡 10 题实测最终链路 0 改动，未改
   `dollar_number`；历史 `3至5cm → $3$ 至 $5\,\mathrm{cm}$` 的潜在冲突仍留在
   #UNIT-NORM-01 记录中，真实语料本次 0 命中范围题。

---

# 补充 · UNIT-NORM-03（集成欠账）

- 基线：`3cd474f`；只动 `app/core/content/` 与 `app/core/ingest/recognize/`
  及两份测试；`tools/onnx_probe.py`（他人未跟踪）未 stage／未改。
- 结论：四处集成欠账全部落地，8 模块 259 例全绿，10 题 25 片段 0 失败。

## 一、四处欠账（改前 → 改后）

| # | 欠账 | 改前 | 改后 |
| --- | --- | --- | --- |
| 1 | 下游 `dollar_number` 拆范围左端 | `$3$ 至 $5\,\mathrm{cm}$` → `3` 至… | 保留 `$3$ 至 $5\,\mathrm{cm}$`；孤立 `$3$`、`至 $3$` 仍拆 |
| 2 | `scan_text` 转义美元双包 | `\$3cm\$` → unit_norm → `\$$3\,\mathrm{cm}$\$` | → `\$3\,\mathrm{cm}\$`；真实 `$3cm$` → `$3\,\mathrm{cm}$` |
| 3 | VLM 丢 `unit_conflict` | `recognize_image` 归一后 pending 静默丢弃 | 落 `extensions["org.jiuzhang.editor"]["unit_pending"]`，`document_from_ai` 原位带上 |
| 4 | 过程词单字母保守 | `经过 420s`、`超过 1 h`、`购买10g` 不归一 | 归一为 `$420\,\mathrm{s}$`／`$1\,\mathrm{h}$`／`$10\,\mathrm{g}$`；明确量词优先 |

过程词规则：`PROCESS_NOUNS = ("经过", "超过", "购买", "达到", "约为")`，
只在 ±8 字窗口内**没有**明确量词（`长/质量/速度/电流…`）时，按单位字母自身维度收；
`质量为 3 m`、`速度为 3 A`、`长为 3 g`、`经过路段长为 3 g` 仍不归一并记
`unit_dim_mismatch`。

## 二、改动文件（行号为改后）

| 文件 | 要点 |
| --- | --- |
| `app/core/content/dollar_number.py:31` | 裸数字公式后紧跟「至/到」（含空白）保留 `$…$` |
| `app/core/content/unit_norm.py:227` | `_accepts` 把单位自身维度传给证据函数 |
| `app/core/content/unit_norm.py:359` | `\$…\$` 成对时只规整内部，不再叠内层 `$` |
| `app/core/content/unit_lexicon.py:46,76` | 过程词表＋证据优先级（明确量词 → 过程词 → 无） |
| `app/core/ingest/recognize/vlm_local.py:198` | 归一 pending 写回 `org.jiuzhang.editor.unit_pending` |
| `app/core/ingest/recognize/shared.py:89` | `document_from_ai` 透传该 pending，不碰契约 |
| `tests/test_clean_latex.py:245` | 范围左端保留／孤立数字照拆（3 正 3 反） |
| `tests/test_unit_norm.py:284,297,455,464` | 过程词 6 例、明确量词 2 例、转义美元、VLM pending 接线 |

契约 `question_contract.py` 未改；`extensions` 本就允许反向域名键
（`org.jiuzhang.editor` 与 `local.py` 同款先例）。

## 三、测试

指定 8 模块：**259 例 OK（skipped=5）**，12.400s。

| 模块 | 例数 | 结果 |
| --- | --- | --- |
| `test_unit_norm` | 61 | OK |
| `test_clean_latex` | 19 | OK |
| `test_scan_text` | 18 | OK |
| `test_vlm_notation` | 41 | OK |
| `test_question_parser` | 49 | OK |
| `test_build_documents_shapes` | 23 | OK |
| `test_pending_api` | 35 | OK（skip 5） |
| `test_file_size_contract` | 13 | OK |

## 四、10 题真题复跑（只读，两库合抽）

脚本：`.system_generated/unit-norm-real-02/run_real_bank.py`；
产物：同目录 `real_bank_table.md`／`real_bank_report.json`。

| 来源 | 题号 | 新增/关键片段 | 归一后 | 判定 |
| --- | --- | --- | --- | --- |
| 黑龙江省实验2023-2024高一下期末 | 7 | `经过 420s 后看山顶的俯角为` | `经过 $420\,\mathrm{s}$ 后看山顶的俯角为` | 通过 |
| 大庆铁人2021-2022高二下期末 | 12 | `…每天玩手机超过 1 h` | `…每天玩手机超过 $1\,\mathrm{h}$` | 通过 |
| 哈师大附中2023-2024高一上10月月考 | 3 | `一位顾客到店里购买10g 黄金` | `…购买$10\,\mathrm{g}$ 黄金` | 通过 |
| 哈师大附中2023-2024高一上10月月考 | 3 | `先将5g 的砝码放在` | 原样保留（窗口内无过程词，保守） | 通过 |
| 黑龙江省实验2023-2024高一下期末 | 7 | `速度为 50m/s` | `$50\,\mathrm{m/s}$` | 通过 |
| 黑龙江省实验2023-2024高一下期末 | 9 | `临界点为50%` | `$50\,\%$` | 通过 |
| 黑龙江省实验2023-2024高一下期末 | 15 | `抽取 5 人` | `5<NBSP>人` | 通过 |
| 哈九中2023-2024高二下期末 | 16 | `温度为−8℃` | `$−8\,^{\circ}\mathrm{C}$` | 通过 |
| 大庆实验2021-2022高一下期末 | 10 | `边长为 24m` | `$24\,\mathrm{m}$` | 通过 |
| 大庆铁人2021-2022高一下期末 | 18 | `排名靠前 10%` | `$10\,\%$` | 通过 |
| 吉林长春2025-2026高三三模 | 7 | `A. 20% B. 30% …` | 四个选项均包公式 | 通过 |
| 哈六中2023-2024高一下期末 | 7 | `5cm，12cm，高为 17cm` | 三段全归一 | 通过 |

合计 **10 题 / 25 片段**：失败 0、`dollar_number` 二次改动 0、最终链路改动 0、
`pending` 0（与 UNIT-NORM-02 持平，无回归）。

## 五、门禁与行数

- `bash scripts/check-quick-gate.sh`：**PASS（6 项全过）**，ERROR 0。
- 行数：`unit_norm.py` 452（门禁口径；`wc -l` 451）——落在 451–550 预警区，
  只在 451–550 排队拆、不拦；本卡为守最小改动未再压缩，超出 450 目标 1–2 行。
  `unit_lexicon.py` 90、`dollar_number.py` 36、`vlm_local.py` 312、`shared.py` 138、
  `test_unit_norm.py` 481、`test_clean_latex.py` 258。
- 冻结 `latex_style_dict.py` **506 零改**；`data/`、`test_papers/`、`engines/`、
  插件仓、`LICENSE`、AGENTS 铁律、`question_contract.py` 零触碰。

## 六、未决项

1. `先将5g 的砝码放在` 保持不归一：窗口内无过程词，单字母 `g` 无语境证据；
   是否把“砝码/黄金/物体”等补进量词表仍需按误收风险拍板。
2. 过程词仍限 ±8 字，超长间隔句（如“经过…（20 字）…3 m”）不收，宁缺勿误。
3. MinerU 仍未接（无单一最终题目 dict 入口）。
4. `unit_norm.py` 452 行已进预警区，后续扩规则需先拆文件。

---

# 补充 · UNIT-NORM-04（识别路径接线）

- 基线：`79dc52b`；`tools/onnx_probe.py`（他人未跟踪）未 stage／未改。
- 结论：单位归一并到公共组装点 `intake.text._document`，六条识别路全部覆盖、
  只归一一次；8＋1 模块 270 例全绿；真题 10 题 0 失败。

## 一、路径入口表

| 路径 | 最终题目 dict 入口 | 是否接线 | 测试 | 真云/真服务 |
| --- | --- | --- | --- | --- |
| 文字直取 / tex / md / docx | `intake.text._document` | 是（公共点） | `CommonAssemblyTest` 3 例 | — |
| 本地 VLM | `vlm_local.recognize_image` → `shared.document_from_ai` → `_document` | 是 | `VlmLocalPathTest` 2 例 | fake `_chat` |
| MinerU 云端 | `mineru.run` → `build_documents` → `_document` | 是 | `MineruPathTest.01` | fake `extract_in_batches`，真云未跑 |
| MinerU 本地 | `mineru_local.run` → `build_documents` → `_document` | 是 | `MineruPathTest.02` | fake `parse_image`，真服务未跑 |
| 云端 OCR | `ai.run` → `document_from_ai` → `_document` | 是 | `CloudPathTest.01` | fake `recognize`，真云未跑 |
| 云端 VLM／审核 ai 步 | `reidentify._whole_question` → `document_from_ai` → `_document` | 是（同一入口） | `CloudPathTest.02` | 真云未跑 |
| 整题重认 MinerU/本地 VLM | `reidentify` → 上述入口 | 是 | 复用上述 | 真服务未跑 |
| 公式片段重认 | `formula.replace_fragment` | 不适用：只换公式 LaTeX，不出新题 dict | — | — |
| 占位壳 / 自动切图占位 | `_placeholder` / `_image_shell` | 不需要：无单位正文 | — | — |
| 审核改稿后入库存量 | `bank.write._intake_document` | 未接：非识别路径，本卡范围外 | — | — |

`MinerU` 既有的 40 页串行分批未动；`document_from_ai` 原先的 pending 透传已删，
归一只在 `_document` 做一次，不重复。

## 二、改动文件（行号为改后）

| 文件 | 改动 |
| --- | --- |
| `app/core/ingest/intake/text.py:13,236` | 引入 `unit_norm`；`_document` 出口统一归一，pending 落 `extensions["org.jiuzhang.editor"]["unit_pending"]` |
| `app/core/ingest/recognize/local.py` | 删本地单点归一（`_document` 已统一） |
| `app/core/ingest/recognize/vlm_local.py:196` | 删识别后单点归一，只留记号规范 |
| `app/core/ingest/recognize/shared.py` | 删 `document_from_ai` 的 pending 透传（归一后移） |
| `tests/test_build_documents_shapes.py:29,224` | 对照快照先套同一归一再逐字段比；`分` 现按 CJK 单位补 NBSP 属预期口径 |
| `tests/test_unit_norm.py:442,464` | 本地 VLM 断言改到最终 document |
| `tests/test_unit_norm_paths.py`（新增，192 行） | 公共点、local、VLM、MinerU 云/本地、云 OCR/VLM 共 11 例 |

验收点：`3cm → $3\,\mathrm{cm}$`；answer 原样（`"3cm"`、`"C"`）；
`已知 m>0，长 3m` 落 `unit_conflict`；已有 `$x=3$` 不重包；二次归一逐字不变。

## 三、测试

指定 8 模块＋新增接线模块：**270 例 OK（skipped=5）**，11.643s。

| 模块 | 例数 | 结果 |
| --- | --- | --- |
| `test_unit_norm` | 61 | OK |
| `test_clean_latex` | 19 | OK |
| `test_scan_text` | 18 | OK |
| `test_vlm_notation` | 41 | OK |
| `test_question_parser` | 49 | OK |
| `test_build_documents_shapes` | 23 | OK |
| `test_pending_api` | 35 | OK（skip 5） |
| `test_file_size_contract` | 13 | OK |
| `test_unit_norm_paths`（新增） | 11 | OK |

## 四、真题回归与门禁

- `.system_generated/unit-norm-real-04/run_real_bank_combined.py` 只读复跑：
  10 题／24 片段，失败 0，`dollar_number` 二次改动 0，最终链路改动 0，pending 0。
  该脚本把 `经过 420s` 的期望由「保留」改为「归一」（历史口径升级，不改原件）。
- `bash scripts/check-quick-gate.sh`：**PASS（6 项全过）**，ERROR 0。
- 行数：`intake/text.py` 377、`local.py` 66、`vlm_local.py` 304、`shared.py` 130、
  `test_build_documents_shapes.py` 256、`test_unit_norm.py` 479、
  `test_unit_norm_paths.py` 192；冻结 `latex_style_dict.py` **506 零改**。
- 禁改区：`data/`、`test_papers/`、`engines/`、插件仓、`LICENSE`、AGENTS 铁律、
  `question_contract.py` 零触碰；`tools/onnx_probe.py` 未动。

## 五、未决项

1. 真云 MinerU／云端 OCR/VLM 未跑（无 token，卡内禁出网）；只以 fake 传输层验证
   到 `save_back` 前的最终 document。
2. 本地 MinerU／本地 VLM 真实模型未跑；同理由 fake 验证组装口径。
3. `_document` 归一后，文本类题里的「分」等 CJK 单位会补 NBSP（Q12/Q16 对照
   快照即此差异），属预期新口径；若要与旧存量逐字一致需另行拍板。
4. 审核改稿后的库存量入口 `bank.write._intake_document` 未接，本卡未授权范围；
   如存量也要求归一需单开卡。
