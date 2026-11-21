# 回传单 · 本地 VLM 死实例粘性修复（#VLM-STICKY）

【回执编号】 #VLM-STICKY-01
【回执时间】 2026-11-21 13:48:00+08:00
【实际耗时】 约 25 分钟（含真机探针 26.76 秒）
【执行结果】 成功

基线：operator `df1c769`（开工实测 ahead 8）；本卡一笔本地提交，提交后 ahead 9，push hold。

## 【改动清单】

- 新增：`tests/test_vlm_sticky.py` ×1 —— 死实例粘性修复单测 23 例（fake urllib/子进程，绝不起真模型）。
- 新增：`tools/vlm_sticky_probe.py` ×1 —— 真机探针（JZO_DATA_DIR 隔离、只点杀已知子 PID、单次等待 ≤180s、总时长 ≤20 分钟）。
- 修改：`app/core/ingest/recognize/vlm_local.py`
  - `:29` 新增 `ERROR_BODY_LIMIT=2048` / `RESTART_BUDGET_PER_RUN=3` / `RESTARTABLE_KINDS`；
  - `:54 is_mtmd_failure` —— 500 且体含 mtmd／image／mmproj／vision 判死实例（400 一律不算，按真机 400 文案钉住）；
  - `:65 _error_body` —— HTTPError 响应体限长 2048 读取，读不到当空串；
  - `:76 _url_error_kind` —— 连接被拒/重置 → `conn`；超时 → `timeout`；其余 → `network`；
  - `:87 is_restartable` —— 仅 `mtmd`/`conn` 触发重起；
  - `:92 _restart_endpoint` —— 懒 import vlm_service，`invalidate(seat)` → `ensure_ready(seat)`；
  - `:105 _chat` —— HTTPError 保留状态码＋响应体片段；新增 `fail_kind`；超时与普通 HTTP 错不标可重起；
  - `:199 recognize_image_recovering` —— 服务器级失败停旧起新后同题恰好重试一次；`budget=None`（公式单块）只许一次，批内共享 `{"left": n}`；
  - `:237 run` —— 批内预算 3 次；重起成功后的新 endpoint 供后续题复用；预算耗尽/重起失败后剩余题直接显性失败并写明原因；超时不重起。
- 修改：`app/core/ingest/recognize/vlm_service.py:156 invalidate(seat)` —— 持锁复用 `_kill_locked`（杀整棵进程树＋端口复验）；座不符拒杀；返回 `stopped/seat/port/port_closed` 供同座重起。模块 docstring 补一行口径。
- 修改：`app/core/ingest/recognize/formula.py:248` —— vlm_local 单块分支改走 `recognize_image_recovering`，单块只重试一次。
- 禁改区自查：
  - `LICENSE` / `AGENTS.md` 铁律一二：未触碰。
  - `app/core/question_contract.py`：未触碰。
  - `app/core/content/latex_style_dict.py`：未触碰（冻结 506 零改）。
  - `engines/`：零代码改动；探针只让 llama-server 自写 `engines/vlm/service.log`（引擎自带日志）。
  - `data/`：零写；探针 `JZO_DATA_DIR` 指向 `.system_generated/vlm-sticky-fix/<tag>/data`。
  - 插件仓：零改。
  - `tools/onnx_probe.py`：未 stage。

## 【包结构自检】

本次不涉及插件（底座识别层修复，插件仓零改）。

## 【三查结果】

- `grep -rF "fetch("` 于本次 5 个改动文件：**0**。
- `grep -rE "parent\.document"`：**0**。
- `grep -rE "localStorage"`：**0**。
- 请求 id：本次不新增插件请求，不涉及 `^[A-Za-z0-9_-]{1,80}$` 校验。

## 【测试与探针】

单测（解释器一律 `.venv/Scripts/python.exe -m unittest tests.<模块>`）：

| 模块 | 结果 |
|---|---|
| `tests.test_vlm_sticky`（新增） | **23/23 OK** |
| `tests.test_vlm_local_run`（既有，判据零改写） | **16/16 OK** |
| `tests.test_vlm_service`（既有，判据零改写） | **27/27 OK** |
| `tests.test_formula_route`（既有，判据零改写） | **39/39 OK** |
| `tests.test_recognize_router`（既有） | **26/26 OK** |

合计定向 131 例全绿。快门禁 `bash scripts/check-quick-gate.sh`：**PASS（6 项全过）**；
`tools/audit_code.py`：ERROR 0 · WARN 35 · INFO 3（本次改动文件新增 WARN 0；35 对文档基线 34
的差 1 来自既有 `tests/test_workspace_restart.py` 绝对路径两例，非本卡引入）。

真机探针：`tools/vlm_sticky_probe.py intern`，判据 **4/4 passed**，产物：
`E:\jiuzhang\jiuzhang-operator\.system_generated\vlm-sticky-fix\20261121-134457-intern\`
（`probe.toml`＋`baseline.png`＋`probe.log`）。逐步实测数字：

1. `ensure_ready("intern")`：权重就绪，12 秒就绪；**PID 7196，端口 3861**，令牌 32 字符。
2. 合成图 240×96「x=1」基线 `recognize_image(kind=formula)`：**ok=True，1.59 秒**，
   LaTeX=`x = 1`（模型自带 ```latex 围栏，公式通道按既有逻辑原样返回）。
3. 外部崩溃模拟：`taskkill /PID 7196 /T /F` 只点杀该 PID，返回 rc=0（连带子进程 4612），
   **端口 3861 复验关闭=True**；未碰 `_PROC` 全局。
4. 同一旧 endpoint 再 `recognize_image_recovering`：首败判定 **conn（连接被拒）** →
   自动停旧起新；**新端口 3887、新 PID 15436、令牌已变、端口已变**，同题重试 **ok=True，8.5 秒**。
5. 诱发真 mtmd-500：向新实例发非图片 data URL，真机返回 **HTTP 400**、
   body=`{"error":{"code":400,"message":"Failed to load image or audio file","type":"invalid_request_error"}}`，
   **未诱出 500**；如实记录，mtmd-500 判定由单测钉住（500+mtmd/image/mmproj/vision 才重起，400 不重起）。
6. `finally stop()`：ok=True，was_running=True，**端口 3887 关闭、`_PROC` 归 0**；
   总耗时 **26.76 秒**，预算剩余 1173.24 秒。

前端改动：无。

## 【未决问题与偏离】

- **欠账**：真机没诱出 mtmd-500（非图片 data URL 只触发 400）。判据按真机实际文案与卡面
  「500＋mtmd/image 相关」口径实现，逻辑以 23 例单测钉住；下次若真机复现 500，先抄文案再校正 marker。
  探针在“扩展判定 marker”之前跑完，但其重起链走的是连接被拒路径，与 marker 无关，结论不受影响。
- **偏离/解释性口径**：
  - 卡面建议「如 invalidate()/restart(seat)」——实现 `invalidate(seat)` 只做停旧并回报，起新交给
    `ensure_ready(seat)`，避免在服务层复制起服逻辑；重起后必须拿新端口＋新令牌，天然满足。
  - 座位未知（endpoint 无 `seat`）时宁可不重起（防误杀异座/风暴），如实返回「座位未知，不自动重起」。
  - 批内预算 3 次耗尽后，剩余题不再打已死 endpoint，直接显性失败并在 route.note 写明原因；
    单块公式路径固定只重试 1 次。
  - 超时（900s 大图）不重起：可能只是慢，且双份 900s 不可接受；如实 `ok=False`。
  - 重起后重试仍失败：如实 `ok=False` 并标注「已重起新实例仍失败（只重试一次）」，不无限重试。
- **未验证**：未跑全量回归（按 AGENTS §7 定向＋门禁口径）；真实 mtmd-500 触发链未在真机复现。
- **收口**：一笔本地提交，禁 push；等中央枢纽验收，不派生新卡。
