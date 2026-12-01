# 业务记录 · 灌库失败可诊断性三件事（editor 2.27.8）

【状态】 已交付（定向单测、快门禁、B-001 离线回放全绿；未 push）
【发起日期】 2026-12-01
【需求名】 ingest-diagnosability
【交付版本】 editor 2.27.8（plugins.json / plugin.toml / zip 内三处一致）
【现场】 生产批次 B-001（只读）：7 页切 17 题；P5 回跳、P6/P7 无链被记 error，
批次徽标「2 份未自动切出」；MinerU 17 题仅 4 题回填，逐题原因被后一条覆盖。

## [REQ] 2026-12-01

1. 答案/解析页不再冒充「切题失败」：回跳页及其后续无链页记 info，回跳前的无链页仍 error，
   密度门禁仍 error；
2. MinerU 逐题失败留痕：接口失败/返回无题/回填失败三类计数，循环结束写一条批次级聚合账，
   同 step 更新而非重复追加；
3. 漏题提示：存活题号 1..max 内缺号（≤3 个、max≤30）时写一条 warn，点名缺哪几题；
4. 前端徽标只把 severity=error 且 file 非空计入「N 份」，纯批次级 error 显示「识别未完成」，
   失败清单仍列 info/warn 并标「已跳过」「提醒」；
5. 版本、包与索引同步到 2.27.8。

## [PLAN] 2026-12-01

- `guards.py`：回跳 → info；`past_backward` 之后的无链页 → info；之前仍 error；
  链处理完用存活 regions 算缺号写 warn。regions 清空与密度门禁逻辑不动。
- `route.py::ledger_failure`：新增 `severity` 参数（默认 error，向后兼容），条目带 severity，
  progress 用对应 level。
- `mineru.py`：逐题收集三类失败 + 逐行 detail，结束写 `识别·MinerU` 批次级聚合账。
- `ui_failure_surface.js`：severity 归一（老条目缺省 error）、徽标/页徽标只数 error、
  file 为空不计份、清单标注。
- 测试：`tests/test_a2_image_ingest.py` 扩展链门禁分级与缺号；新增
  `tests/test_editor_ingest_diagnostics.py` 覆盖 MinerU 聚合与 JS 静态契约。

## [IMPL] 2026-12-01

- `backend/ingest/recognize/guards.py`：新增 `past_backward` 与 `_report_missing`；
  回跳原因改为「疑似答案/解析页，已跳过自动切题」；缺号 warn 走 `自动切题·漏题`。
- `backend/ingest/route.py`：`ledger_failure(..., severity="error")`；info/warn 进度行用
  「提示：」而非「失败：」。
- `backend/ingest/recognize/mineru.py`：`outcome_by_index` 逐题判三类失败；聚合账
  reason=「MinerU X/N 题没回填（接口失败 a、返回无题 b、回填失败 c）」，
  detail 逐行「第N题（P页第Q题）：原因」，超 4000 字截断写「等」；`_record_aggregate`
  按 step 更新。
- `dist/ui_failure_surface.js`：`severityOf/isError/severityTag`；`fileCount` 跳过空 file；
  批次徽标按 error 过滤，count=0 且存在 error 时文案「识别未完成」；页徽标只数 error；
  reportRoute 只补播 error 失败（info/warn 由 progress 行单源播报）。
- `plugin.toml` 2.27.8；`plugins.json` version 与 changelog 顶部；
  重打 `plugins/org.jiuzhang.editor.zip`。
- `tests/test_a2_image_ingest.py`：test_09 断言改为 info + 无 error 进度；
  新增 test_21/22/23（回跳前无链仍 error、回跳后续页 info、缺号单条 warn）。
- `tests/test_editor_ingest_diagnostics.py`（新）：MinerU 三类失败聚合成一条、
  detail 逐题正确、同 step 不重复；JS 静态契约。

## [VERIFY] 2026-12-01（当次实测）

- 定向单测（`.venv/Scripts/python.exe`）：
  - `tests.test_a2_image_ingest` → Ran 23 / OK；
  - `tests.test_editor_ingest_diagnostics` → Ran 4 / OK。
- 快门禁 `bash scripts/check-quick-gate.sh` → PASS（5 项全过）；audit ERROR 0。
- 体积：`route.py` 450→457 行（进入 451–550 预警区，须排队拆，未硬拦）。
- B-001 离线回放（只读，mode=ro）：P5/P6/P7 均 info、缺号 warn 点名「第 7、18 题」、
  存活 regions 17 不变、progress 无 error；生产库 sha256 前后一致
  `9288fdf4…4e53f`。存储 page_assets 是守卫后快照，P5 已清空，回放按 route_json
  记录的失败成因重建 P5（题号 12）与 P6/P7 行数（50/59），口径已写进结果 json。
- zip 自检：条目 209、顶层 `org.jiuzhang.editor`、版本 2.27.8、无
  `__pycache__/.pyc/.db/.env/model_prefs.toml/models`；
  sha256 `f07e74c30a43bce1daef8ecf0602bb1b4cf4c790de9645977063818e28c14e01`。
- `node --check ui_failure_surface.js` 通过（未起浏览器真人路径，本次未改 DOM 结构）。

## 边界与欠账

- 解析页判定是启发式：只认「题号回跳」及其后续无链页；回跳前无链页仍 error。
- 缺号提示只覆盖 1..max、缺失 ≤3、max≤30，避免把非常规编号卷误报。
- MinerU 真实逐题原因只做合成验证，未调云端；下批真跑再观察聚合账内容。
- 卡内提到 `dist/index.html` 的 `?v=` 需改 2.27.8：实测该文件无任何 `?v=` 令牌，
  未新增版本查询串（避免扩大改动面）。
