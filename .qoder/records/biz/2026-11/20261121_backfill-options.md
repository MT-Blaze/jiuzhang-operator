# 业务记录 · 选项行公式原位回填（#BACKFILL-OPTIONS）

【状态】 已交付（底座一笔本地提交，push hold 待中央枢纽收口）
【发起日期】 2026-11-21
【需求名】 backfill-options
【交付版本】 底座版本号未升（识别回填层增量，回单与代码同笔提交）

## [REQ] 2026-11-21

背景：#INLINE-BACKFILL（469c88d）已把行内位图公式真识别结果原位回填题干，
但 I3 全量 85 张里 20 处 `line_absent`——`split_options` 把 A/B/C/D 选项行
移入 options，stem 里无此行，backfill_stem 0 命中拒（该卡回单 §9.2 披露欠账）。
本卡把这 20 处里置信够的回填进对应选项的 content。
验收：①合成单测扩 tests.test_inline_backfill（选项命中/跨 stem＋options
多命中拒/串选项拒/前缀变体/开关回退），既有 35 例判据零改；②I3 探针复跑
给分布数字＋≥3 例选项 before/after、错插零、其余待核显性保留；③五卷
ON/OFF 题干＋选项逐字相同；④定向五模块绿＋门禁 PASS；⑤回单＋biz＋一笔
本地提交禁 push。红线：净室只动底座仓本卡面、冻结字典 506 行与契约零触
（只改 options[].content 文本）、data/ 零写、≤450 优先、禁 lookbehind、
开关 OFF 旧行为逐字保留、识别只走本地座禁出网。

## [PLAN/DESIGN] 2026-11-21

- 复用既有纯函数不抄第二份：backfill_stem 扩为统一 `backfill_question`
  （stem＋options＋fills），backfill_stem 变 options=[] 委托包装；
  fill_line/find_gap/归一前后缀闸原样复用。
- 命中闸采「跨 stem＋全部 options 合计恰好 1 行」统一口径（卡面允许的
  等价编排）：两段式「stem 优先再试 options」发现不了锚行同时命中
  stem 与 option 的串位风险，被否。
- 选项标号剥除在**归一前**做（区别于题干剥题号的归一后剥先例）：
  标号可能与强数学串归一进同一个 $...$（A. x=1 → $A.x=1$），归一后剥不回；
  复用 question_parser._OPTION_LINE 单源，缝位平移后重走 fill_line 同闸。
- 边界缝微调（披露）：首公式紧贴标号尾空白时缝跨 \s* 解析边界，
  find_gap 已证图不压标号字 → 平移到内容头；整段落标号里的缝拒且毒化整组。
- 接线：run_combo 取 options → apply 三元组进出 → changed 时写回；
  账本 route["backfill"] 计数自动含选项回填，ledger_stats 文案零改。
- 开关 OFF：inline_pairs 空 → apply 不调 → 旧行为逐字保留。

## [IMPL] 2026-11-21

- 修改 inline_backfill.py（218→272 行）：backfill_question:118、
  _keep_edges:112、backfill_stem:102 委托包装、apply:257 扩 options。
- 修改 formula.py:380,405-406,411-412（444→447 行）：run_combo 三处接线。
- 修改 tests/test_inline_backfill.py（351→501 行）：BackfillQuestionTest 11 例
  ＋RunComboTest 3 例；_run 加可选 options/stem 参数，既有 35 例判据零改。
- 探针 .system_generated/backfill-options-fix/probe.py（gitignore）：
  沿用先例口径，只 mock 持久化与 registry，识别走本地 PP-M。
- 使用 skill 口径：sync-biz-record（本记录）；测试定向逐模块＋快门禁。

## [VERIFY] 2026-11-21

- 定向单测（.venv/Scripts/python.exe -m unittest）：test_inline_backfill
  49/49、test_scan_text 12/12、test_formula_route 39/39、test_ingest_scan
  14/14、test_pending_meta 26/26、test_file_size_contract 13/13 全 OK。
- I3 探针（当次实测）：spans=85 anchored=51 inserted=51（stem=31 与先例
  逐字同＋options=20，20 处 line_absent 全回填）pending=34 band_mismatch=0；
  真识别 2 题 35 块 dispatch ok=28、回填 24 处、8 选项槽 before/after、
  错插 0、ON==backfill_question(OFF 底)、OFF 选项逐字不动、识别净耗时 26.33s。
- 五卷不变量：A2(33 题)/A3(17)/I1(27)/C3(18)/A1(0 空真) 行内位图 0、
  ON/OFF 题干＋选项差异 0。
- 门禁：bash scripts/check-quick-gate.sh → PASS（6 项全过；22 份体积预警
  全是既有文件）。体积：inline_backfill 272 / formula 447 / tests 501
  （451–550 警告区，门禁预警口径不含 tests/，硬拦契约绿，披露见回单 §5.4）。
- 红线自查：LICENSE/铁律一二/契约/冻结字典/data/ 零触（git diff 过滤零命中）；
  未 stage tools/onnx_probe.py；无新增正则、无 lookbehind；出网零（本地 ONNX）。
- 证据：.system_generated/backfill-options-fix/{probe.toml,anchors.md,
  options.md,run.log}；回单 docs/handoff/receipts/backfill-options.md。