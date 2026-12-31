# 录题识别链（org.jiuzhang.editor）参考复用说明

- 日期：2026-12-26（2026-12-27 补充答案/解析回填写回对齐；同日阶段 2 统一云端 OCR 答案层与门禁收敛；阶段 3 入库唯一链/复核证据链/门禁收口与真机验证）
- 参考项目：`JudgePeach/math-question-bank`（AGPL-3.0-only）
- 授权：按 `docs/AGENTS.md` §1 的 2026-12-24 授权例外复用，文件头保留
  「源自 JudgePeach/math-question-bank，AGPL-3.0-only，已修改」声明；许可证全文见
  `jiuzhang-plugins/src/org.jiuzhang.editor/backend/ingest/reference/LICENSE-MathBank-AGPL-3.0.txt`。
- 复用范围：仅 `jiuzhang-plugins/src/org.jiuzhang.editor/backend/ingest/` 下的云端 AI 整卷识别与
  MinerU 整卷回填两条链路；不改参考项目的数据库、真题数据、图片、字体或 `.sty` 模板。

## 一、路径一：云端 AI OCR 整卷（页图 → 页级结构化 items → 跨页合并 → 落待审池）

新主流程不再「逐页视觉 OCR 转写整卷 Markdown → 文本模型按 8 题分块提取 JSON」，改为每次页图
直接送视觉模型输出结构化 `items`，再按 `paper_question_no` 跨页合并并映射到九章题目契约。

| 本仓库文件 | 参考来源 | 本项目的改造 |
| --- | --- | --- |
| `.../ingest/recognize/vision_prompts.py` | `import_prompts.py` 的 `EXAM_SYSTEM`、`DISCIPLINE_RULES`、`_OUTPUT_CONTRACT` | 保留逐字转录、公式不改写、单反斜杠、全角转半角、扫描件断点续抄等纪律层措辞；输出字段改成九章题型/选项数组/bbox 图引用/`continues_next` |
| `.../ingest/recognize/vision_pages.py` | `routes_import_batch.py::_vision_recognize`、`_normalize_items`；`import_batch.py::_stitch_textbook` | 每页原图直接调九章视觉座位；一页返回 `{"items":[...]}`；按题号跨页拼接上下半段；缺题号/空题干/选项不足显式记风险；补跨页选项顺延 |
| `.../ingest/recognize/vision_contract.py` | 参考 `commit_session` 的题型/选项 -> 存储映射思路 | 复用九章 `whole_anchor` 与 `intake` 契约映射，产出 `stem/options/answer/solution/images/source.question_no` 与待审池资产 |
| `.../ingest/recognize/vision_whole.py` | 原页复核、bbox 裁图与 `pending.save_draft` 衔接（本项目既有） | `run()` 主流程改走结构化页级识别；保留 bbox 裁图、原页视觉复核、`route` 字段与对外入口兼容；旧 `transcribe_pages` 仅留给 MinerU 坏页回退 |

## 二、路径二：MinerU 整卷回填（整卷 Markdown 一次拆题 + 参考后处理）

| 本仓库文件 | 参考来源 | 本项目的改造 |
| --- | --- | --- |
| `.../ingest/reference/pdf_prompts.py` | `prompts.py::build_pdf_parse_system_prompt` | 保留整卷拆题、跨页合并、choices/fillin/cases、答案提取或生成、JSON 输出约束；去掉私有教材/元数据缓存，教材大纲改为可选参数 |
| `.../ingest/reference/parsing_pipeline.py` | `parsing_pipeline.py::post_process_pdf_parsed_questions`、`_sanitize_answers`、`_split_source_by_question_no`、`find_source_page_by_overlap` | 去掉 Flask 任务系统/上传目录 glob/数据库依赖，改为纯函数；配图来源由 `image_assets`/`layout`/`page_texts` 传入；适配结果包相对路径与待审池资产 |
| `.../ingest/reference/parsing_structures.py` | `parsing_pipeline.py` 的源段对齐、解析泄漏截断、选项找回/合成、题型纠正、缺项告警；`latex_normalize` 少量必要性判据 | 拆出纯函数模块；模型输出 `\begin{choices}` 先折算 markdown 选项行，再走九章解析链；去掉私有 latex/content_locks 依赖 |
| `.../ingest/reference/figure_common.py` | `figure_repair.py` 的公共常量与辅助 | 按九章单文件 500 行口径拆出；图片判据兼容结果包相对路径 `images/...` |
| `.../ingest/reference/figure_layout.py` | `figure_repair.py::build_figure_layout`、`_page_geometry` | 独立模块；映射允许直接传 `{相对路径: 相对路径}` |
| `.../ingest/reference/figure_geo.py` | `figure_repair.py` 的 GEO 坐标仲裁（窗口对齐/网格标号/搬图/跨题泄漏标号清理） | 从 1154 行原文件拆出；去掉 `image_layouts` 播种；保守边界保留 |
| `.../ingest/reference/figure_repair.py` | `figure_repair.py` 的 R1–R4 文本规则、保守闸门与编排 | 拆出文本规则与编排；配图可识别范围扩展到结果包相对路径 |
| `.../ingest/reference/output_fidelity.py`（2026-12-27） | `output_fidelity.py`（整文件） | 依赖改指共享 SDK；对账与题面自洽检查原样保留，结果写入 `_fidelity_review` 并进告警 |
| `.../ingest/reference/image_references.py`（2026-12-27） | `image_references.py` 的 `iter_question_image_references` / `iter_note_image_references` | 去 DB/上传目录依赖；补充 `<img src>` 扫描与 `reconcile_question_image_paths` 台账补齐 |
| `jzo_plugin_sdk/content/latex_rules.py`（2026-12-27） | `latex_normalize.py` 的算子/非法宏判据 | 只读判据共享到 SDK，供 editor 与 paper-gen 共用 |
| `jzo_plugin_sdk/content/fraction_style.py`（2026-12-27） | `fraction_style.py`（整文件） | 依赖的定界符/环境扫描与 `balanced_group` 内置；接入 `notation.promote_fractions` 与整卷后处理 |
| `jzo_plugin_sdk/content/latex_preflight_core.py` / `latex_preflight_rules.py` / `latex_preflight.py`（2026-12-27） | `latex_preflight.py`（整文件，按 500 行红线拆三文件） | 规则未改；接入 paper-gen `latex_compile.compile_tex` 编译前自愈并把提示并入 warnings |
| `jzo_plugin_sdk/content/latex_diagnostics.py`（2026-12-27） | `latex_diagnostics.py`（整文件） | paper-gen 编译失败时产出结构化本地诊断（`result["diagnostic"]`） |
| `.../ingest/reference/answer_layer.py`（2026-12-27 阶段 2） | `parsing_pipeline.py::_normalize_answer_markdown` / `routes_paper.py` 答案拆分 | 抽出共享纯函数：结构化记录合并 `answer_markdown`（【答案】/【解析】）→ 板块归一 + `output_fidelity` 自检 + `fraction_style` 分式口径 → `split_answer_fields`；MinerU 整卷（`whole_parse`）与云端 AI OCR 结构化 items（`vision_contract`/`vision_whole`）共用 |
| `.../ingest/recognize/vision_contract.py` / `vision_whole.py`（2026-12-27 阶段 2） | 参考合并答案后处理思路 | 视觉 item 的 answer/solution 先合并走 `answer_layer`（含 `_fidelity_review` 告警），再交给 `answer_apply`；保留 `fold_orphan_items`、bbox 裁图落盘与原页复核 |
| `.../ingest/recognize/whole_parse.py` | `routes_paper.py::run_mineru_pdf_parsing_task` / `parse_pdf_with_fast_path`；`parsing_pipeline.py::parse_paper_text_internal`；`content_locks.py` 锁定协议 | 整卷 Markdown 一次送文本模型（temperature=0.2、response_format=json_object、max_tokens=65536、关闭思考）；送模型前 `lock_visible_math` 加公式锁、返回后 `restore_visible_math` 精确还原；合并 `answer_markdown` 先过 `answer_layer`（板块归一/保真/分式规范），再在映射到契约时拆 `answer`/`solution`；答案区短公式锁丢失时整卷中止（部分丢失 abort），模型完全不用锁才回退带告警 |
| `.../ingest/recognize/mineru_whole.py` | `run_mineru_pdf_parsing_task` 主流程 | 保留既有整卷派发/校验/坏页回退/落池与 `route` 字段；AI 主路径改走 `whole_parse.parse_paper_text`；使用 `content_blocks`/`page_texts` 建坐标仲裁与来源页；`ai_backfill.extract` 仅保留为 shadow/兼容兜底，不再是主提取 |
| `.../ingest/recognize/mineru_download.py`、`mineru_blocks.py`、`mineru_stitch.py` | `mineru_client.py::collect_content_blocks` / `collect_page_texts` | 结果包额外保留 `content_blocks`（带 seq）与 `page_texts`，分块拼接时同步偏移页码与图片路径 |
| `app/core/content/math_markdown.py` + `jzo_plugin_sdk/content/math_markdown.py`（2026-12-27 阶段 3） | `math_markdown.py` 的 `normalize_fillin_macro` / `compact_solution_markdown` / `strip_page_markers` / `restore_literal_newlines` / `restore_doubled_control_words` / `_replace_math_operators` | 抽为 SDK 共享纯函数；`editor/ingest/reference/math_markdown.py` 直接复用 `normalize_fillin_macro`（参考默认含中文标点收敛；入库存量链传 `punctuation=False` 保守不改标点） |
| `app/core/content/latex_normalize.py` + `jzo_plugin_sdk/content/latex_normalize.py`（2026-12-27 阶段 3） | `latex_normalize.py::normalize_for_storage` 的入口顺序（不整文件搬运） | 入库唯一链：字面换行/多转义/页标 → `notation_norm`（结构）→ `normalize_fillin_macro`（宏展开）→ `cfrac_norm` → `latex_norm.clean`（别名+指数/overline/分式口径）→ 答案解析压空行；`intake/text.py` 题干/选项/答案/解析统一改走该入口；固定顺序且幂等。`question_text.normalize_latex` 保留为底层整理函数 |
| `.../ingest/reference/pdf_transcript_alignment.py`（2026-12-27 阶段 3） | `parsing_pipeline.py::_overlap_score` / `find_source_page_by_overlap`；`parsing_structures.py::split_source_by_question_no` / `_match_source_segment` | 参考项目无同名独立模块，本模块把两处同源判据收敛为统一证据层：题文↔页/源段对齐（`source_page`、`overlap_score`、`source_segment_found`），供 MinerU/云端视觉/文本整卷共用 |
| `.../ingest/reference/pdf_table_evidence.py`（2026-12-27 阶段 3） | `latex_normalize.py` 的 HTML/管道表格判据；`parsing_pipeline.py` 插图归属口径（表格块不是题图） | 参考项目无同名独立模块，本模块统一识别 HTML/tabular/管道表格并输出证据，同时提供 `is_figure_block` / `partition_layout_blocks` 单源过滤；`parsing_pipeline._assign_images` 改用该判据 |
| `.../ingest/reference/pdf_review_plan.py`（2026-12-27 阶段 3） | `parsing_pipeline.py` 复核告警字段（`review`/`_image_review`/`_fidelity_review`）与 `output_fidelity` 自检口径 | 参考项目无同名独立模块，本模块把散落信号收敛为 `route["review_plan"]`（逐题理由/字段/页号 + 汇总），`whole_parse`、`vision_whole`、文本整卷（`service.py`）三条链路统一写入 |

## 三、未复用 / 未照搬项

- 参考项目的 SQLAlchemy 模型、任务管理、Flask 路由、缓存目录、真题数据、图片、字体与 `.sty` 模板未复用。
- 参考 `parsing_pipeline` 的教材分类对齐、公式锁定存量表未搬运；九章侧教材分类走自身元数据链。
- `output_fidelity` / `fraction_style` / `latex_preflight` / `latex_diagnostics` / `image_references`
  已于 2026-12-27 移植并按九章依赖适配；阶段 3 已把参考 `latex_normalize.normalize_for_storage`
  的**入口与固定顺序**收敛为 `app/core/content/latex_normalize.py`（底层继续复用九章既有
  `notation_norm` / `cfrac_norm` / `latex_style_dict` / `script_norm`，未整文件搬运参考的 1804 行）；
  `math_markdown.normalize_fillin_macro` 已接入。入库前统一走唯一链，`question_text.normalize_latex`
  保留为底层整理函数（避免清洁链二次叠加）。参考项目没有 `pdf_review_plan` /
  `pdf_transcript_alignment` / `pdf_table_evidence` 同名文件，阶段 3 按参考实际函数（见上表）收敛为
  三个九章适配模块，已在文件头标注 AGPL 来源与“参考项目无同名模块”的映射。
- `ai_backfill.py`、`ai_backfill_chunk.py`、`ai_backfill_validate.py` 保留为兼容/兜底与既有单测对象，
  但 MinerU 主流程不再依赖其按 8 题分块提取。Cloud AI 路径的 `ai_backfill.extract` 不再被调用。

## 四、验证与限制（阶段 2 更新 2026-12-27）

- 自动化测试（假模型、临时目录、不出网）：
  `tests.test_vision_whole_structured`、`tests.test_mineru_whole_parse`，以及既有回归
  `tests.test_vision_whole_figures`、`tests.test_mineru_whole`、`tests.test_ai_backfill`、
  `tests.test_split_integrity`。
- **真模型公式锁探针**（`tools/formula_lock_probe.py`，隔离临时工作区、不写真实 data/）：
  模型 deepseek-v4.1-flash-1214，`generate_answers=False`。B-225 首轮 133/133 公式锁按 id 还原
  （0 丢失/重复/改写），补强提示词后复跑一次模型完全未用锁协议，触发「未按公式锁定协议」零消费回退
  （19 题带告警返回，公式未丢失）；B-231 首轮 352/357 按 id 还原，答案区开头 5 个短公式被重写为普通 LaTeX，
  触发「公式定位标记」整卷中止（零落库）；`pdf_prompts.py` 补强答案区短公式必须用 `[[id]]` 后复跑 B-231：
  357/357 按 id 还原、19 题通过。结论：协议遵从随模型采样有波动，整卷零消费回退与部分丢失中止两条保护
  均按设计生效；结果见 `.system_generated/formula_lock_probe_stage2/result.json` 与 `b231_after_prompt.json`。
- 阶段 3 真机端到端（`tools/stage3_ingest_probe.py`，隔离临时工作区，实时联网，密钥只进环境变量）：
  2026-12-27 晚在可用小卷上各跑 1 套：
  - 云端视觉 OCR：B-251（3 页，`2023-2024学年黑龙江省哈尔滨实验中学高二（上）开学数学试卷 - 副本`），
    44.8 秒，19 题全部通过 `answer_layer` 并落临时待审池 19/19；`vision_verify` pass 18、corrected 1；
    `review_plan 19/19 clean`，`transcript_alignment` 19/19 页对齐且 19/19 源段命中，`table_evidence.count=0`；
    结果 `.system_generated/stage3_vision_probe.json`。
  - 真实 PDF/MinerU：B-252（4 页，`2023-2024学年黑龙江省哈尔滨市顺迈高级中学高二（上）开学数学试卷`），
    MinerU 19.5 秒 + 文本模型拆题 19.3 秒，共 38.8 秒；22 题、契约映射并落临时池 22/22；公式锁 61/61 还原
    （`math_lock_attempts=1`，合规率 1.0）；`review_plan` 22 题 1 题需复核（原卷配图缺 1），对齐 22/22 页、
    源段 19/22；结果 `.system_generated/stage3_mineru_probe.json`。
  - 真模型公式锁复测：B-225 133/133 还原、合规率 1.0（首轮即遵守协议，未触发重试）；
    B-231 首轮 5 个答案区短公式未用锁占位 id，触发部分丢失中止（0 题落库），符合设计，结果
    `.system_generated/stage3_formula_lock_probe.json`、`.system_generated/stage3_formula_lock_probe_b231.json`。
  - **未触发真实零消费回退**：本次真模型样本首轮都至少部分/全部消费了锁协议；零消费强制重试 1 次与
    二次仍失败回退、按模型累计合规率由单元测试（假模型首轮忽略锁→第二轮遵守/仍忽略）覆盖。
  - 历史 B-237/B-242/B-247 的旧 PDF 已不在 `data/pending_sources`，真机重跑改用现存的 B-251/B-252；
    历史批次复核证据链改用 `data/pending.db` 只读 `whole_markdown` 重放验证：B-237 19 题/4 表/19 源段命中，
    B-242 19 题/2 表/18 源段命中，B-247 19 题/1 表/19 源段命中。
- 阶段 3 自动化：`tests.test_stage3_convergence` 16/16 通过；入库唯一链对题库 v2 四个字段共 18,850 条
  现存量只读全量重放，新链与旧链输出差异 0（纯读、不改库）；题库 v2 旧链自身已标记的 179 条历史非幂等样本
  仍维持旧链结果，不在本次改写。
- 2026-12-27 新增 `tests.test_stage2_answer_pipeline`（阶段 2：共享答案层、门禁收敛回归、
  `tests/fixtures/answer_pipeline_golden.json` 金样本覆盖 B-222/225/231/232/234/237/239/242）
  与 `tests.test_reference_answer_pipeline`（公式锁/答案板块归一与拆分/保真/分式/预检/诊断/图片对账），
  与既有 `tests.test_mineru_whole_parse`、`tests.test_mineru_whole`、`tests.test_answer_*`、`tests.test_paper_gen_contract` 同跑通过。
  已知遗留：`tests.test_answer_solution_split` 的 7 项前端 dist 断言（标题/CSS/裸图）在本次 Python 改动前即失败，不属于本链路。

- 门禁逐条清单见 `docs/reference/gate-convergence.md`（2026-12-27 阶段 3）。
