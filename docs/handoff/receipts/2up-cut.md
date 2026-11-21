【回执编号】 #2UP-CUT
【回执时间】 2026-11-21 11:43:05+08:00
【实际耗时】 约 90 分（含侦查校准、实现、三卷取证、单测与门禁）
【执行结果】 成功

正文：2-up 拼版卷（一页并排两栏）跨栏重叠修复。判出栏缝后左右分栏各自切块，
非 2-up 路径逐字回退旧行为。I3 行内位图归属闭合 85/85，四卷不变量逐字相同。
I2/I1 经主公批准随修（纯函数判定，无文件名特判）。一笔本地提交，push hold 待枢纽验收。

【改动清单】
- 新增：app/core/ingest/render/twoup.py ×1（159 行）—— 2-up 分栏判定与切块纯函数模块：
  detect_two_up（行 x 中心双峰＋中央低覆盖栏缝＋每侧宽行门槛）、split_columns、
  column_regions（左右各自交回 regions._question_regions 走单栏老路）；
  模块级开关 ENABLE_TWO_UP 一处回退。
- 新增：tests/test_twoup.py ×1（110 行，8 例）—— 合成行清单单测：双峰判定、分栏链
  与框宽、单栏不判、横版单栏不判、短行答案页不判、行数不足不判、开关回退、题干不混栏。
- 修改：app/core/ingest/render/regions.py:15 —— 顶部 import twoup（接线一处）。
- 修改：app/core/ingest/render/regions.py:188-194（_question_regions 像素守卫后）——
  开关开启且判出栏缝时交 twoup.column_regions 分栏切块；否则落下方全页宽老路（旧函数体逐字保留）。
  文件 425→433 行（≤450 正常区间）。
- 删除：无。
- 禁改区自查：LICENSE 否；AGENTS.md 铁律一二 否；app/core/question_contract.py 否
  （git status 仅 regions.py 修改＋twoup.py/test_twoup.py 新增）；latex_style_dict.py 否；
  data/ 否（探针隔离 JZO_DATA_DIR=.system_generated/2up-cut-fix/data，test_papers 只读）。

【包结构自检】
本次不涉及插件。

【三查结果】
本次为底座纯逻辑层（render/regions），非插件沙箱代码，fetch(/parent.document/localStorage
三查不适用。请求 id 不涉及。新增代码 grep 自查：无正则 lookbehind（twoup.py 零正则）；
注释只写非显然 WHY（栏缝窗口/宽行门槛/右栏 first_page=False 缘由）。

【测试与探针】
- 单测（解释器 .venv/Scripts/python.exe）：
  · tests.test_twoup 8/8 OK（新增）。
  · tests.test_page_render + tests.test_ingest_scan + tests.test_ingest_triage
    合计 99 tests OK（skipped=4 既有）。
- 门禁：bash scripts/check-quick-gate.sh → PASS（6 项全过）；体积预警 22 份均既有文件，
  新增 twoup.py 159 / test_twoup.py 110 / regions.py 433 均在正常区间。
- 真机探针（隔离 JZO_DATA_DIR，证据落 E:\jiuzhang\jiuzhang-operator\.system_generated\2up-cut-fix\）：
  · verify_detect.py → verify_detect.txt：18 卷扫描，仅 I1(p8-11)/I2(p1,p2)/I3(p1,p2) 触发，
    其余 15 卷全不判（单栏/横版单栏/答案页短行均不误判）。
  · probe_attribution.py I3 → attribution.txt：生产出口 discover(→detect) 与 discover_spans。
    OFF regions=19 detect计数和=153 多重归属图=61 单图最大归属=2；
    ON regions=19 detect计数和=85 去重=85 多重=0 单图最大归属=1；
    discover_spans ON inline_bitmap 85/85 多重=0 crop_warns=[]。
    框几何：题1 w3027→1452.2、题7 h8→392（退化框修复，OFF 归 0 图→ON 归 12 图）、
    题8 x147.3 w3027→x1673.5 w1500.8、题16 w2974.1→1479.4。
  · probe_attribution.py I2 → attribution_i2.txt：19 块题号 [1-19]  intact，框 w3011→1456，
    题7 退化框 h8→92；文字层卷无行内位图（归属闭合平凡 0/0）。
  · probe_attribution.py I1 → attribution_i1.txt + dump_i1_diff.txt：p8-11 答案页修复，
    OFF p8 题16 全宽 w2633 压题15 栏（题15 h8 退化）→ ON 题15 左栏 w1274.2 h666 /
    题16 右栏 x1448.8 w1274.2；p1-7/p12 单栏逐字不变。
  · compare.py → compare.txt：四卷不变量 A2/A3/C3/A1 全页 diff_pages=0
    （KEYS=no,x,y,w,h,text，OFF=ENABLE_TWO_UP=False 重跑 vs ON）。
  · 结构化结论：probe.toml。
- 前端改动：本次无前端改动（纯底座切块几何层），未走浏览器路径。

【未决问题与偏离】
- 偏离①（范围，主公批准）：I2 实测亦真 2-up，批准随 I3 一起修；I1 p8-11 实测真双栏
  答案页，批准也修。不变量卷集由六卷→五卷→四卷（A2/A3/C3/A1）。纯函数判定，无文件名特判。
- 偏离②（卡面口径澄清）：卡面「题干混栏」对 I3 不显现——PDFium 按栏顺序发行（左栏整段
  再右栏），index 切片 content[position:stop] 本就栏内洁净，I3 题干前后逐字相同
  （attribution.txt 文本有变化的题=[]）。真实病灶是图归属（153→85）与全宽框几何
  （题7 h8→392）。I2/I1 个别题文本因词级兜底（_words_region_text）随框几何变化而微调
  （I2 p1 题7、I1 p8 题15/p9 题17/p11 题5），已如实记录，不夸大为「混栏修复」。
- 解释性口径：OFF 去重=92 而非 85 是取整伪影——region.x/y round(,1) 引入约 0.02pt 误差，
  边界拆出重复键＋bbox max(0,) 钳位破坏还原；ON 去重=85 洁净（验收达标）。OFF 有意义
  指标是 153 次归属/61 张多重归属/单图最大 2。page_key 用整数点取整 round(,0)。
- 欠账：无。push hold（军令禁 push，待中央枢纽验收）。
- 未验证：无（卡面四项验收全部实测覆盖）。