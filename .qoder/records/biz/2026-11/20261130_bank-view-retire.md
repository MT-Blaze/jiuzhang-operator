# 业务记录 · 退役题库视图与 AI 前往题库搜索跳转链（#BANK-VIEW-RETIRE）

【状态】 已交付（定向测试与快门禁全绿；push hold）
【发起日期】 2026-11-30
【需求名】 bank-view-retire
【交付版本】 底座版本号未升（只删白名单与前端跳转链，无接口形状变化）；bank-engine 插件 3.2.1 → 3.2.2

## [REQ] 2026-11-30

老师裁定：『AI 前往题库搜索的那个落地页，它不需要啊 所以提供视图这个东西，它是完全不需要存在的和 AI 前往题库那个一起删掉』。

退役范围：

- 底座「题库视图」能力：`bank.view` 能力白名单、`system.bank_query` 事件白名单、
  仅服务视图的两条浏览型兼容命令 `bank.active_list` / `bank.active_stats`；
- AI「前往题库搜索」整条跳转链：`stage.open_bank` 方法、`system.open_bank` 发布白名单、
  宿主侧 `openBank` / `findBankViewTab` / `deliverBankQuery` / `pendingBankQuery` 与
  `stageState.bankViewCall` 缓存。

必须保住：题库引擎、`bank.provider` 能力与切换、`bank.list/stats/get/create/update/delete`、
题篮（含 `basket.active_add`）、数据看板、录题工作台、组卷与讲义。

验收：

1. 全仓生产代码退役符号归零（历史 records 与明确记录退役事实的测试/文档除外）；
2. `bank.provider` 与题库引擎仍可被清单识别，既有题库测试全绿；
3. 定向单测覆盖 test_bank_split、test_plugin_stage_contract、test_dashboard_plugin 及所有实际沾到的模块；
4. `bash scripts/check-quick-gate.sh` PASS；
5. 前端有改动，尽量起底座用浏览器走关键路径；环境无法验证必须明说未验证。

红线：不 push、不 force push、不写 git config；不派子 Agent；只跑定向单测不跑全量；
不出网；两仓分提交；临时身份 MT-Blaze；禁改 LICENSE、docs/AGENTS.md、
`app/core/question_contract.py`、`data/`、`.system_generated/`、editor 的
`model_prefs.toml` / `models/` 与未跟踪 `tools/onnx_probe.py`。

## [PLAN] 2026-11-30

- 直接删除，不做兼容垫片：视图与跳转链没有任何入库数据依赖，删掉后引擎与题篮通道原样可用。
- `bank.active_list` / `bank.active_stats` 判为视图专用：全仓检索确认除白名单、转发分支、
  文档与 provider 回报外无任何调用方，故随视图一起退役；`basket.active_add` 属题篮族
  且不在裁定范围，保留。
- 插件仓只动 provider 回报的 `SHARED_METHODS` 清单（去掉两条浏览命令），引擎主体、
  schema、路由与数据通道零改，随引擎版本升到 3.2.2 并重打 zip。
- 被否方案：把视图改为「仅隐藏入口」——老师要求整块不存在，留代码即留死重。

## [DESIGN] 2026-11-30

- 能力白名单 `app/core/plugins/registry.py::_CAPABILITIES` 去掉 `bank.view`；
  订阅白名单 `_BUS_SUBSCRIBE` 去掉 `system.bank_query`（保留其余四条系统主题）。
- 发布白名单 `static/js/core_bus.js::PUBLISH_ALLOW` 去掉 `system.open_bank`，
  跨端跳转只剩 `system.open_editor` / `system.return_from_editor` / `system.editor_close`。
- 宿主 relay 方法表 `stage_command.js::RELAY_METHODS` / `AI_ONLY_METHODS` 去掉
  `stage.open_bank` 与两条 `bank.active_*`；`stage_relay_agent.js` 删除对应分支。
- `stage_inbound.js` 删除 `findBankViewTab` / `openBank` / `deliverBankQuery` /
  `pendingBankQuery`；`stage_frame.js` 挂载后不再补发检索词；`stage.js` 删除
  `OPEN_BANK_QUERY_MAX`、`bankViewCall` 与 `system.open_bank` 总线监听。
- `stage_relay_bank.js` 的 `bank.stats` / `bank.list` 分支回归单一通道（`base`），
  不按视图态换基址。
- 插件仓 `compat_routes.py::SHARED_METHODS` 去掉 `bank.active_list` / `bank.active_stats`，
  `/api/bank/provider` 回报随之不再列这两条。

## [IMPL] 2026-11-30

底座仓：

- `app/core/plugins/registry.py`：能力与订阅白名单两处删除。
- `static/js/stage.js`、`stage_inbound.js`、`stage_frame.js`、`stage_command.js`、
  `stage_relay_agent.js`、`stage_relay_bank.js`、`core_bus.js`：跳转链与视图分支整体摘除，
  依赖注入表同步收口，无遗留死变量。
- `docs/PLUGIN_SPEC.md`：能力表、总线主题全集、Host API 表、§2.6.1 浏览型插件取题说明、
  §2.10 智能跳转段清理 `bank.view` / `stage.open_bank` / `system.bank_query` /
  `bank.active_*`；`bank.provider` 契约原样保留。
- 测试：`test_bank_split` 把「底座含 bank.view」改为显性缺席；`test_plugin_stage_contract`
  增加退役主题不许再被授权；`test_bank_provider` 增加 provider 回报不含两条浏览命令。

插件仓：

- `src/org.jiuzhang.bank-engine/backend/compat_routes.py`：`SHARED_METHODS` 去两条。
- `src/org.jiuzhang.bank-engine/plugin.toml`：版本 3.2.2。
- `plugins.json`：bank-engine 版本与 changelog（3.2.2 条）。
- `plugins/org.jiuzhang.bank-engine.zip`：重打，包内 3.2.2、无 `__pycache__`、
  无 `bank.active_*` 字面量。

## [VERIFY] 2026-11-30

- 全仓检索：`app/` 与 `static/` 中 `bank.view` / `system.open_bank` / `stage.open_bank` /
  `system.bank_query` / `bank.active_list` / `bank.active_stats` 均归零；
  剩余命中只在 `docs/PROJECT_MEMORY.md`（历史决策流水）、`.qoder/records`（历史记录）与
  「显性记录退役事实」的测试断言里。
- 定向单测（`.venv/Scripts/python.exe -m unittest`，逐模块）：
  - `test_bank_split` ＋ `test_plugin_stage_contract` ＋ `test_dashboard_plugin` ＋
    `test_bank_provider`：64/64 PASS；
  - `test_ai_plugin_boundary` ＋ `test_ai_copilot_contract`：PASS；
  - `test_stage_canvas` ＋ `test_hotplug_stage_priority` ＋ `test_stage_tab_group` ＋
    `test_bank_dashboard` ＋ `test_editor_contract`：239/239 PASS；
  - `test_bank_engine_compat`（真起服务走 HTTP）：9/9 PASS；
  - `test_file_size_contract` ＋ `test_version_consistency`：42/42 PASS。
- 既有红（与本卡无关，未修）：`test_plugin_bus_parity` 因 `org.jiuzhang.bank-console`
  （#SPLIT-03 新插件）未登记期望且其 `dist/index.html` 无本地脚本而 2 失败 1 错；
  `test_command_registry.test_29` 的版本期望表停在 engine 3.0.0 / editor 2.26.4，
  与已提交的 3.2.2 / 2.27.2 不一致（该文件最后提交早于两笔插件升版）。
- 快门禁：`bash scripts/check-quick-gate.sh` PASS（5/5）。
- 真机冒烟（隔离 `JZO_DATA_DIR` / `JZO_PLUGINS_DIR`，装 bank-engine 3.2.2 与 dashboard，
  Playwright Chromium）：已发 7 个前端资产退役符号 NONE；`/api/bank/provider` 回
  `plugin_id=org.jiuzhang.bank-engine`，`shared_methods` 无 `bank.active_*` 且保留
  `bank.get/create/update/delete` 与 `basket.active_add`；工作台加载出画布 iframe 一张。
  浏览器捕获一条未捕获错误 `PLUGIN_TAGLINES is not defined`——来自 `a186200`（#SPLIT-03）
  在 `static/js/ws_sidebar.js:347` 留下的悬空导出（定义已删、引用未删）。该问题已由后续
  #PLUGIN-TAGLINES-FIX 补修，见下节。
- 未 push（两仓均只做本地提交）。

## [IMPL] 2026-11-30 · 补修 #PLUGIN-TAGLINES-FIX

- `static/js/ws_sidebar.js`：删除 `PLUGIN_TAGLINES` 悬空导出。全仓确认该标识只有这一处引用，
  无任何消费方；左栏副标题早已改由插件清单 `description` 提供，不恢复旧文案表。

## [VERIFY] 2026-11-30 · #PLUGIN-TAGLINES-FIX

- `node --check static/js/ws_sidebar.js` 通过；`PLUGIN_TAGLINES` 检索归零。
- 定向单测 `test_stage_canvas`＋`test_hotplug_stage_priority`＋`test_stage_tab_group`＋
  `test_dashboard_plugin`＋`test_bank_split`＋`test_plugin_stage_contract`＋
  `test_bank_provider`：123/123 PASS。
- 快门禁：PASS（5/5）。
- 隔离浏览器冒烟 `tools/dashboard_probe.py bank-view-retire-fix`：`pageErrors=0`；
  左栏成功列出「数据看板」并点开画布页签。28/31 通过；余 3 条是隔离库为空导致
  「最近录入 0 条 / 无题可跳转」，与本次修复无关。
