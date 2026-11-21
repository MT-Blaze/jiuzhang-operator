# 业务记录 · 本地 VLM 死实例粘性修复（#VLM-STICKY）

【状态】 已交付（底座一笔本地提交，push hold 待中央枢纽收口）
【发起日期】 2026-11-21
【需求名】 vlm-sticky
【交付版本】 底座版本号未升（识别层容错修复，回单与代码同笔提交）

## [REQ] 2026-11-21

背景：llama-server 的 mtmd-500（mmproj/图像块相关）会把实例打成「/health 200 但每次都错」
的死实例；vlm_local 逐题失败只 continue，整批继续复用同一 endpoint，后续题全部粘连失败；
`_chat` 还把 HTTPError 响应体吞掉，真机细节不可见。formula.dispatch 的 vlm_local 单块分支同病。

验收：① 错误 detail 带状态码＋响应体片段，并识别 mtmd-500；② 服务器级失败（mtmd-500 或
连接被拒）停旧→同座起新（新端口＋新令牌）→同题只重试一次，二次失败如实报；③ 批内重起
预算封顶（3 次），超预算剩余题显性失败；formula 单块只重试一次；④ 单测 mock urllib/子进程，
既有判据零改写；⑤ 真机探针（最小座、合成小图、只点杀已知子 PID、≤20 分钟、回环零出网）。
红线：engines/ 零代码改、latex_style_dict 零触、question_contract 零触、data/ 零写、插件仓零改、
禁 `taskkill /F /IM python.exe`、无 lookbehind、单文件 ≤450 行、一笔本地提交禁 push。

## [IMPL] 2026-11-21

- `app/core/ingest/recognize/vlm_local.py`（182→295 行）：
  - `_chat` 对 HTTPError 限长读响应体（2048），detail 带状态码＋片段；新增 `fail_kind`
    （mtmd/http/conn/timeout/network），超时不重起。
  - `is_mtmd_failure(status, body)`：500 且体含 mtmd/image/mmproj/vision；真机非图片 data URL
    实测是 400「Failed to load image or audio file」，故 400 一律不算。
  - 新增 `recognize_image_recovering`：mtmd-500/连接被拒 → `vlm_service.invalidate(seat)` →
    `ensure_ready(seat)` → 同题重试恰好一次；`budget=None` 单块只许 1 次，批内传 `{"left": n}`。
  - `run`：批内预算 3 次；重起成功的新 endpoint 供后续题复用（断粘连）；预算耗尽或重起失败后
    剩余题不再打已死端口，直接显性失败并在 route.note 写明。
- `app/core/ingest/recognize/vlm_service.py`（316→335 行）：新增 `invalidate(seat)`，持锁复用
  `_kill_locked` 杀整棵进程树＋端口复验，座不符拒杀，返回可重起标记。
- `app/core/ingest/recognize/formula.py:248`：vlm_local 单块分支改走 recovering，只重试一次。
- 新增 `tests/test_vlm_sticky.py` 23 例；新增 `tools/vlm_sticky_probe.py` 真机探针。

## [VERIFY] 2026-11-21

- 定向单测：test_vlm_sticky 23/23、test_vlm_local_run 16/16、test_vlm_service 27/27、
  test_formula_route 39/39、test_recognize_router 26/26，合计 131 例全绿（既有判据零改写）。
- 快门禁 PASS（6 项）；audit ERROR 0 · WARN 35（本卡新增 0）。
- 真机探针 4/4：intern 座 PID 7196/端口 3861 基线 1.59s；点杀后端口关闭；同 endpoint 重试触发
  conn→自动重起新端口 3887/PID 15436/新令牌，8.5s 成功；非图片 data URL 只诱出 400（未诱出
  mtmd-500，试测如实记录）；stop 后端口关闭，总耗时 26.76s。
- 证据：`.system_generated/vlm-sticky-fix/20261121-134457-intern/probe.toml`；
  回单 `docs/handoff/receipts/vlm-sticky.md`。
