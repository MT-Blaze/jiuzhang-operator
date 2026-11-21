# 机械证据回传单 · #PUA-KINGSOFT（WPS-Kingsoft 与 PMExtra 两族私用字符解码）

【回执编号】 #PUA-KINGSOFT
【回执时间】 2026-11-21 11:06:00+08:00
【执行结果】 成功（设计选择与新发现主动披露，见【未决问题与偏离】）

军令：A2 卷 GUJVGC+KingsoftExtra／HAGENF+KingsoftSign、A3/I2 卷 PMExtra 两族
私用字符解码。600dpi 字形＋上下文目检逐码定身份，高置信进表，认不准不猜，
结构件/重音登记交 #PUA-STRUCT。红线：净室、只动本卡面、冻结字典 506 行与
契约零触、data/ 零写、旧 42 条一条不动、禁 push。

## 【改动清单】

底座仓 `E:\jiuzhang\jiuzhang-operator`（插件仓零改）：
- 修改：`app/core/content/pua_symbols.py`（308→360 行）——
  :2-17 模块 docstring 改述五族门控与镜像码不进表；:31-32 新增
  `KINGSOFT_SIGN`/`PM_EXTRA` 常量；:84-122 `MATH_TYPE_SYMBOLS` 追加 38 条
  （KingsoftExtra 2＋KingsoftSign 34＋PMExtra 2），旧 42 条一条不动；
  :129-142 `font_family()` 扩认 kingsoftextra/kingsoftsign/pmextra 三关键字
  （设计①，单源；symbolmt/mt-extra 两分支逐字不变、顺序在前）。
  `_arrow_family`/`bind_vector_arrows`/`read_char`/`map_char`/`map_text` 零重构。
- 修改：`tests/test_pua_symbols.py`（276→422 行）——
  EXPECTED_KINGSOFT 独立钉子 38 条（:78-116，报告逐条复写不引用生产表）；
  PM_HOLD_CODES/KINGSOFT_HOLD_CODES 故意保留码钉子（:119-127）；
  整表相等钉子扩为 80 条（:146-160，旧 25＋I1 17 条子集断言保留）；
  族门控钉子改写（:186-210）：已解码族认新键（含小写）、未知族仍空串
  （旧例钉 KingsoftExtra/PMExtra=="" 锁的是「当时未解码」旧状态，按卡面
  授权改写，判据不放松）；UNKNOWN_FONTS 含 SimSun/Kingsoft(无 Extra/Sign)/
  MT/Unknown/None/空串；新增 KingsoftPmTest 7 例（:357-418）：逐码正例、
  未知族反例、跨族隔离、镜像/结构/重音保留码原样、未知码原样、混排、幂等。
- 新增：`tools/pua_kingsoft_probe.py`（218 行，只读真卷探针，隔离 JZO_DATA_DIR；
  卡面允许新工具，披露）。
- 删除：无。
- 禁改区自查：LICENSE 未触；AGENTS.md 铁律一二未触；`question_contract.py` 与
  `latex_style_dict.py`（冻结 506 行）零触碰（git status 无此二文件）；`data/` 零写
  （探针 JZO_DATA_DIR 指证据目录临时 data）；`tools/onnx_probe.py` 未 stage；
  `.system_generated/` 证据留盘不入提交；净室——全部代码当次手写，未参考旧项目。

## 【包结构自检】

不涉及插件，本项不适用。

## 【三查结果】

本卡无插件侧改动，`fetch(`/`parent.document`/`localStorage` 三查不适用；
快门禁内置全插件面三查包含在 PASS 内（6 项全过）。

## 【测试与探针】（全部当次实测，解释器 .venv/Scripts/python.exe）

- 侦查（`.system_generated/pua-kingsoft-recon/`，只读）：
  - 枚举 `enumerate_kingsoft.py`：A2 全卷 12 页 raw 2130、箭头层消费 142、
    残留 1988 次/52 码；A3 4 页残留 88 次/14 码；I2 2 页残留 56 次/14 码。
  - 每码前 2 实例 600dpi 字形＋上下文裁样 160 张、目检拼图 80 张，逐码目检。
  - **镜像审计** `mirror_audit.py`（FPDFText_GetMatrix，a<0 判水平翻转）：
    Kingsoft 两族全部码位零镜像（左右括号/花括号各有独立码位）；PMExtra
    F0CB/F0E4/F0E8/F0E9/F0EA/F0EE 六码同码左右互镜（如 F0E4 A3 15 正+15 镜、
    F0EE I2 14 正+12 镜）——查表层只拿 (字符,字体名) 分不清朝向，一律不进表。
  - 三态报告 `report.toml`（build_report.py 合成，账目脚本强校验）：
    A2 进表 1825＋结构 163=1988；A3 进表 8＋结构 77＋几何 3=88；
    I2 进表 5＋结构 37＋几何 14=56。38 个新进表键，无「认不准」码。
- 单测（禁 pytest/discover，逐模块点名）：
  - `tests.test_pua_symbols` → **Ran 27 tests, OK**（旧 20 例判据除必要钉子
    扩面外零改＋KingsoftPmTest 7 例）。
  - `tests.test_vector_arrow` → **Ran 15 tests, OK**（箭头层不受族门控扩展影响）。
  - `tests.test_page_render` → **Ran 64 tests, OK (skipped=4)**（skip 为既有环境项）。
  - `tests.test_ingest_scan` → **Ran 14 tests, OK**。
- 真卷探针 `tools/pua_kingsoft_probe.py run1` → **27/27 PASS**
  （pypdfium2 直读 test_papers，走 regions `_pdf_text_lines` 生产出口；
  回退口径=patch 掉 38 新键复跑，回退表恰为原 42 条）：
  - A2 残留 1988→163，降幅 1825=新表覆盖次数；after 163 次全落在 16 个
    括号拆件保留码；=∠α△⋯⇒↑∩ 行文本抽查全中。
  - A3 残留 88→80（降 8）；I2 残留 56→51（降 5）；after 全为故意保留码；
    ∑| 行文本抽查全中。
  - A2 箭头消费 142/142 不变（heads 47＋shafts 95）。
  - **不变量：I1/I3/C3/A1 四卷新旧文本剥箭头/包装后非空白字符逐字相同**。
  - 证据：`.system_generated/pua-kingsoft-fix/run1/probe.toml`＋
    三卷 before/after 行文本 txt。
- 快门禁：`bash scripts/check-quick-gate.sh` → **PASS（6 项全过）**（当次实测；
  22 份 451–550 行体积 WARN 为存量排队项，非本卡引入；本卡三文件 360/422/218 行）。
- `git status` 自查：改动面仅 pua_symbols.py＋test_pua_symbols.py＋新探针＋
  回单＋biz；`tools/onnx_probe.py` 仍 untracked 未 stage；无 data/ 内容。

## 【未决问题与偏离】

- 设计选择（族门控二选一）：采①扩 `font_family()` 认三新族键（单源）。
  旧例钉 KingsoftExtra/PMExtra 在查表层 `font_family()==""` 锁的是「当时未解码」
  旧状态，按卡面授权改写为「未知族仍空串、已解码族认新键」，判据不放松
  （参照 pua-i1-23 偏离①先例）。MathType 两族（symbolmt/mt-extra）分支逐字
  不变且顺序在前，行为逐字不变（旧 20 例全绿为证）。`_arrow_family` 零改——
  箭头层认族与查表层认族如今对 KingsoftExtra 一致，互不干扰。
- 新发现（本卡最重要披露）：PMExtra 六码括号/花括号**同码左右互镜**
  （F0CB 圆括号、F0E4 花括号、F0E8/E9/EA 方括号三件；文本矩阵 a<0 实证）。
  查表层分不清朝向，若进表会把 ) 换成 ( 、} 换成 {。已识别但一律不进表，
  交 #PUA-STRUCT 结构合成层（该层可读矩阵）。这是 PMExtra 进表率低的主因：
  88+56 次里只有 ∑×7、|×6 共 13 次可安全进表。
- 记号口径披露二处：KingsoftExtra F056 取 U+25B3 △（等边空心几何三角，
  △AEB 语境）而非 U+0394 Δ——与 SymbolMT F044=Δ 同义不同族键，按字形独立判；
  KingsoftSign F07E 取 U+223C ∼（居中波浪，B∼f(A,θ) 对应关系）而非高位 U+007E ~。
- 交 #PUA-STRUCT 欠账清单（已识别不进表，本卡不动绑定逻辑）：
  KingsoftSign 括号拆件 16 码 163 次（F0E6–F0EF 左圆/方/花括号件＋F0F6–F0FB
  右圆/方括号件）；PMExtra 镜像六码 79 次、花括号拆件 F0E0/E1/E2 6 次、
  分数线 F026(A3)×7/F0DC×1、overline F026(I2)×1、帽子 F027×3、
  向量箭头 F029×5/F097×4＋箭杆 F099×4。
- 通用表再次证伪：KingsoftSign F0C7=∩（Adobe Symbol 0xC7 区是 ⊇ 类）、
  F05C=∴；PMExtra F0B1=∑（0xB1 是 ±）——必须按 (族,码位) 目检， report.toml 有载。
- 探针为新工具（卡面允许「新工具或扩 pua_i1_probe 等价，披露」）：结构沿用
  pua_i1_probe 的回退 patch 口径与 strip_arrows 不变量口径，未动旧探针。
- 下架开关：整块仍收在 pua_symbols.py——删本文件、read_char 换回
  get_text_range 即复原；新 38 条与三族键集中一处，可整段摘除。
- 欠账：#PUA-STRUCT（见上清单）。push 按铁律 hold，一笔本地提交（瞬态身份
  MT-Blaze）待中央枢纽验收。
- 未验证：无前端改动，未走浏览器真人路径（本卡验收口径即文本行出口，不适用）。