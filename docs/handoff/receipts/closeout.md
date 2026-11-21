# 机械证据回传单 · #22 收口（重启底座＋六座核验＋全量回归＋两仓 push）

【回执编号】 #22
【回执时间】 2026-11-21 18:39:30+08:00
【实际耗时】 约 13 分（18:26 起；含重启、六座核验、全量回归、快门禁、冻结核对）
【执行结果】 失败（全量回归 3 个模块红，按卡面「仅当 1–5 全绿才 push」未推送）

结论先行：①重启底座绿；②六座本地运行座 `state=ready`；③**全量回归红**（149 模块 2964 用例，
3 模块失败）；④快门禁 PASS 6/6；⑤冻结行数 506/450、`test_file_size_contract` 13/13 OK；
⑥两仓**未推送**。三条红均为本卡开工前既有的基线红（本卡零源码改动，无权修）。

## 【改动清单】

底座仓 `E:\jiuzhang\jiuzhang-operator`：
- 新增：`docs/handoff/receipts/closeout.md` —— 本回单。
- 新增：`.qoder/records/biz/2026-11/20261121_closeout.md` —— 本卡业务记录。
- 修改：无。删除：无。
- 未入库的过程产物：六座原始 JSON 只经 curl 落系统临时目录、关键字段已抄入本单；
  未在仓库内新增第三份文件（`.system_generated/closeout-22/` 临时摘要用后即删）。
- 禁改区自查：LICENSE 未触；AGENTS.md 铁律一二未触；`app/core/question_contract.py`（450 行）
  与 `app/core/content/latex_style_dict.py`（506 行）零触碰；`data/` 零写；`engines/` 只读；
  `test_papers/` 只读；未跑 MinerU 云多批；未出产品网。
- 工作树自查：`git status --short` 仍只有 `?? tools/onnx_probe.py`（他人未跟踪，未 stage/未动）。

插件仓 `E:\jiuzhang\jiuzhang-plugins`：
- 修改：无。`git diff --stat` 为空；`git status --short` 仍只有主公两项未跟踪：
  `?? src/org.jiuzhang.editor/model_prefs.toml`、`?? src/org.jiuzhang.editor/models/`（零触碰）。
- push：未执行（见【未决问题与偏离】①）。

## 【包结构自检】

本次不涉及插件源码改动，不填包结构自检。插件仓仅做只读状态核对：HEAD `3968068`、
ahead=0、工作树仅主公两项未跟踪。

## 【三查结果】

本次零插件源码改动。对未改动的插件仓 `src/org.jiuzhang.editor/` 复核（grep -l 文件数）：

- `fetch(` → 0（`dist/` 下 `*.js`）
- `parent.document` → 0
- `localStorage` → 0
- 请求 id：本次未改任何请求 id，沿用既有契约。

## 【测试与探针】

### 1. 重启底座（start.bat）

- 重启前：端口 65496 LISTENING，PID **3240**；命令行
  `"...\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 65496`；
  `GET /healthz` → 200，`boot_id=255244df3cdd4c7a939984f840d6b46e`。
- 停服：`cmd //c "start.bat --stop"`，exit 0；输出一条 `错误: 没有找到进程 "12608"。`
  （启动器清场扫描的良性提示）。停后 `netstat` 65496 无 LISTENING（仅 TIME_WAIT 客户端套接字），
  curl `/healthz` → 000（无连接）。
- 起服：`cmd //c "start.bat"`，exit 0；轮询 `/healthz` 第 **9** 次返回 200；
  新 PID **10732**（同为本项目 uvicorn 命令行）；`boot_id=f5485cc8cb0842efbf440fda7498c87b`
  （与旧 boot_id 不同，确证新进程）；`data/.current_port` = `65496`。
- 口径说明：卡面写 `/health`，生产侧真实路由是 `/healthz`（`app/api/health.py:15`）；
  `/health` 实测 404，故按 `/healthz` 判 200。

### 2. 六座核验（生产接口原始返回）

接口：`GET http://127.0.0.1:65496/api/models/registry?probe=1`（`app/api/models.py:24`；
只读、无需写令牌），实测 HTTP 200、30649 字节、`ok=true`、`entries=21`。

本卡「六座」按六个**本地运行座**逐条核验（座名取自原始返回 `id`/`name`，未写死）：

| id | name（原始） | state | enabled | 原始 detail / badge 摘要 |
|---|---|---|---|---|
| yolo | YOLO·版面 | **ready** | True | 权重已落地本机，本地版面检测可用。 |
| rapidocr_accurate | RapidOCR·准 | **ready** | True | medium 权重已落地本机（det/rec 校验通过）。 |
| mineru_local | MinerU·本地 | **ready** | False | 已安装（4.2.3），隔离环境体检通过；逐题本地解析已接线。（`enabled=False` 来自主公 `model_prefs.toml` 停用勾选，非未就绪） |
| vlm_qwen | 千问 Qwen2.5-VL（本地） | **ready** | True | 已安装（llama-cpp 0.2.1），权重就绪且显存 6.0G 够 6G 门槛；badge=`已安装·就绪（Vulkan）` |
| vlm_intern | 书生 InternVL3-2B（本地） | **ready** | True | 已安装（llama-cpp 0.2.1），书生座权重就绪；badge=`已安装·就绪（Vulkan）` |
| vlm_minicpm | 面壁 MiniCPM-V-2.6（本地） | **ready** | True | 已安装（llama-cpp 0.2.1），面壁座权重就绪；badge=`已安装·就绪（Vulkan）` |

六座合计：**6/6 `state=ready`**。

全目录 21 条目原样核对：仅 Texify 两条 `degraded`（`combo_texify`、`formula_texify`），
原始 detail＝「权重未安装（约 628MB fp16，国内镜像），点【安装】一键下」；其余 19 条均 `ready`
（PP-FormulaNet·M / ·L / Pix2Text·MFR 三条公式座 `ready`）。
原始附加字段：`auto_seats={"auto_image_seat":"vlm_qwen","auto_text_formula_seat":"formula_pp_l"}`；
`hardware={"vram_gb":6.0,"vram_label":"6.0G","gpu_name":"AMD Radeon RX 5600 XT","vram_source":"registry"}`；
`defaults={"layout":"auto","recognize":"mineru","auto_image_seat":"vlm_qwen","auto_text_formula_seat":"formula_pp_l"}`。

### 3. 全量回归（**红**）

命令：`.venv/Scripts/python.exe tools/run_all_tests.py`，rc=1。原始汇总：

```
模块 149 个，用例 2964 个，失败模块 3 个
失败： test_command_registry, test_ingest_triage, test_note_warn_merge
```

失败模块原始行（单模块复跑均稳定复现）：

```
FAIL: test_command_registry  (tests/test_command_registry.py:554, test_29_versions_and_headless_flags_match_the_manual)
  AssertionError: '2.26.4' != '2.26.3'
  Ran 35 tests in 0.7s / FAILED (failures=1)
  根因：插件仓 plugin.toml 已升 2.26.4（插件 HEAD 3968068 #INGEST-UX-01），底座期望表 :519 仍写 2.26.3。

FAIL: test_ingest_triage  (tests/test_ingest_triage.py:132, test_04_engine_modules_stay_under_four_hundred_lines)
  AssertionError: 402 not less than or equal to 400 : service.py 超过 400 行
  AssertionError: 406 not less than or equal to 400 : route.py 超过 400 行
  Ran 21 tests in 0.6s / FAILED (failures=2)
  实测：app/core/ingest/service.py=402 行、app/core/ingest/route.py=406 行。

FAIL: test_note_warn_merge  (tests/test_note_warn_merge.py:165, test_crlf_lf_same_semantics_verbatim)
  AssertionError: started_at '...18:37:37+08:00' != '...18:37:38+08:00'
  Ran 10 tests in 1.4s / FAILED (failures=1)
  根因：同一 CRLF/LF 语义对照的两次写入跨秒，比较器把真实时间戳差异判为语义不一致（时间敏感用例）。
```

三条红均在本卡开工前的 HEAD `81f1f48` 上复现；本卡零源码改动，未修、未重试刷屏。

### 4. 快门禁

命令：`bash scripts/check-quick-gate.sh`，rc=0。原始结论：

```
体积预警：22 份文件处于 451–550 行区间，须排队拆
check-quick-gate: PASS（6 项全过）
```

### 5. 冻结核对

- `wc -l app/core/content/latex_style_dict.py` → **506**；
  `wc -l app/core/question_contract.py` → **450**。
- `.venv/Scripts/python.exe -m unittest tests.test_file_size_contract` → `Ran 13 tests in 0.418s / OK`（13/13）。

### 6. push 结果

**未推送。** 依据卡面「仅当 1–5 全绿才执行」：步骤 3 全量回归红，故步骤 8 不执行。
两仓 push 前最后核准：底座 `81f1f48`、ahead=14、工作树仅 `?? tools/onnx_probe.py`；
插件仓 `3968068`、ahead=0、工作树仅主公两项未跟踪。

## 【未决问题与偏离】

1. **全量回归 3 模块红 → 未推送（本卡核心偏离）**：卡面预期全绿，实测 3 模块红。三条根因：
   ①底座 `tests/test_command_registry.py:519` 期望 editor 2.26.3，插件已升 2.26.4（跨仓 parity 撕裂）；
   ②`app/core/ingest/service.py`=402 行、`route.py`=406 行，超 `test_ingest_triage` 的 400 行引擎上限；
   ③`test_note_warn_merge` 时间戳跨秒用例不稳定。三项都需改源码/测试，超出本卡「零源码改动」授权，
   留给后续修卡。未用「定向绿」冒充全量绿。
2. **六座口径的采信**：本卡按六个「本地运行座」核验（YOLO 满血 / RapidOCR 准 / MinerU 本地 /
   VLM 千问·书生·面壁），6/6 ready。若按 2026-11-20 安装接线卡的「六座」旧口径
   （yolo / PP-L / P2T-MFR / Texify / 书生 / 面壁），则 Texify 座权重未安装＝`degraded`，
   为既有登记状态，不是本卡引入；全目录 21 条已原样抄录，供复审按任一 calibre 判定。
3. **回执提交信息偏离**：卡面指定 `-m "chore(release): #22 收口——重启底座、六座核验、全量回归、两仓推送"`。
   因实际未推送，按原句提交等于在历史里谎称已推；改为
   `chore(release): #22 收口核验——重启底座、六座核验、全量回归（3 模块红，未推送）`，
   其余（瞬态身份、不写 git config、不 amend、只含两份文档）照卡执行。
4. **`/health` 与 `/healthz`**：卡面写 `/health`，生产真实路由为 `/healthz`；按后者取证。
5. **未验证**：本卡未跑任何真机 UI 探针（卡面未要求）；六座只经生产 HTTP 接口核验，
   未做识别实跑。
