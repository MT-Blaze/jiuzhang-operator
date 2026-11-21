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
