# 业务记录 · 原文直取数学缺字与分数错位（#PDF-MATH-LOSS-01）

【状态】 已交付（A/B 恢复接线并验收；push hold）
【发起日期】 2026-11-22
【需求名】 pdf-math-loss
【交付版本】 底座版本号未升（解析健康检测、切题边界与公式回填链内部改动；录题后端已迁入 editor 插件）

## [REQ] 2026-11-22

真实卷 `E:\15972\Desktop\模拟1.pdf`（只读）文本层可读出普通汉字，但数学字形没有
Unicode 映射：`text_chars=2487`、`missing_chars=458`（15.5%）。旧原文直取把这卷当
“文字卷”，产出 15 道残缺题：Q1 变量消失、Q4 分数被拍平成四行、Q15–19 被并题，
Q5 页脚、Q8/Q11/Q14 节标题混入题干/选项。

目标分两笔：

- A 止血：健康检测识别数学缺字，原文直取不得再把残缺题干当成品；可退回切图识别。
- B 补准：用真实字形坐标找回同行缺字与上下分数簇，走既有公式座回填；切题边界剥离
  页脚/节标题，主问题题号不被 `（1）` 小问截断。

红线：不 push、不写 git config、两笔独立提交、禁改契约/数据/引擎/插件仓/冻结字典/
`tools/onnx_probe.py`；不开子会话或子 Agent、不启底座、不跑 UI、不出网、不跑全量回归。

## [IMPL] 2026-11-22 · A 止血

- `render/pdf.py`：`pdf_text_health` 增加 `missing_lines`、`max_line_missing`、
  `math_loss`；`math_loss_of` 三条同时满足才判真：缺字 ≥20、缺字行 ≥3、占比 ≥5%。
- `route.py`：路由标记带 `math_loss` 与 `missing_lines`；数学缺字卷按无文本层处理，
  原文直取停用并明示原因。
- `service.py`：`math_loss=true` 时自动切图 `text_direct=False`，先落占位壳，
  正文交切图识别填，不落残缺文本。
- 测试：458/15.5% 判真、干净卷判假、19/20 与 4.9%/5.0% 边界、路由回退与占位壳。

## [IMPL] 2026-11-22 · B 补准

- 新增 `recognize/missing_math_images.py`：
  - 同行缺字框按间距合并成 run；
  - 上下行 x 重叠 ≥50%、垂直间距 ≤8pt、簇高 ≤48pt 且至少一个缺字框 → 分数簇；
  - 选项行 `A.–D.` 排除，避免 `C. +` 与下一行 `+` 误配；
  - span 与既有公式 span 同形，携带 `fraction_lines` 目标文本；
  - `replace_fraction` 在归一题干里定位整簇，位置不唯一/找不到返回 `None`。
- `render/regions.py`：`_pdf_text_lines(want_boxes=True)` 记 `missing_boxes`，
  纯缺字行保留坐标；默认模式不产出空行、旧缺字计数与行框不变。
- `formula.discover_spans`：缺字 span 在行内位图之后合并，去重后统一上限 32。
- `formula.run_combo`：单行缺字走 `inline_backfill` 原位插缝；分数簇按整簇替换；
  分数定位失败整题进 `no_coord_indexes` 走整题重认并显性记失败，不猜分数线。
- `inline_backfill.anchor_spans`：遇到纯缺字空行继续找相邻有字行，不提前 break。
- 新增 `intake/boundaries.py`：页脚与节标题整行剥离；主问题题号只认 `1.`/`1、`/
  `第 1 题`，小问 `（1）` 不再冒充题号。
- `intake/text.py`：`_split_numbered` 优先主问题题号成串，整卷只有小问标号才退回
  旧口径；切前剥导航行。
- `route_flags.py`：`route_payload` 从 `route.py` 原样拆出，守 400 行引擎模块门禁。

## [VERIFY] 2026-11-22

- `test_missing_math_images` 19/19；`test_ingest_triage`＋`test_pdf_math_loss` 36/36；
  行内/公式 127/127；`test_page_render` 单独 64/64（skipped=4）；其余沾边 58/58。
- 合并跑 122 例时 3 例 `BatchPageImageTest` 因 Windows 临时 `pending.db` 清理
  `PermissionError`；单跑全绿，属既有夹具时序问题。
- 快门禁 `bash scripts/check-quick-gate.sh`：PASS（6/6）；`formula.py=473`、
  `regions.py=459` 在预警带，新增 `missing_math_images.py=381`、`route.py=394`。
- 只读探针 `.system_generated/pdf-math-loss-01/b_evidence.txt`：
  5 页 19 题、19 道直取文档、页脚/节标题污染 0；单行缺字 194 个、分数簇 4 个、
  行内锚点 151 个；Q4 两簇按期望 LaTeX 替换成功。
- 真模型未跑：Q4 用人工期望 LaTeX，不是模型输出；Q1/Q15/Q19 变量恢复与
  Q9/Q10 分数真伪未验收。

## [RELEASE] 2026-11-22

- A `22cb4e4`、B 以 `git log -1` 为准；均未 push。
- 欠账：真模型回填、无锚点单字待核、Q9/Q10 分数簇真伪；需有模型环境轮次补跑。

## [IMPL] 2026-11-30 · 恢复接线（#33 收口）

背景：#SCAN-ONLY 把 PDF 一律按原卷扫描，`run_combo` 与 B 的 `missing_math_images`
被拔掉；#SPLIT-02 又把后端整体迁入插件，B 代码仍在但成了孤岛。主公点名
“把 33 原文直取做完”，本笔恢复“文本层可用卷原文直取＋缺字/位图公式原位补”
的混合路，纯图/乱码卷仍走整页 OCR。

- `recognize/formula.py`：重新导入 `missing_math_images`；`discover_spans` 合并缺字
  span；新增 `discover_missing_spans`，组合路只取行内位图与缺字，不再把文本层
  读得出的公式送模型重认；`mark_pending` 增加 origin 参数。
- `recognize/combo.py`（新增 179 行）：`run_combo` 逐题裁缺字/位图公式，分数簇整簇
  替换、单行缺字走 `inline_backfill`；座未就绪只标待核；转写失败、定位不唯一、
  缺锚点、写回失败一律进 `unresolved_indexes` 交整题兜底，不落半成品。
- `recognize/router.py`：新增 `fill_text_batch`／`_auto_text`／`_combo_fill`；文字卷
  自动档走公式座（`auto_formula_seat`），纯图卷仍走 `_auto_image` 整题座。
- `route.py`：`scan_route`／`fill_scan_batch` 增加 `text_direct`，文字卷调
  `fill_text_batch`，扫描卷调 `fill_batch`；`auto_split_pages` 注释改为纯图/乱码口径。
- `service.py`：`use_text = has_text_layer and not garbled`，同一值贯穿路由、落池与
  回填；数学缺字卷不再强制占位壳。
- `route_flags.py`：`math_loss` 分两套人话：有文本层＝“正文先直取，缺字按坐标补公式”；
  无文本层＝“原文直取已停用，改走切图识别”。

## [VERIFY] 2026-11-30

- `tests.test_text_direct_combo`（新增）7/7：无公式题不送模型、行内回填、分数簇替换、
  转写失败整题兜底、座未就绪只标待核、`fill_scan_batch` 双路分派。
- `tests.test_pdf_math_loss` 扩到 14 例：文字卷/扫描卷路由、`math_loss` 两套提示。
- 定向合并 159/159 OK；`test_ingest_triage`＋`test_ingest_scan`＋`test_auto_split`
  ＋`test_ingest_routing` 54/54 OK。
- 快门禁 `bash scripts/check-quick-gate.sh`：PASS（5 项全过）；`service.py=400`、
  `route.py=397`、`router.py=276`、`combo.py=179`、`formula.py=314` 均在 450 行内。
- 只读探针 `.system_generated/pdf-math-loss-33/evidence.txt`：5 页 19 题、19 道直取
  文档、页脚/节标题污染 0；缺字/位图 span 198 个（分数簇 4）、行内锚点 151 个；
  Q4 两簇按期望 LaTeX 整簇替换成功。
- **真模型未跑**：本环境无云端 token／本机无可用公式座；Q4 仍是人工期望 LaTeX
  验证焊点，Q1/Q15/Q19 变量恢复与 Q9/Q10 分数簇真伪留作环境欠账。

## [RELEASE] 2026-11-30

- 插件仓本地提交（不 push）；底座测试与记录随同笔本地提交（不 push）。
- 欠账同前：真模型回填、无锚点单字待核、Q9/Q10 分数簇真伪。
