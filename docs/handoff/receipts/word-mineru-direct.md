# 回传单 · Word 直送 MinerU 整卷（#WORD-MINERU-DIRECT 2.27.12）

【回执编号】 #WORD-MINERU-DIRECT-01
【回执时间】 2026-12-01
【执行结果】 成。识别引擎明确选 MinerU 时，`.docx` 原文件整卷直送云端并拆题落池；
　　　　　　选 `auto` 及其他引擎仍走原 Word 直取、零云端调用；失败一律显性留占位。
　　　　　　验收全程零云端（mock `extract_batch`，未真调），未 push、未升版本、未打 zip、未重启宿主。

【基线】 plugins `2fc547b` / operator `dbb84c7`，两仓 `ahead=0`，与卡面一致。

## 【改动清单】

插件仓（jiuzhang-plugins，提交 `33b4b99`，瞬态身份 MT-Blaze）：

- 新增 `src/org.jiuzhang.editor/backend/ingest/word_mineru.py`（112 行）：Word 直送编排。
  `is_picked(engine)` 以 `recognize_router.plan(engine) == ("mineru",)` 判定；`run_job` 取
  `ai_center.find_mineru()` 绑定 → `mineru_whole.run_word_document` → `build_documents` 拆题
  （含答案区回填）→ `page_render.build_pages` 出仿真相面页图 → 逐题 `save_draft` 落池
  （origin=`ingest.word_mineru`，按页号）→ 再删旧占位。
- 修改 `src/org.jiuzhang.editor/backend/ingest/recognize/mineru_whole.py`（259→289 行）：
  新增 `run_word_document`，原字节以 `.docx` 文件名走既有 `extract_batch`（v4 文件批送）；
  PDF 的 `decide`/`try_whole` 一字未动。
- 修改 `src/org.jiuzhang.editor/backend/ingest/service.py`（441→448 行）：Word 分支前置判断
  `kind == "docx" and word_mineru.is_picked(recognize_engine)`，命中则整体交给编排模块、
  存 route 后 `continue`，不进原直取。
- 修改 `src/org.jiuzhang.editor/catalog.toml`：MinerU 条目 `summary` 补一句「选此项时 Word
  会原文件整卷送云端，按页计额度」；下拉提示单源自该字段，无额外 JS 改动。

底座仓（jiuzhang-operator，本单随该提交入库）：

- 新增 `tests/test_word_mineru_direct.py`（225 行，7 例）：直送一次、文件名与字节一致、
  不走 PDF `decide`；3 题落池且占位被删、选项/答案/route 正确；接口失败 / 零题 / 无绑定
  三种失败保留占位且绝不回退直取；`auto` 下零 `extract_batch` 且直取生效；`is_picked`
  只认 MinerU。
- 新增本回传单。

禁改区自查：`model_prefs.toml`、`models/`、`tools/onnx_probe.py` 未 stage 未改；
PDF 40 页逻辑、PDF 切图、Word 直取、公式图座、答案回填解析器、MinerU 单题批送零触碰；
未改 `plugin.toml` / `plugins.json` / zip / 版本文本。

## 【测试实测】

零云端：测试内 `extract_batch` 全部打桩，未发生任何真实网络调用。

- 新增 `tests/test_word_mineru_direct.py`：Ran 7 tests，OK
- Word 回归：`test_docx_formula` 23 OK / `test_docx_omml` 7 OK / `test_docx_classify` 8 OK
- PDF 整卷及识别回归：`test_mineru_whole` 18 OK / `test_mineru_extract` 10 OK /
  `test_mineru_batch` 20 OK / `test_mineru_auto_batch` 15 OK
- 采集中转站回归：`test_ingest_scan` 16 OK / `test_ingest_failure_surface` 10 OK /
  `test_ingest_heartbeat` 8 OK
- 合计 11 个用例文件 142 例全绿，rc 全 0。

## 【门禁】

`bash scripts/check-quick-gate.sh`：**PASS（5 项全过）**，rc=0。
既有体积预警（22 份 451–550 行，含 `intake/text.py` 516 行）为存量，按卡面只记录不修。

## 【行数】

| 文件 | 行数 | 状态 |
|---|---|---|
| `ingest/service.py` | 448 | 正常（≤450，编排已拆出） |
| `ingest/recognize/mineru_whole.py` | 289 | 正常 |
| `ingest/word_mineru.py` | 112 | 新增，正常 |
| `ingest/intake/text.py` | 516 | 存量红线（451–550 警报），本卡未改、不修 |
| `tests/test_word_mineru_direct.py` | 225 | 正常 |

## 【grep 自查】

- `libreoffice|soffice|docx2pdf|win32com|comtypes|office.*convert`：无命中。
- `pdf.*from.*docx|docx.*to.*pdf`：无命中。
- `.docx` 只经 `mineru_extract.extract_batch` 原文件送件（mineru_whole 149/172 行）。

## 【证据】

`.system_generated/evidence/word-mineru-direct/`：
`unit-new-word-mineru.log`、`unit-regression.log`、`quick-gate.log`、`git-stat.txt`、
`grep.txt`、`linecounts.txt`。

## 【未真调声明】

按卡面默认不跑真机烟测：**未真调** MinerU 云端，未消耗任何额度。

## 【偏离与判断】

1. **触发判定用「选中引擎」而非「过闸后引擎」**：`open_ledger`/`gate_recognize` 可能把
   未就绪引擎重置为 `auto`。若按过闸后的值判定，「选了 MinerU 但没绑定」会被悄悄改走直取，
   违背卡面「失败显性、绝不静默降级」。故以 `recognize_engine` 入参（过闸前）判定：
   选了 MinerU 就交编排，无绑定则 `ledger_failure` 记「MinerU 没有可用的账号」并保留占位。
2. **落池与删占位的先后**：卡面描述「先删原占位、再落新题」。实际实现为**先落新题、再删占位**
   ——否则删掉唯一占位会触发 `_settle_batch`，把批次 `source_backup` 一并删掉，「打回原卷」
   就没了。转序后终态一致：占位不在了、N 道题在池。已在代码注释留因由。
3. `word_mineru.py` 单独成模块是为让 `service.py` 停在 448 行；卡面允许按行数红线拆。

## 【遗留】

- 存量 `intake/text.py` 516 行，按卡面不在本卡修，排队拆。
- 真机烟测待主公另行点头后再跑（1 页最小 `.docx`）。
