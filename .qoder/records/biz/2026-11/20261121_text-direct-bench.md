# 业务记录 · 原文直取五段评测（#TEXT-DIRECT-BENCH）

【状态】 已交付（底座一笔本地提交；push hold，待中央枢纽验收）
【发起日期】 2026-11-21
【需求名】 text-direct-bench
【交付版本】 底座版本号未升（纯评测，零源码改动；回单与业务记录同笔提交）

## [REQ] 2026-11-21

主公新口径待验证：云端 API 全部不可用，公式只走本地座。要求同一套 5 靶卷
（I1/I2/I3/A2/A3）跑原文直取六段 P1–P6，逐题判结构/文字/公式/渲染四层，
并离线模拟「数值+单位整段进公式」的三张表（命中/误包/断行）。
硬约束：只读、零源码改动、隔离目录、不开子会话、不碰生产端口、不上传 MinIO。

## [PLAN]

- P1/P2/P3/P5 直接调产品既有函数，不启动服务；
- P4 只用最便宜的本地公式座（Pix2Text·MFR，P2T），抽样 ≤20 张行内小裁图；
- P6 在证据目录写独立脚本，用守卫正则对 P2/P5 正文前后对照；
- 渲染证据用 Playwright + 产品同款 MathJax（`static/vendor/mathjax`）并排截图；
- 证据落 `.system_generated/text-direct-bench/20261121-text-direct/`，只提交回单与业务记录。

## [IMPL] 2026-11-21

- `bench_core.py`：P1 原始串、P2 清洗、P3 位图检测、P4 P2T 裁图转写、P5 归一，
  逐卷输出 `p1_raw_*.txt / p2_questions_*.json / p3_spans_*.json / p4_formula.json /
  p5_norm_*.json / table_*.csv`。
- `p6_units.py`：单位白名单 16 项、中文单位名排除、题号/年份/分值/页码守卫；
  额外做 8 个反例自检，输出 `p6_units.json / p6_tables.md`。
- `render_evidence.py`：本地 HTTP + Chromium，MathJax 显式 `typesetPromise`，
  5 张并排图 + P6 逐条宽度实测（`p6_overflow.json`）。
- 隔离：`JZO_DATA_DIR/JZO_PLUGINS_DIR` 指证据目录；AI key 与本地令牌清空；
  未起 uvicorn、未碰 65496。

## [VERIFY]

- P1：44,656 字符；PUA 3,677（I1 1228 / I2 56 / I3 175 / A2 2130 / A3 88）。
- P2：115 题；PUA 3,677→162；`missing` 0；选项 183、小问 93。
- P3：85 张全在 I3；2-up 左右栏归属正确（左 x≈147、右 x≈1673）。
- P4：20/20 `ok`，失败 0；抽样 12 张真公式 / 8 张字母或上标碎片。
- P5：115 题全出正文；但本段不含 P4 回填。
- P6：候选 13；真多字符单位 **0**；疑似误包 13（单字母变量同名 12、统计名词 1）；
  溢出 0，最大公式宽 50.8px；8 个反例全部不命中。
- 渲染：I1 一致；I2 基本一致（`\%` 裸反斜杠）；I3 不一致（公式/选项公式全缺）；
  A2 不一致（表格拍平）；A3 不一致（分式/上标丢失）。
- 产物：`.system_generated/text-direct-bench/20261121-text-direct/probe.toml` 等。

## [RELEASE] 2026-11-21

- 提交范围：`docs/handoff/receipts/text-direct-bench.md`、
  `.qoder/records/biz/2026-11/20261121_text-direct-bench.md`；
  证据目录按 `.gitignore:18` 不入库；不 push。

## 结论与下一步

1. **P6 规则在这 5 卷上“零真命中、13 个假阳性”**：单字母 `m/s/g/h/L`
   与数学变量同名是主雷区；建议正式口径加“单字母单位需上下文排除变量”
   或先只包多字符单位。中文单位与题号/年份/分值/页码守卫已验证不误伤。
2. **P3 精度待提**：85 张里混入选项字母、单字符与上标碎片；回填时应按题块内
   相邻文本合并，而不是逐块独立转写。
3. **P5 仍是文字层上限**：I3 的公式与选项公式必须靠 P4 回填；A3 的分式/上标在
   文字层已丢失，回填也只能救被 P3 检出的位图，纯文本公式仍无解。
4. **渲染坑已固化**：MathJax `startup.promise` 不等于首轮排版完成，证据脚本
   显式 `typesetPromise`；后续做渲染证据必须照此办。
