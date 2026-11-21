# 回传单 · TEXT-DIRECT-BENCH（原文直取五段评测）

```
【回执编号】 #TEXT-DIRECT-BENCH
【回执时间】 2026-11-21 21:55:00+08:00
【实际耗时】 约 18 分
【执行结果】 部分成功（P1–P6 全跑；P4 本地抽样 20/20；云路径全部未跑）
```

同一套 5 靶卷：I1 / I2 / I3 / A2 / A3（全部来自 `test_papers/` 只读）。
零源码改动；隔离目录 `JZO_DATA_DIR=.system_generated/text-direct-bench/20261121-text-direct/data`、
`JZO_PLUGINS_DIR=.../plugins`，未启动服务、未占生产 65496、未开子会话。
云端 API 零调用；MinIO 未上传；本地公式座只送行内小裁图，未送大图。

## 【改动清单】

- 新增（证据脚本，均在 `.system_generated/`，被 `.gitignore:18` 忽略）：
  - `bench_core.py` —— P1–P5 直调产品既有函数（文字层/清洗/位图检测/P2T/归一）；
  - `p6_units.py` —— P6 独立离线模拟（数值+单位整段进公式，三张表）；
  - `render_evidence.py` —— Playwright + 产品同款 MathJax（3.2.2）并排截图与溢出实测。
- 新增（进库）：`docs/handoff/receipts/text-direct-bench.md`（本回单）、
  `.qoder/records/biz/2026-11/20261121_text-direct-bench.md`（业务记录）。
- 修改：无。删除：无。
- 禁改区自查：LICENSE / AGENTS 铁律一二 / `app/core/question_contract.py` / `data/` —— **均未触碰**（`git status` 仅上述两文件）。

## 【包结构自检】

本次不涉及插件。

## 【三查结果】

本卡不涉及插件前端；插件侧 `fetch(` / `parent.document` / `localStorage` 未新增任何代码，命中数保持 0（未动插件仓）。请求 id 无新增。

## 【测试与探针】

### 1. 各段实测（命令与数字）

命令（均 `.venv/Scripts/python.exe`）：

```
.venv/Scripts/python.exe .system_generated/text-direct-bench/20261121-text-direct/bench_core.py
.venv/Scripts/python.exe .system_generated/text-direct-bench/20261121-text-direct/p6_units.py
.venv/Scripts/python.exe .system_generated/text-direct-bench/20261121-text-direct/render_evidence.py
```

| 段 | 做法（产品函数） | 实测结果 |
|---|---|---|
| P1 文字层原始串 | `pypdfium2 textpage.get_text_range()`，不清洗 | 5 卷共 44,656 字符；PUA 原始 3,677 个（I1 1228 / I2 56 / I3 175 / A2 2130 / A3 88） |
| P2 PUA/结构/箭头清洗 | `_pdf_text_lines` → `pua_symbols.page_chars`（`decode_mirrors` + `bind_vector_arrows`）＋跨页页眉页脚 `filter_pages` | 115 题；PUA 残留 162 个（I1 28 / I2 9 / I3 0 / A2 116 / A3 9）；`missing` 字形 0；选项 183 个、小问标记 93 个 |
| P3 行内位图检测 | `inline_formula_images.detect`（200dpi 题块坐标） | 命中 85 张，全部在 I3；I1/I2/A2/A3 为 0。I3 为 2-up：q1–7 左栏 x≈147、q8–14 右栏 x≈1673，左右归属与题号链一致 |
| P4 combo 公式裁图 → 本地公式座 | 300dpi 整页按 `page_box` 裁图 → `formula_p2t.recognize`（Pix2Text·MFR，最小本地档） | 抽样 20/20 跑完，`ok=20`、失败 0；**抽样质量：12 张真公式、8 张为 `A B C D`/单字符 `z`/`i`/上标碎片**（P3 精度约 60%） |
| P5 归一后正文 | `scan_text.parse_scan_text` → `vlm_notation.normalize_question` → `latex_norm.clean(compare=True)` | 115 题全部出正文；本段只做文字层归一，**不含 P4 回填**（回填在生产组合路 `formula.py` 内） |
| P6 数值+单位整段进公式（离线） | `p6_units.py` 对 P2/P5 逐行正则，白名单 16 个单位 | 检查 13 个候选：**多字符真单位命中 0**；疑似误包 13（单字母变量同名 12 + “80%分位数”1）；溢出 0（最大公式宽 50.8px） |

### 2. 四层判据（逐卷，不只看总分）

| 卷 | 结构 | 文字 | 公式 | 渲染（并排） |
|---|---|---|---|---|
| I1 | 12 页 / 27 题 / 40 选项 / 15 小问；题号链连续 | PUA 1228→28；确定文本 24、待核 3 | Q5 `PF⊥x轴`、`|PF|=3` 对；Q5 `F(2,0)` 对 | **一致** |
| I2 | 2 页 / 19 题 / 40 选项 / 11 小问 | PUA 56→9；确定文本 18、待核 1 | Q3 文本与选项对 | **基本一致**（`\%` 裸反斜杠直接显示） |
| I3 | 2 页 / 19 题 / 24 选项 / 15 小问；2-up 左右栏归属正确 | PUA 175→0；确定文本 19 | P4 抽 20 张：`A={x\|x²−4x−5<0}`、`(1+2i)z=2−i`、`π/4`、`f(x)=x−sinx−2/(2026^x+1)` 均**对**；Q7 `sin(ωx+φ)(ω>0,0<φ<π/2)` **半对（尾被截）** | **不一致**：P5 只剩“已知函数 的部分图象…”，函数式与四个选项的公式全缺（行内位图未回填） |
| A2 | 12 页 / 33 题 / 35 选项 / 37 小问 | PUA 2130→116；确定文本 27、待核 6 | 回归方程 `ŷ=−0.05x+a` 对；表格被拍平成一行 | **不一致**（表格结构丢失） |
| A3 | 4 页 / 17 题 / 44 选项 / 15 小问 | PUA 88→9；确定文本 15、待核 2 | 原式 `⅓x³−(a+1)x²+4ax+b` 变成 `13x3−(a+1)x2…`，`(9/2,0)` 变 `9 2,0( )` | **不一致**（分式/上标丢失） |

三桶总计（115 题）：确定文本 103 / 待核 12；确定公式（无公式题）18 / 待核 97 / 缺 0。

### 3. P6 三张表（详见证据 `p6_tables.md`）

- 表 1「命中」：**0 条**。这 5 卷没有 `3cm/85%/9.8m/s^2` 这类多字符真单位。
- 表 2「误包/疑似误包」：**13 条**——12 条单字母 `m/s` 与数学变量同名
  （如 I1 Q5 “方差记为 s²”被读成 `2 s`、A2 Q5/Q7 “3m/4m”是参数），
  1 条 “80%分位数”是统计名词。
- 表 3「断行/溢出」：13 条逐一 MathJax 实测，容器 520px，**溢出 0**，最大公式宽 50.8px。
- 规约自检：题号“第 3 题”、年份“2026 年”、分值“（5分）”、页码“第 3 页”、
  中文单位“3 厘米/5 千克”、选项“A.”、纯数字“12345” —— 全部未命中（False）。

### 4. 前端/渲染证据

Playwright Chromium 真浏览器加载产品同款
`static/vendor/mathjax/jzo_mathjax.js + tex-svg-full.js`，显式 `typesetPromise` 后截图；
5 张并排图落 `render/render_{I1,I2,I3,A2,A3}.png`，原卷裁图 300dpi。
**关键观察**：`startup.promise` 解析时首轮排版尚未完成（容器数 0），显式
`typesetPromise` 后才生成 `mjx-container`；该坑已写进证据脚本，避免后续误判“公式没渲染”。

## 【未决问题与偏离】

- **P5 不含公式回填**：本卡把 P5 限定为“文字层归一后正文”，P4 单独成段；生产组合路会把
  P4 的 LaTeX 回填进正文。因此 I3 渲染“缺公式”证明的是**当前文字直取段的上限**，
  不是产品最终输出；最终产品仍需 P4 回填闭环。
- **P4 抽样 20 张全部 `ok`，但精度有水分**：8/20 是选项字母与上标碎片；P2T 把
  `A B C D` 也转成 `A B C D`。P3 命中 85 张的“公式精度”需按上下文合并后再评。
- **P2 PUA 未清零**：I1 28、I2 9、A2 116、A3 9。原因未逐字归因（可能是无 ToUnicode 的
  字形或未收编的私有区码），本卡只记数，未改清洗器。
- **P5 两处表面瑕疵**：`\%` 在正文中裸显示反斜杠（I2 Q3）；I1 Q5 出现数字粘连
  `21122s`（多行公式拍平所致）。均未修源码，只留证。
- **未跑项**：云 OCR/云视觉/MaaS 全部按口径零调用；A1/C3 干净对照未跑（时间盒内优先 5 靶卷）；
  P4 只用了 P2T 一座，未做多座对照；大图 Vulkan 路径未触碰。
- **解释性口径**：「确定公式」= 该题无公式可判；「待核」= 有公式但需人眼对原卷。
  渲染结论只对所选代表题负责（每卷 1 题），不是全卷逐题。

## 产物路径

- 证据根：`.system_generated/text-direct-bench/20261121-text-direct/`
  - `probe.toml`、`p1_raw_*.txt`、`p2_questions_*.json`、`p3_spans_*.json`、
    `p4_formula.json`、`p5_norm_*.json`、`table_*.csv`、`p6_units.json`、
    `p6_tables.md`、`p6_overflow.json`、`crops/`、`render/`、三个脚本
- 回单：`docs/handoff/receipts/text-direct-bench.md`
- 业务记录：`.qoder/records/biz/2026-11/20261121_text-direct-bench.md`

---

# 补充 · P6-v2（2026-11-21 主公新拍板口径）

原 P1–P6 结果与证据未回改；新增独立脚本 `p6_units_v2.py` 与
`p6_v2_measure.py`，只读复用已生成的 P2/P5 正文。

## 新口径落法

- 符号连接 `-、–、~、～` 统一 `$3\sim5\,\mathrm{cm}$`；
- 中文“至/到”保字：`$3\text{ 至 }5\,\mathrm{cm}$`，仍是一个公式段；
- 公差 `$3.0\pm0.1\,\mathrm{cm}$`；尺寸 `$3\,\mathrm{cm}\times5\,\mathrm{cm}$`；
- 中文单位名（厘米/米/千克/分/人/年/月/日/题/页）一律不进；
- 无单位纯数字范围（如 `3～5`）无数学上下文 → 待核，不硬包。

## v2 计数（单列）

| 项目 | 数 |
|---|---|
| 范围命中 | 0 |
| 公差命中 | 0 |
| 尺寸命中 | 0 |
| 单值待核/疑似（沿用原卡） | 13 |
| **中文单位误包** | **0**（出现 161 处，全部保持文本） |
| **题号/年份范围误包** | **0** |
| 无单位纯范围待核 | 4（`98.5-5.8`、`1-2`、`1 -1`、`2 -2`，均无单位、无数学上下文） |
| 溢出 | 0（17 条实测，最大宽 84.5px） |

## 正向自检（语料无实例，用样例证规则）

| 样例 | 产出 |
|---|---|
| `3~5cm` | `$3\sim5\,\mathrm{cm}$` |
| `3至5cm` | `$3\text{ 至 }5\,\mathrm{cm}$` |
| `3.0±0.1cm` | `$3.0\pm0.1\,\mathrm{cm}$` |
| `3cm×5cm` | `$3\,\mathrm{cm}\times5\,\mathrm{cm}$` |

反向自检：`长 3 厘米`、`重 5 千克`、`2020～2025年`、`第3～5题`、
`3～5`、`得分 5 分`、`第 3 页`、`A.` —— 全部未被包（False）。

证据：`p6_v2_units.json`、`p6_v2_tables.md`、`p6_v2_overflow.json`、
`render/p6_v2_probe.html`。

