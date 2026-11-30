# #54 运行日志后台解析实时进度

- 日期：2026-11-30
- 版本：editor 2.27.6 → 2.27.7（底座版本未升）
- 结论：全绿；push 待用户确认（本记录落笔时尚未 push）。

## 动机

老师在录题工作台拖入 10 题 docx，运行日志只有「已收下…正在后台解析」两行，看不出后台在干什么；「待审 10/10」只是已落池的条数，不是解析进度。需要把后台解析的真实过程逐段播报到运行日志，让老师知道现在走到哪一步。

## 绿（达成项）

- **文字/Word 路径**（`backend/ingest/service.py`）：直取后播报「直取 N 字」，逐题落池播报「落池 i/N」（<20 题逐题报，≥20 每 10% 报一次），收口播「N 题落池，用时 X 秒，失败 M」。主会话复核时 `service.py` 共 442 行（≤450）。
- **扫描/OCR 路径**（`backend/ingest/route.py`）：识别引擎 `on_progress` 接进过程流水，心跳「识别中 i/N，已用 X 秒」；后端节流 `HEARTBEAT_SECONDS = 5.0`（`route.py:81`），同阶段每 5 秒最多一条；combo/mineru/mineru_local/vlm_local 均已接。
- **前端**（`dist/ui_intake.js` / `dist/ui_failure_surface.js`）：`watchRoute` 不再 5 分钟硬停——route 未完成就继续听，连续 10 分钟没有新 seq 才收摊并在报错诊断提示；同一阶段心跳只留最后一条（60 秒刷新窗口），不刷屏；无 progress 的旧批次仍走原 note 播报；不展示操作系统 PID。
- **真卷隔离探针**：用户那份高二开学考 docx（只读、临时 `JZO_DATA_DIR`）实跑序列——开始解析 → 直取 14933 字 → 拆出 10 道 → 原卷页图 16 页 → 落池 1/10…10/10 → 落池完成：10 题落池，用时 0.9 秒，失败 0。CHECK 7 项全 PASS（`progress_sequence.json` 15 条，items=10，failures=0）。
- **行数门禁对齐**：`tests/test_ingest_triage.py` 的行数判据由 400 对齐到底座铁律 ≤450，覆盖 13 个模块全部 ≤450（最大 `service.py` 442、`route.py` 450）。本次唯一门禁改动。
- **新增单测**：`tests/test_ingest_heartbeat.py` 8 例（心跳节流 5 条＋落池步长 2 条＋十题文字卷全序列 1 条），全 OK。
- **定向回归**：64 例 OK，rc=0。
- **全量回归**：单进程 `tools/run_all_tests.py` → 146 模块 / 2847 用例 / 失败模块 0 / 全绿 / rc=0（`full_tests.log`）。
- **快门禁**：`check-quick-gate` PASS（5 项全过，`quick_gate.log`）。
- **版本四处一致 2.27.7**：`src/org.jiuzhang.editor/plugin.toml`、`plugins.json:85`、zip 内 `plugin.toml`、`tests/test_command_registry.py:508`＋`docs/PLUGIN_SPEC.md:1307`。

## 失败

- 无（本次实现与测试全绿）。

## 阻塞

- **push 待用户确认**：#54 两仓均已提交但尚未 push（operator、plugins 各一笔）。本记录落笔时未 push、未 force、未改 git config。

## 欠账（如实记，未达项）

- **前端证据为 node 级逻辑验证，非 Playwright 真宿主 iframe 截图**：`verify_ui_progress.js` 覆盖「200 拍后仍轮询、连续 10 分钟无新 seq 收摊、done 后停轮询、心跳合并与 60 秒刷新、旧式流水逐条播」等逻辑，但未在真浏览器宿主里走一遍像素级路径。

## 附

- 提交（均未 push）：
  - operator `b360096` feat(editor): 2.27.7 运行日志后台解析实时进度（#54）
  - plugins `6994d2f` feat(editor): 2.27.7 运行日志后台解析实时进度（#54）
- 证据哈希：
  - zip `53c4b119bafcc346f34c40efbb9b3fb87942b29cf1dbddc4363b27ffae2a0411`（716724 B，209 条目，顶层仅 `org.jiuzhang.editor/`，无 `__pycache__`/`.pyc`/`.db`/`model_prefs.toml`/`models/`）
- 证据路径（`.system_generated/ingest-progress-log/`）：`probe_ingest_progress.py`、`progress_sequence.json`、`probe_stdout.log`、`verify_ui_progress.js`、`verify_ui_stdout.log`、`quick_gate.log`、`full_tests.log`、`status.txt`（FINAL=GREEN）。
