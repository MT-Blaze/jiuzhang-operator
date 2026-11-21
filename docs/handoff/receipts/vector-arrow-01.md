# 机械证据回传单 · #VECTOR-ARROW-01（文字直取层向量箭头几何绑定映射）

【回执编号】 #VECTOR-ARROW-01
【回执时间】 2026-11-21 10:10:00+08:00
【执行结果】 成功（字面偏离与微调主动披露，见【未决问题与偏离】）

军令：MathType/WPS 卷子的向量箭头是重音字形（U+F072），画在基字母上方、字符流里
却排在基字母甚至整行换行之后，纯查表换字定不了基字符，主公实测两套卷子乱码。
病灶与几何证据采信卡内取证（`.system_generated/vector-arrow-recon/`），施工期只
补了一次字符流顺序确认（I3 'a'@1497/'b'@1501 均在重音 @1504/1506 之前）。

## 【改动清单】

底座仓 `E:\jiuzhang\jiuzhang-operator`（插件仓零改）：
- 修改：`app/core/content/pua_symbols.py`（116→286 行）——
  :2-12 模块 docstring 改述 F072 交几何绑定层；:28 新增 `KINGSOFT_EXTRA` 常量；
  :31-33 故意-None 注释改述「由 bind_vector_arrows 几何绑定层处理」；
  :59 F072 表项仍 None（表本身未删，25 条一条不动）；
  :124-286 新增整块几何绑定层：`ArrowRun` dataclass(:148)、`_arrow_family`(:155，
  只认 mt-extra/kingsoftextra 两族，**不动 `font_family` 查表族门控**)、
  `page_chars`(:165，整页字符+box+字体名采集，坏框交 None)、
  `bind_vector_arrows`(:183，纯函数：F072 锚点→向左吸收同 y 带 F075 箭杆→
  正下方找连续字母数字 run→单字符 `$\vec{x}$`／≥2 字符 `$\overrightarrow{XY}$`，
  绑不上一律原样保留)、`_base_run`(:246)。
- 修改：`app/core/ingest/render/regions.py`:124-137（423→425 行）——薄消费层：
  循环前 `page_chars`＋`bind_vector_arrows` 拿本页绑定表；循环内 skip 下标跳过、
  run 起点吐包装文本并以 run 并集 box 进行宽。原 try/except charbox 与有限性
  检查移入 `page_chars`，其余逐字符逻辑零改。
- 新增：`tests/test_vector_arrow.py`（239 行，15 例合成单测，独立新模块，
  未并入 test_pua_symbols——后者 14 例原样全绿）。
- 新增：`tools/vector_arrow_probe.py`（157 行，只读真卷探针，隔离 JZO_DATA_DIR）。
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

- 单测（禁 pytest/discover，逐模块点名）：
  - `tests.test_vector_arrow` → **Ran 15 tests, OK**。覆盖：单字母箭头、双字母＋
    箭杆吸收（KingsoftExtra 与 MT-Extra 两族、最右段压箭头底下的实测坐标序）、
    重音隔换行、重复重音只吐一次、找不到基字符（空字形/纯箭头/几何不铺满/
    纵向缝超 6pt）保留原样、run 不跨 \r\n、跨度外数字不并 run、
    非 MathType/Kingsoft 族（PMExtra/KingsoftSign/Unknown/空字体名）不受影响、
    有宽度词间空格不吞、假 textpage 走 regions 文本行出口集成、包装文本穿过
    `clean_for_write` 逐字不变且幂等。
  - `tests.test_pua_symbols` → **Ran 14 tests, OK**（原样未改，族门控与 F072
    保留契约仍钉死）。
  - `tests.test_page_render` → **Ran 64 tests, OK (skipped=4)**（skip 为既有环境项）。
  - `tests.test_ingest_scan` → **Ran 14 tests, OK**。
  - `tests.test_ingest_triage` → **Ran 21 tests, OK**。
- 真卷探针 `tools/vector_arrow_probe.py run2` → **14/14 PASS**
  （pypdfium2 直读 test_papers 三卷，走 regions `_pdf_text_lines` 出口）：
  - I3 p1 文本含 `$\vec{a}$` 与 `$\vec{b}$`：`12．已知向量 a = (3,m),b = (2,1) ，且$\vec{a}$ ⊥ $\vec{b}$`。
  - A2 p3 含 `$\overrightarrow{AC}$` 与 `$\overrightarrow{AD}$`（第三组实测是 BD，
    也绑上：`则 $\overrightarrow{BD}$ + $\overrightarrow{AD}$`，+ 为 KingsoftSign
    F02B 未映射字符，属刀 A 范围外，原样保留）。
  - I1 p1 四个选项箭头全绑：`A. $\overrightarrow{CO}$` / `B. $\overrightarrow{OD}$` /
    `C. 2$\overrightarrow{CO}$` / `D. 2$\overrightarrow{DO}$`（2 在跨度外不并 run）。
  - 三个目标页文本行 **零 F072/F075 残留**。
  - 全卷普查：I3 箭头 5/5 绑、A2 47/47 绑、I1 4/4 绑，三卷箭杆残留 0、箭头残留 0。
  - 刀 A 不变量：把 `bind_vector_arrows` 临时 patch 回空绑定即旧行为，三卷**全部
    26 页**新旧文本剥箭头/包装后**非空白字符逐字相同**（⊥、− 等已映射符号一个不变）。
  - 包装文本穿过写库清洗逐字不变且幂等（含 `\overrightarrow` 走 unknown 诊断清单
    但正文保留的实测）。
  - 证据：`.system_generated/vector-arrow-fix/run2/probe.toml`＋
    `i3_p1_lines.txt` / `a2_p3_lines.txt` / `i1_p1_lines.txt`。
    run1 为 13/14（diff 口径含空白，A2 p8/p9 零宽空格被吞致空白差），口径收紧后
    run2 全绿；run1 证据同目录留盘。
- 快门禁：`bash scripts/check-quick-gate.sh` → **PASS（6 项全过）**（当次实测；
  22 份 451–550 行体积 WARN 为存量排队项，非本卡引入；本卡四文件 286/425/239/157 行）。
- `git status` 自查：改动面仅上述四文件＋回单＋biz 记录；`tools/onnx_probe.py`
  仍 untracked 未 stage；无 data/ 内容。

## 【未决问题与偏离】

- 偏离①（KingsoftExtra 识别二选一）：采「另设识别」——`_arrow_family` 独立认
  mt-extra/kingsoftextra，`font_family` 与查表族门控零改。理由：test_pua_symbols
  钉死 KingsoftExtra 在查表层 `font_family()==""` 且 PUA 原样保留，扩 font_family
  会破既有契约；几何层认族与查表层认族本就是两件事。
- 偏离②（卡面事实微调）：卡说 I1 p1「单字母箭头」，实测是**双字母 CO/OD 且带
  F075 箭杆（MT-Extra 族）**——几何法天然覆盖，验收判据「箭头处不再残留 F072」
  达成。A2 p3 卡引 AC·AD 为例，实测同页还有 BD+AD 一组，一并绑上。
- 偏离③（紧邻空格微调）：只吞箭头旁的**零宽排版空格**（宽 ≤0.05pt），有宽度的
  词间空格不动——防误吃词间缝。后果：A2 p8/p9 标点旁空白随之变化（如「y) ，」→
  「y)，」），非空白字符逐字不变；探针 diff 口径据此收紧为非空白字符序列。
- 偏离④（基字符域）：只认 ASCII 字母数字；希腊字母等向量底不绑（三卷无此形态，
  无证据不扩域）。几何容差：纵向缝 -0.5–6pt、并集覆盖 ≥0.6 跨度且左缘缩进
  ≤0.35 跨度（双字母只找到后一个字母时拒绑）、箭杆 y 带 ±0.6pt／缝 ≤2pt，
  均按卡内 600dpi 实测校准。
- 偏离⑤（记号口径）：`\vec` 在冻结字典白名单；`\overrightarrow` 不在
  `_KNOWN_COMMANDS`，清洗器按「不认识就不动」原样保留、只进 unknown 诊断清单
  （实测穿过 clean_for_write 逐字不变）。记号标准 seed 里 vec/overrightarrow
  本就是单字母/多字母两条独立条目，跟随现状。冻结字典零改。
- 施工期真 bug 一处（已修）：箭杆吸收条件原为「段左缘 < 当前跨度左缘」，迭代
  顺序先吸中段会把左缘缩过去、漏掉压在箭头底下的最右段（I1/A2 每支漏一段）；
  改为「段左缘 ≤ 跨度右缘 且 段右缘搭接缝」，与顺序无关。合成单测用实测坐标序钉死。
- 观察项：题块 text 的 words 富化兜底（missing>0 时外部词清单覆盖）为既有行为，
  本卡未触；包装文本加长原文，0.75 长度阈值反而更难被覆盖，方向有利。
- 下架开关（一处）：`regions.py`:125 注释掉 `bind_vector_arrows` 调用（或令其
  直返 `({}, set())`）即整块复原旧行为；helper 整块收在 pua_symbols.py:124-286，
  查表层与消费层其余逻辑不依赖它。
- 欠账：无。push 按铁律 hold，底座一笔本地提交（瞬态身份 MT-Blaze）待中央枢纽收口。
- 未验证：无前端改动，未走浏览器真人路径（本卡验收口径即文本行出口，不适用）。