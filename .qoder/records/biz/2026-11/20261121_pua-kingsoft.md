# 业务记录 · WPS-Kingsoft 与 PMExtra 两族私用字符解码（#PUA-KINGSOFT）

【状态】 已交付（底座一笔本地提交，push hold 待中央枢纽验收）
【发起日期】 2026-11-21
【需求名】 pua-kingsoft
【交付版本】 底座版本号未升（文字直取清洗层映射表追加＋族门控扩面，回单与代码同笔提交）

## [REQ] 2026-11-21

背景：刀 A（#PUA-MAP-01）＋I1 补刀（#PUA-I1-23）落 42 条 (族,码位)→Unicode
映射，只认 SymbolMT/MT-Extra。A2 卷 KingsoftExtra/KingsoftSign 刀 A 时 2130
个 PUA 原样，A3/I2 卷 PMExtra 88/56 个。本卡治这三卷：600dpi 目检逐码定身份，
高置信进表，认不准不猜，结构件/重音交 #PUA-STRUCT。红线：净室、只动本卡面、
冻结字典 506 行与契约零触、data/ 零写、旧 42 条一条不动、禁 push。

## [IMPL] 2026-11-21

- 侦查（`.system_generated/pua-kingsoft-recon/`）：page_chars 层逐字符＋箭头层
  扣除，A2 残留 1988 次/52 码、A3 88/14、I2 56/14；每码 600dpi 字形＋上下文
  裁样 160 张、拼图 80 张逐码目检。**镜像审计**（FPDFText_GetMatrix a<0）揪出
  PMExtra 六码同码左右互镜（F0CB/F0E4/F0E8/F0E9/F0EA/F0EE），查表层分不清
  朝向，已识别但不进表交结构层；Kingsoft 两族零镜像。三态账目脚本强校验闭合：
  A2 进表 1825＋结构 163；A3 进表 8＋结构 77＋几何 3；I2 进表 5＋结构 37＋几何 14。
- `app/core/content/pua_symbols.py`（308→360 行）：设计①扩 `font_family()` 认
  kingsoftextra/kingsoftsign/pmextra（单源；MathType 两分支逐字不变）；
  `MATH_TYPE_SYMBOLS` 追加 38 条（42→80），旧 42 条一条不动，逻辑零重构。
- `tests/test_pua_symbols.py`（276→422 行）：EXPECTED_KINGSOFT 独立钉子 38 条＋
  KingsoftPmTest 7 例；整表钉子扩 80 条；旧族门控钉子按卡面授权改写为「未知族
  仍空串、已解码族认新键」（判据不放松）。
- 新增 `tools/pua_kingsoft_probe.py`（218 行）：回退口径=patch 掉 38 新键。

## [VERIFY] 2026-11-21

- 单测：test_pua_symbols 27/27、test_vector_arrow 15/15、
  test_page_render 64 OK(skipped=4 既有环境项)、test_ingest_scan 14/14。
- 探针 run1 27/27 PASS：A2 1988→163、A3 88→80、I2 56→51，降幅各等于新表
  覆盖次数（1825/8/5），after 全为故意保留码；A2 箭头消费 142 不变；
  I1/I3/C3/A1 四卷非箭头文本新旧逐字相同。
- 快门禁 PASS（6 项全过）；git status 自查禁改区零触、onnx_probe 未 stage。
- 证据：`.system_generated/pua-kingsoft-fix/run1/probe.toml`、
  `.system_generated/pua-kingsoft-recon/report.toml`＋mirror_audit.toml。

## [RELEASE] 2026-11-21

一笔本地提交（瞬态身份 MT-Blaze），不 push。回单
`docs/handoff/receipts/pua-kingsoft.md`。欠账另卡 #PUA-STRUCT：PMExtra 镜像
括号六码、两族括号拆件、分数线/overline、帽子与 PMExtra 向量箭头/箭杆。