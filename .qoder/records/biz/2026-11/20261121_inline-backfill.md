# 业务记录 · 行内位图公式识别结果原位回填（#INLINE-BACKFILL）

【状态】 已交付（底座一笔本地提交，push hold 待中央枢纽收口）
【发起日期】 2026-11-21
【需求名】 inline-backfill
【交付版本】 底座版本号未升（识别回填层增量，回单与代码同笔提交）

## [REQ] 2026-11-21

背景：刀 B（#INLINE-BITMAP-FORMULA-01）已把文字层丢失的行内公式位图认进裁图
清单（I3 唯一 85 张），2UP-CUT（1a38cc1）修好分栏归属；但行内位图 span 无文字
锚，`replace_fragment` 返 None，识别出的 LaTeX 只落「公式待核」旗，题干仍是
「夹角为 ，则」的空洞。本卡把真识别结果按字符缝原位插回题干。
验收：①合成单测（缝插入/同行多缝 x 序/无锚回退/识别失败回退/开关回退/不压字）；
②I3 全量 85 张枚举＋锚点统计，再抽 ≥10 张本地座真识别端到端回填、披露耗时、
3 组前后样张、错插零（line_text 与 span 行带一致断言）、待核显性保留；
③A2/A3/I1/C3/A1 五卷 ON/OFF 题干逐字相同；④定向模块绿＋门禁 PASS；
⑤回单＋biz＋一笔本地提交禁 push。红线：净室只动底座仓本卡面、冻结字典 506 行
与契约零触、data/ 零写、≤450 行优先、禁正则 lookbehind、整块可下架（一处开关）、
识别只走本地座禁出网。

## [PLAN/DESIGN] 2026-11-21

- 锚点纯函数收进独立新文件 `app/core/ingest/recognize/inline_backfill.py`：
  find_gap（行带＋左右最近邻字缝，不压字/歧义/远缝/缝内有字四拒）→
  fill_line（同源 `_line_to_latex` 前后缀一致性把 raw 缝映射到归一行，
  多缝 x 序一次插入不漂移）→ backfill_stem（锚行归一后在 stem 恰好命中 1 行）
  → anchor_spans/apply 编排。置信不足一律留待核，显性不静默。
- 字符盒同源：`regions._pdf_text_lines` 增可选 `want_boxes=True`
  （默认 False 旧调用方逐字不变），记 (文本起,止,左pt,右pt)。
- 接线三处：run_combo dispatch 成功后收 (span,latex) 对调 apply；
  router 把 backfilled/inline_pending 挂 route["backfill"]；
  route.ledger_stats 追加 ok/warn 两行——复用既有账本通道，零新通道。
- 部分回填留 formula_pending 旗＋_surface 失败账；全成功摘旗（旧口径）。
- 被否方案：把归一逻辑抄一份进回填模块——违反单源，改用前后缀一致性校验
  直接引用 scan_text._line_to_latex。

## [IMPL] 2026-11-21

- 新增 inline_backfill.py（218 行，开关 ENABLE_INLINE_BACKFILL:22）。
- 修改 formula.py:24,349-441（414→444 行）：收集对/apply/留旗/计数/失败账。
- 修改 router.py:236-239（+4）、route.py:163-169（+7）：账本汇总。
- 修改 regions.py:79,118-128,167-168（433→446 行）：want_boxes 可选字符盒。
- 修改 inline_formula_images.py:191（+2）：span 增 page_box 真 PDF pt 盒
  （bbox 题块边缘截断致逆换算落错行带，首跑 band_mismatch=2 → 修后 0）。
- 新增 tests/test_inline_backfill.py（351 行 35 例）。
- 探针 .system_generated/inline-backfill-fix/（probe.py/analyze.py，gitignore）：
  生产口径页图＋真 run_combo，只 mock 持久化与 registry，识别走本地 PP-M。
- 使用 skill 口径：sync-biz-record（本记录）；测试按 run-regression 定向逐模块＋快门禁。

## [VERIFY] 2026-11-21

- 单测：test_inline_backfill 35/35；定向 8 模块合计 218 OK（skipped=4 既有）：
  test_inline_formula_images/test_ingest_scan/test_page_render/test_pending_meta/
  test_twoup/test_scan_text/test_formula_route。解释器 .venv/Scripts/python.exe。
- 门禁：check-quick-gate.sh PASS（6 项全过；22 份体积预警全是既有文件）。
- I3 探针（隔离 JZO_DATA_DIR，证据 probe.toml/anchors.md/run.log/reasons.txt）：
  · 全量 85 spans：anchored=51 / inserted=31 / pending=54 / band_mismatch=0；
    拒因 far=15 / no_right=19 / line_absent=20（选项行，卡面只回填题干）。
  · 真识别 4 题 52 块（32 行内＋20 文字层）本地 PP-M：ok=32，识别净 28.52s，
    端到端 29.18s（首题含冷启动）；16 处回填（≥10 达标），misinsert=0，
    每题 ON==backfill(OFF,真latex锚点组) 逐字＋计数相等，OFF 走旧待核路。
  · 样张：p01q03「夹角为 $\frac{\pi}{4}$ ，则」、p01q02 复数 z、p01q01 集合 A∩B。
  · 五卷不变量：A2(33题)/A3(17)/I1(27)/C3(18)/A1(0，纯图卷空真) inline=0、
    ON/OFF diff=0。
- 红线自查：冻结字典/契约零触；data/ 零写；无 lookbehind；改动文件均 ≤450 行；
  识别零出网；tools/onnx_probe.py 与 data/ 不入栈。

## [RELEASE] 2026-11-21

- 基线 1a38cc1（ahead 4）→ 一笔本地提交（代码＋测试＋回单＋biz）→ ahead 5。
- 瞬态身份 -c user.name=MT-Blaze -c user.email=tianxiulaoshi@163.com，不写 git config。
- push hold：不授权，待中央枢纽验收收口。
- 回单：docs/handoff/receipts/inline-backfill.md（含 9 条主动披露偏离）。
- 下架动线：ENABLE_INLINE_BACKFILL=False 一处开关回旧「只落公式待核」；
  整块删文件＋三处接线即净（want_boxes/page_box 为增量可选字段，不碍旧路）。