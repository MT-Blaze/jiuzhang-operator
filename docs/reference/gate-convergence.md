# 答案/解析质量门禁收敛清单（阶段 3，2026-12-27）

> 原则：参考项目已有成熟口径的（`output_fidelity` / `fraction_style` / `latex_preflight` /
> `latex_diagnostics` / 答案板块归一拆分）已由阶段 2 直接复用；本表只列九章 `answer_quality` /
> `ownership` / `math_format` 中仍保留的自定义判据，逐条给出保留/收敛理由与回归用例。

| 门禁模块 | 规则 | 处置 | 说明 / 回归 |
| --- | --- | --- | --- |
| `answer_quality._numeric_fragment_lines` | 分数碎片（孤立数字行） | 保留 | 中文 OCR 断行特征，参考项目无对应规则；`test_answer_quality` |
| `answer_quality._bad_fraction` | 分数未闭合 | 保留 | 硬格式错误；`test_stage2_answer_pipeline` |
| `answer_quality._lost_script` | 上下标丢失 | **收敛修正** | 豁免完整 `$...$` 数学段：题干有 `3^{n}` 时 `$3-a$` 不再误判；数学段外裸写 `3-a` 仍拦。`test_stage3_convergence` |
| `answer_quality._noise_reason` | 公式噪声（区间/求和/替换字符等） | 保留 | 中文 OCR 特有噪声；`test_answer_quality` |
| `answer_quality._choice_reason` / `_salvage_choice` | 选择题答案对不上选项、行尾杂质 | 保留 | 与九章题型/选项契约绑定；`test_answer_quality` |
| `answer_quality._number_reason` / `_solution_reason` | 题号错位、解析串题块头 | 保留 | 归属校验一部分；`test_answer_quality` |
| `answer_quality._conclusion_reason` | 选择解析结论与答案不一致 | 保留 | 防解析串题；`test_answer_quality` |
| `answer_quality.repair_text` / `_wrap_unprotected_math` | 按题干字典修对数/上标、裸公式补 `$` | 保留 | 文本命令（`\textbf` 等）已保护，阶段 2 收敛；`test_answer_quality.TextCommandWrapTest` |
| `math_format.math_format_reasons` | `$` 不配对、花括号、`\left/\right`、`√`、斜杠分式 | 保留 | 与参考 `latex_preflight` 互补：预检负责编译前自愈，门禁负责落库前拒收；花括号/`\left/\right` 已按命令扫描修复误报；`test_stage2_answer_pipeline` |
| `ownership.merged_problem` | 题头合并块 / 多组【答案】【解析】 | 保留 | 表格行（HTML/tabular）不当作题头；`test_stage2_answer_pipeline`、`test_stage3_convergence` |
| `question_text.repair_stray_dollars` | 行首漏 `$` 修复 | **收敛修正** | 行内已有完整数学段（如 `∵ AB = BC = $3\sqrt{2}$`）时不再补开头 `$`；HTML/Markdown/tabular 表格行跳过；真正漏开 `$` 仍修。`test_section_head_and_fillin`、`test_stage3_convergence` |
| `mineru_whole` 落池对账 | 答案/解析持久化覆盖率 | **补全** | 新增 `persisted_with_solution` / `persisted_empty_solution` 与 `whole_solution_missing` 失败账（AI 有解析但落池解析为空）；`test_stage3_convergence` |
