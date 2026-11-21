# 业务记录 · 私有区字符结构层解码（#PUA-STRUCT）

【状态】 已交付（底座一笔本地提交，push hold 待中央枢纽收口）
【发起日期】 2026-11-21
【需求名】 pua-struct
【交付版本】 底座版本号未升（纯文字直取结构层修复，回单与代码同笔提交）

## [REQ] 2026-11-21

背景：#PUA-KINGSOFT 只把能单码对单字的私用字符进了表，结构件仍原样漏出。
本卡把四卷（I1/A2/A3/I2）剩余 353 次结构码做成独立纯函数层：镜像括号按
文本矩阵 a 判向、帽子/上划线按几何绑基字符、PMExtra 箭头扩族、跨行括号
拆件先 600dpi 侦查再决定。验收：逐码有去向；I1 帽子 13/13、A3/I2 上划线与
镜像/箭头消费到零漏；A2/I3/C3 无码卷 ON/OFF 逐字不变；单测＋定向回归＋
快门禁绿；一笔本地提交、禁 push。

## [IMPL] 2026-11-21

- 新增 `app/core/content/pua_structure.py`（171 行）：一处开关
  `ENABLE_PUA_STRUCTURE`；`decode_mirrors()` 读 `FPDFText_GetMatrix` 的 a 分量，
  F0CB/F0EE→圆括号、F0E4→花括号；`bind_accents()` 复用
  `pua_symbols._base_run`，帽子→`\hat{}`/`\widehat{}`，上划线→`\overline{}`，
  横杆上方 6pt 内有文字则视为分数线不绑；`DEFERRED_CODES` 逐族登记拆件。
- 改 `app/core/content/pua_symbols.py`（360→389 行）：`_arrow_family()` 认
  PMExtra；`_arrow_heads()/_arrow_shafts()` 仅在开关打开时认 F029/F097+F099；
  `page_chars()` 出口接镜像解码；`bind_vector_arrows()` 末尾接重音绑定；
  `_base_run()` 加 `look_ahead` 参数（仅帽子双向，箭头保持只向前）。
  原有几何常量与 MathType/Kingsoft 分支逐字不变。
- 新增 `tests/test_pua_structure.py` 19 例；新增只读真卷探针
  `tools/pua_struct_probe.py`（按卷分表，避免 F0EE 在 I1/A2 是拆件、
  在 A3/I2 是完整括号的族冲突误判）。
- 施工期修两处真问题：①帽子锚点有时先于基字符入流，`_base_run` 只向前找
  导致 I1 仅 3/13 绑上；②上划线“上方有文字”守卫扫了整页同 x 列，把远处
  正文当分子，导致 9/9 上划线全拒。改为仅看横杆上方 6pt 内的紧邻文字后，
  I1 13/13、A3/I2 9/9 全绑。
- 使用 skill 口径：sync-biz-record（本记录）；测试按 run-regression 定向逐模块＋快门禁。

## [VERIFY] 2026-11-21

- 单测六模块全绿：pua_structure 19/19、pua_symbols 27/27、vector_arrow 15/15、
  page_render 64 OK(skipped=4 既有)、ingest_scan 14/14、scan_text 12/12。
- 探针 33/33 PASS：I1 59→46、A2 163→163、A3 80→9、I2 51→9；
  A2 897 行、I3 141 行、C3 112 行 ON/OFF 逐字相同。
- 证据：`.system_generated/pua-struct-fix/run1/probe.toml`＋四卷前后行文本；
  `.system_generated/pua-struct-fix/evidence/evidence.toml`＋45 张 600dpi 拼版。
- 快门禁 PASS（6 项全过）；本卡四文件 171/389/201/173 行，均低于 450。
- 披露：镜像六码实测 100 次（军令 79 不可复现）；F026/F0DC 按几何是
  overline 而非分数线；跨行拆件 227 件暂缓并给几何证据；F0DC 的 t² 输出
  `\overline{t2}` 为字面包裹，未重建上标。
