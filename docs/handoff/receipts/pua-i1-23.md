# 机械证据回传单 · #PUA-I1-23（I1 卷剩余 MathType 私用码解码）

【回执编号】 #PUA-I1-23
【回执时间】 2026-11-21 10:43:53+08:00
【执行结果】 成功（判据扩面与卡面码数口径主动披露，见【未决问题与偏离】）

军令：刀 A（#PUA-MAP-01）后 I1 卷仍余 23 个未解码 MathType 私用码位，本卡逐码
600dpi 目检定身份、能唯一识别的进表、认不准的不猜。先例方法论采信
`.system_generated/private-use-recon/report.toml`（钥匙=(字体族,码位)，不套通用
Adobe Symbol 表）。F072/F075 已交几何绑定层（#VECTOR-ARROW-01），先实测扣除。

## 【改动清单】

底座仓 `E:\jiuzhang\jiuzhang-operator`（插件仓零改）：
- 修改：`app/core/content/pua_symbols.py`（289→308 行）——
  :6-7 docstring 证据引用补 I1 报告；:35-36 表头注释补「F0D9 帽子重音、
  F0EC–F0EF 括号拆件已识别但故意不进表」；:38-79 `MATH_TYPE_SYMBOLS` 追加
  17 条（SymbolMT 14：F022=∀ F02A=∗ F05C=∴ F063=χ F071=θ F077=ω F0B4=×
  F0B9=≠ F0BB=≈ F0CC=⊂ F0CD=⊆ F0CF=∉ F0D8=¬ F0E5=∑；MT-Extra 3：
  F049=∩ F051=∵ F055=∪），按码位序插入，旧 25 条一条不动。
  表结构、族门控 `font_family`、`map_char`/`map_text`/`read_char`、几何绑定层
  全部零重构。
- 修改：`tests/test_pua_symbols.py`（188→275 行）——:54-73 新增 `EXPECTED_I1`
  17 条钉子（独立复写报告结论，不引用生产表）；:75 `I1_HOLD_CODES`；
  :87-97 整表相等断言扩为两报告合并 42 条（旧 25 条逐条子集断言原样保留，
  见偏离①）；:219-273 新增 `I1SymbolsTest` 6 例（逐码命中换字、非族不换、
  保留码原样、未知码原样、混族 map_text、幂等）。旧 14 例除上述整表钉子扩面
  外判据零改。
- 新增：`tools/pua_i1_probe.py`（204 行，只读真卷探针，隔离 JZO_DATA_DIR，
  回退口径=patch 掉 17 条新键复跑）。
- 新增（证据留盘，不入提交）：`.system_generated/pua-i1-recon/`
  （enumerate_i1.py / make_montage.py / f0d9_contexts.py / enumeration.toml /
  report.toml / samples 78 张 / montage 22 张）、`.system_generated/pua-i1-fix/run1/`
  （probe.toml＋i1 前后行文本）。
- 删除：无。
- 禁改区自查：LICENSE 未触；AGENTS.md 铁律一二未触；`question_contract.py` 与
  `latex_style_dict.py`（冻结 506 行）零触碰（git status 无此二文件）；`data/` 零写
  （探针 JZO_DATA_DIR 指证据目录临时 data）；`tools/onnx_probe.py` 未 stage；
  净室——全部代码当次手写，未参考旧项目。

## 【包结构自检】

不涉及插件，本项不适用。

## 【三查结果】

本卡无插件侧改动，`fetch(`/`parent.document`/`localStorage` 三查不适用；
快门禁内置全插件面三查包含在 PASS 内（6 项全过）。

## 【测试与探针】（全部当次实测，解释器 .venv/Scripts/python.exe）

- 侦查实测（read_char 层＋bind_vector_arrows 扣除，I1 全卷 12 页）：
  刀A 后原始 PUA 294 次；箭头层消费 16 次（F072×4＋F075×12，零残留）；
  残留 278 次、22 个不同码位。22 码逐码结论（report.toml，无占位）：
  **17 码进表**（219 次，全部 600dpi 字形＋上下文双重实证，高置信）；
  **F0D9 交几何层**（13 次：字形 ∧ 形但 13/13 实例压在基字母正上方 5–10pt，
  是回归公式 b̂/â/ŷ 帽子重音，无一例独立逻辑与；坐标证据 f0d9_contexts.py）；
  **F0EC/F0ED/F0EE/F0EF 不进表**（46 次：分段函数/方程组大括号的上钩/中尖/
  下钩/竖杆四件，每件 11.1pt 成组出现，逐字换 { 会拆碎括号；全部实例上下文
  核对）。219+13+46=278 账目闭合。无「认不准」码。
- 单测（禁 pytest/discover，逐模块点名）：
  - `tests.test_pua_symbols` → **Ran 20 tests, OK**（旧 14＋新 6）。
  - `tests.test_vector_arrow` → **Ran 15 tests, OK**。
  - `tests.test_page_render` → **Ran 64 tests, OK (skipped=4)**（skip 为既有
    环境项：缺 testdata/20261105/模拟1.pdf，与本卡无关）。
  - `tests.test_ingest_scan` → **Ran 14 tests, OK**。
- 真卷探针 `tools/pua_i1_probe.py run1` → **18/18 PASS**
  （pypdfium2 直读 test_papers 七卷，走 regions `_pdf_text_lines` 生产出口）：
  - I1 残留 before/after = **278 → 59**（回退表恰为刀A原 25 条）；after 残留
    全部落在 5 个故意保留码 {F0D9, F0EC, F0ED, F0EE, F0EF}，与侦查账目一致。
  - I1 箭头消费数不变：heads 4＋shafts 12 全绑（16/16）。
  - I1 行文本抽查新映射真出现：∵ ∴ × ∑ θ ∀ ⊆ ∪ 八字全中。
  - **刀A+箭头不变量**：I3/A2/A3/I2/C3/A1 六卷新旧文本剥箭头/包装后非空白
    字符逐字相同（六卷全页，回退口径=patch 新条目）。
  - 证据：`.system_generated/pua-i1-fix/run1/probe.toml`＋
    `i1_lines_before.txt` / `i1_lines_after.txt`。
- 快门禁：`bash scripts/check-quick-gate.sh` → **PASS（6 项全过）**（当次实测；
  22 份 451–550 行体积 WARN 为存量排队项，非本卡引入；本卡三文件
  308/275/204 行，全部 ≤400 优先档内）。
- `git status` 自查：改动面仅上述两修改文件＋新探针＋回单＋biz 记录；
  `tools/onnx_probe.py` 仍 untracked 未 stage；无 data/ 内容。

## 【未决问题与偏离】

- 偏离①（判据扩面，唯一必要改动）：旧例 `test_table_is_exactly_report_25`
  钉死整表==25 条，追加条目后该等式必然不成立。处理：改名
  `test_table_is_exactly_recon_reports`，旧 25 条改为逐条子集断言（判据不放松）
  ＋整表==两报告合并 42 条（不许长出报告外条目）。其余 13 例判据零改。
- 偏离②（卡面码数口径）：卡说 23 码，实测 read_char 层残留 22 码＋F075
  （当时未交箭头层）=23，F072 刀A 时已登记 None 不计欠账；现 F072/F075 共
  16 次全被几何层消费。本卡实际治 22 码，三态结论齐全。
- 偏离③（F02A 码位二选一）：N* 星号取 U+2217 ∗（算子星），U+002A 为等价
  备选，LaTeX 同为 *；沿 F0D7 ·/⋅ 先例披露。F0CC 卷面用 ⊂（线在面内）照
  字形直取 U+2282，不擅自改 ⊆。
- 欠账①（帽子重音）：F0D9×13 交几何层，但 `bind_vector_arrows` 现只认
  F072/F075，帽子绑定需另卡扩展（本卡不动绑定逻辑，卡面「零重构」）。
- 欠账②（括号结构件）：F0EC–F0EF×46 留结构合成层另卡；逐字映射会拆碎
  大括号，故意不进表。
- 欠账③：I1 公式主体位图路线不受本卡影响（刀A 范围口径沿先例）。
- 下架开关：逐条删 `MATH_TYPE_SYMBOLS` 新条目即逐条复原；17 条整批删即
  回到刀A 原表（探针回退口径已实证等价）。模块结构未重构。
- push 按铁律 hold，底座一笔本地提交（瞬态身份 MT-Blaze）待中央枢纽验收。
- 未验证：无前端改动，未走浏览器真人路径（本卡验收口径即文本行出口，不适用）。