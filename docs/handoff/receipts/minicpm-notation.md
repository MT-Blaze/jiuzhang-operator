# 回传单 · 本地 VLM 输出记号归一（#MINICPM-NOTATION）

【回执编号】 #MINICPM-NOTATION-01
【回执时间】 2026-11-21 14:02:00+08:00
【实际耗时】 约 35 分钟（含真机探针 102.25 秒）
【执行结果】 成功

基线：operator `f9291ac`（开工实测 ahead 9）；本卡一笔本地提交，提交后 ahead 10，push hold。

## 【改动清单】

- 新增：`app/core/content/vlm_notation.py` ×1（258 行）—— 纯函数归一模块：`strip_fences:40`／`unwrap_delimiters:61`／`wrap_bare_math:208`／`normalize_question:221`／`normalize_formula:246`；模块级单开关 `ENABLE_VLM_NOTATION:27`（默认开，关掉回到逐字旧行为）。强数学判定直接复用 `scan_text._is_strong_math`（同 `inline_backfill` 复用私有函数的先例），不抄第二份规则。
- 新增：`tests/test_vlm_notation.py` ×1（231 行，41 例）—— 围栏已闭/未闭/无围栏/语言标签残留、`\( \)` 与 `\[ \]`、裸 run 包裹、已定界不重包、纯数字/中文/选项字母/URL/日期/英文句不动、options 与 solution、answer 不包、开关回退、两通道接线、围栏内 stem 的 `latex` 残留。
- 新增：`tools/vlm_notation_probe.py` ×1（290 行）—— 真机探针：JZO_DATA_DIR 隔离、总时长 ≤20 分钟、单次等待/起服 ≤180s、小合成图、finally stop() 并复验端口关闭；不 taskkill /IM。
- 修改：`app/core/ingest/recognize/vlm_local.py`
  - `:22` 引入 `app.core.content.vlm_notation`；
  - `:192` 公式通道 `recognize_image` 改走 `normalize_formula`（剥围栏＋去外层 `$`/`$$`）；
  - `:197` 题目通道 `_question_json` 成功后改走 `normalize_question`（answer 不包）。
  - `_chat`、`is_mtmd_failure`、`recognize_image_recovering`、`run` 与 #VLM-STICKY 重起逻辑零改。
- 删除：无。
- 禁改区自查：
  - `LICENSE` / `AGENTS.md` 铁律一二：未触碰。
  - `app/core/question_contract.py`：未触碰（契约零改）。
  - `app/core/content/latex_style_dict.py`：未触碰（冻结 506 零改）。
  - `app/core/content/scan_text.py`：零改（只读复用其判定函数）。
  - `engines/`：零代码改；探针只让 llama-server 自写 `engines/vlm/service.log`。
  - `data/`：零写；探针 `JZO_DATA_DIR` 指向 `.system_generated/vlm-notation-fix/<tag>/data`。
  - 插件仓：零改。
  - `tools/onnx_probe.py`：未 stage。

## 【包结构自检】

本次不涉及插件（底座识别层记号归一，插件仓零改）。

## 【三查结果】

- `grep -rF -c "fetch("` 于本次 4 个改动文件：**0**。
- `grep -rF -c "parent.document"`：**0**。
- `grep -rF -c "localStorage"`：**0**。
- 请求 id：本次不新增插件请求，不涉及 `^[A-Za-z0-9_-]{1,80}$` 校验。

## 【测试与探针】

单测（解释器一律 `.venv/Scripts/python.exe -m unittest tests.<模块>`）：

| 模块 | 结果 |
|---|---|
| `tests.test_vlm_notation`（新增） | **41/41 OK** |
| `tests.test_vlm_local_run`（既有，判据零改写） | **16/16 OK** |
| `tests.test_vlm_sticky`（既有，判据零改写） | **23/23 OK** |
| `tests.test_scan_text`（既有） | **18/18 OK** |
| `tests.test_formula_route`（既有） | **39/39 OK** |
| `tests.test_inline_backfill`（既有） | **49/49 OK** |
| `tests.test_vlm_service`（既有） | **27/27 OK** |

合计定向 **213 例全绿**。快门禁 `bash scripts/check-quick-gate.sh`：**PASS（6 项全过）**；
`tools/audit_code.py`：ERROR 0 · WARN 35 · INFO 3（与 #VLM-STICKY 同基线；本卡新增文件 WARN 0）。

真机探针：`tools/vlm_notation_probe.py notation`，判据 **4/4 passed**，产物：
`E:\jiuzhang\jiuzhang-operator\.system_generated\vlm-notation-fix\20261121-135501-notation\`
（`probe.toml`＋`minicpm_question.png`＋`formula.png`＋`probe.log`），总耗时 **102.25 秒**。

### 面壁 MiniCPM-V-2.6（minicpm）

1. 起服：权重就绪，25 秒就绪；**PID 12132，端口 4905**。
2. 题图 `recognize_image(kind=question)`（560×180，微软雅黑）：
   - raw（实录）：`{"type":"fill_blank","stem":"已知 f(x)=x^2+2+1，求 f(1)=","options":[],"answer":"6","solution":"将 x=1 代入 f(x)=x^2+2+1，得到 f(1)=(1)^2+2+1=1+2+1=4+1=6。因此，f(1)=6。"}`；
   - 归一后 stem：`已知 $f(x)=x^2+2+1$，求 $f(1)=$`（`$` 计数 0→4，两段裸平文均被包裹）；
   - 归一后 solution：`将 $x=1$ 代入 $f(x)=x^2+2+1$，得到 $f(1)=(1)^2+2+1=1+2+1=4+1=6$。因此，$f(1)=6$。`；
   - `answer="6"` 未包（如实保留）；
   - **耗时 53.24 秒**。模型把合成图的 `x^2+1` 读成 `x^2+2+1`（OCR 误差），归一链路属**忠实包裹**、不修正内容，如实记录。
3. 公式小图 `recognize_image(kind=formula)`：raw=`x = 1`，**本来就没有代码围栏**，归一后 latex=`x = 1`，`fence_removed=false`（无围栏可剥，如实记录，不夸大成修复）。耗时 7.44 秒。
4. `stop()`：ok=True，**端口 4905 关闭**。

### 书生 InternVL3-2B（intern，本卡硬验收）

1. 起服：权重就绪，8 秒就绪；**PID 7188，端口 4957**。
2. 公式小图 `recognize_image(kind=formula)`：
   - raw（实录）：```` ```latex\nx = 1\n``` ````；
   - 归一后 latex：`x = 1`（**围栏剥离 true，语言标签 latex 不残留**）；
   - **耗时 0.89 秒**。
3. `stop()`：ok=True，**端口 4957 关闭**。

### 收尾

`finally stop()`：ok=True，`active_pid_after=0`、`port_open_after=false`；两组实例端口均复验关闭。

前端改动：无。

## 【未决问题与偏离】

- **欠账**：面壁公式小图本次**未复现代码围栏**（raw 即裸 `x = 1`）；围栏剥离的硬验收由书生座完成，面壁侧只验到“无围栏时不误伤”。若后续面壁真机见围栏，按同一 `normalize_formula` 处理，无需改代码。
- **解释性口径（单源复用）**：`wrap_bare_math` 的“包不包”直接调用 `scan_text._is_strong_math`；另加五道保守护栏，均属“不包就保留、不猜”，不是第二份强数学规则：
  1) 至少含一个字母数字原子（防 `**`、`-` 这类 Markdown/列表符号被包）；
  2) 纯数字（含正负号/小数/百分号）不包；
  3) 日期/时刻形态（`2026-11-21`、`10:30`）不包；
  4) 出现 ≥4 个纯字母英文单词时整段不包（防整句英文被当公式）；
  5) 含反斜杠但花括号不配对（被中文切断的 `\text{甲`）不包。
- **URL 护栏**：run 分段会把 URL 前的空格并进来，故在 run 内遇到 `http(s)://`/`ftp://`/`www.` 起点即截断，整段 URL 原样保留。
- **开关默认值**：按侦查定 **开**（`ENABLE_VLM_NOTATION=True`）。关掉后 `wrap_bare_math` 逐字返回、`normalize_question` 返回原对象、`normalize_formula` 回到旧的 `strip().strip("$").strip()`；有单测钉住。
- **归一去首尾空白**：`_normalize_text` 在链路末尾 `.strip()`，用于清掉围栏剥离后残留的首尾换行；仅边界空白，不改正文。
- **未验证**：未跑全量回归（按 AGENTS §7 定向＋门禁口径）；面壁大图未测（按 #VLM-STICKY RDNA1 大图 hang 经验只做小合成图）；minicpm 公式围栏未真机复现（见欠账）。
- **收口**：一笔本地提交，禁 push；等中央枢纽验收，不派生新卡。
