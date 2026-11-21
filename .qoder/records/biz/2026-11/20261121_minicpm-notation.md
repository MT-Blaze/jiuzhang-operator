# 业务记录 · 本地 VLM 输出记号归一（#MINICPM-NOTATION）

【状态】 已交付（底座一笔本地提交，push hold 待中央枢纽收口）
【发起日期】 2026-11-21
【需求名】 minicpm-notation
【交付版本】 底座版本号未升（识别输出后处理增量，回单与代码同笔提交）

## [REQ] 2026-11-21

背景：面壁（minicpm）座的题干/解析常把数学写成裸平文（无 `$…$`），下游按
Markdown+LaTeX 契约渲染时公式不成形；书生 intern 座相对正确。#VLM-STICKY 真机
探针又实测书生公式输出自带 ```` ```latex\nx = 1\n``` ```` 围栏，而公式通道只剥
美元符、不剥围栏，围栏会原样进下游。

验收：①独立纯函数归一模块，单开关可整块下架；②强数学判定单源复用 scan_text，
不抄第二份规则，拿不准不包；③题目通道覆盖 stem/solution/options[].content，
answer 不包；公式通道剥围栏＋去外层 `$`/`$$`；④新单测＋既有 16/23 判据零改写；
⑤两座真机探针（面壁题图＋公式、书生公式围栏硬验收）raw vs normalized 实录；
⑥定向模块绿＋快门禁 PASS；⑦回单＋biz＋一笔本地提交禁 push。
红线：不动 vlm_service 起服与重起逻辑、冻结字典 506 与契约零触、engines/ 零改、
data/ 零写、插件仓零改、禁 taskkill /IM、禁正则 lookbehind、单文件 ≤450 行。

## [PLAN/DESIGN] 2026-11-21

- 新模块落 `app/core/content/vlm_notation.py`：属“题目内容纯逻辑层”，与
  scan_text/question_parser 同层；纯函数无 IO，单开关 `ENABLE_VLM_NOTATION:27`。
- 三层链：`strip_fences`（已闭围栏连语言标签剥离、未闭合首围栏只剥标记）→
  `unwrap_delimiters`（`\(…\)`→`$…$`、`\[…\]`→`$$…$$`，已定界段与转义反斜杠跳过）
  → `wrap_bare_math`（逐行扫 run，已定界公式/行内代码/URL 整段跳过）。
- 包不包单源调用 `scan_text._is_strong_math`（inline_backfill 复用私有函数先例）；
  另加五道“不包就保留”的保守护栏：字母数字原子、纯数字、日期时刻、英文单词、
  LaTeX 花括号配对。被否方案：把强数学规则抄一份进新模块（违反单源）。
- URL 护栏：run 分段会把 URL 前空格并进来，故 run 内遇 URL 起点即截断。
- 接线仅两处：`vlm_local.recognize_image` 公式通道与题目通道；`_chat` 与
  `recognize_image_recovering`/`run` 的 #VLM-STICKY 重起逻辑零改。
- 开关默认开：本卡目的即修复；关掉逐字回到旧行为，有单测钉住。

## [IMPL] 2026-11-21

- 新增 `app/core/content/vlm_notation.py`（258 行，开关 :27）。
- 修改 `app/core/ingest/recognize/vlm_local.py:22,192,197`（303 行）：
  import＋公式通道 normalize_formula＋题目通道 normalize_question。
- 新增 `tests/test_vlm_notation.py`（231 行 41 例）。
- 新增 `tools/vlm_notation_probe.py`（290 行）：两座真机、小合成图、隔离数据目录。
- 未改：scan_text.py、vlm_service.py、formula.py、question_contract.py、
  latex_style_dict.py、engines/、data/。
- 使用 skill 口径：sync-biz-record（本记录）；测试按 run-regression 定向逐模块＋快门禁。

## [VERIFY] 2026-11-21

- 定向单测 7 模块 213/213 绿（新模块 41；vlm_local_run 16；vlm_sticky 23；
  scan_text 18；formula_route 39；inline_backfill 49；vlm_service 27）。
- 快门禁 6 项 PASS；audit ERROR 0 · WARN 35 · INFO 3（本卡新增文件 WARN 0）。
- 真机探针 `.system_generated/vlm-notation-fix/20261121-135501-notation/`：
  - 面壁题图 raw 裸平文（`$` 0 个）→ normalized `已知 $f(x)=x^2+2+1$，求 $f(1)=$`
    （`$` 0→4），solution 同链包裹，answer 未包；53.24s；OCR 把 `x^2+1` 读成
    `x^2+2+1`，归一忠实包裹、不修正。
  - 面壁公式小图 raw 无围栏（`x = 1`），无围栏可剥，如实记录；7.44s。
  - 书生公式小图 raw ```` ```latex\nx = 1\n``` ```` → normalized `x = 1`，
    围栏剥离 true（硬验收）；0.89s。
  - 两座 stop 后端口 4905/4957 均关闭，finally 总耗时 102.25s，判据 4/4。
- 三查 fetch(/parent.document/localStorage 均 0。

## [RELEASE] 待中央枢纽验收

- 一笔本地提交（瞬态身份 MT-Blaze），禁 push；基线 f9291ac（ahead 9）→ ahead 10。
- 后续欠账：面壁公式围栏未真机复现（由书生座覆盖）；面壁大图未测（RDNA1 大图 hang
  经验，只做小合成图）。
