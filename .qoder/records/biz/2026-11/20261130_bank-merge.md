# 业务记录 · 题库三合一（撤销 #SPLIT-03）

【状态】 已交付（定向单测、快门禁、全量 2847 用例、隔离真机探针与浏览器取证全绿）
【发起日期】 2026-11-30
【需求名】 bank-merge
【交付版本】 bank-engine 插件 3.2.2 → 4.0.0；底座版本号未升（只改测试、探针与文档）

## [REQ] 2026-11-30

老师裁定：#SPLIT-03（2026-11-23）把题库拆成 `org.jiuzhang.bank-engine`（引擎）、
`org.jiuzhang.bank-console`（字典页）、`org.jiuzhang.dashboard`（数据看板）三支插件，
用户心智里仍是一支题库。本卡把三支合回单支 `org.jiuzhang.bank-engine`，并撤销拆分。

硬约束：

- 合并后的插件 id **必须**仍是 `org.jiuzhang.bank-engine`：物理库文件名写死为
  `org.jiuzhang.bank-engine.v2.db`，改 id 等于让老师题库凭空消失；
- 数据看板成为唯一入口页；字典页经 `contributes.dict_panels` 以 `/bank-console` 进入；
- 不碰 `org.jiuzhang.handout` / `org.jiuzhang.paper-gen` / `org.jiuzhang.editor`；
- 零数据迁移：库文件名、表结构、种子与路由全部原样。

验收：插件仓目录/清单/发行包合一；底座测试、探针、文档同步；定向单测＋快门禁＋
全量回归绿；真机验证只出现一支题库插件且看板/字典/统计可用。

红线：不 push、不 force push、不写 git config；不派子 Agent；不碰生产端口 65496；
不改 LICENSE、docs/AGENTS.md、`app/core/question_contract.py`、`data/`、既有
`.system_generated` 证据、editor 的 `model_prefs.toml` / `models/` 与未跟踪
`tools/onnx_probe.py`；两仓分提交，插件仓临时身份 MT-Blaze；禁 `git add -A/.`。

## [PLAN] 2026-11-30

- 合并方向取「引擎为主体、看板为门面、字典为面板」：引擎继续持有 `bank.provider`
  与全部 Host API，看板前端成为入口 `dist/index.html`，字典前端整体搬入
  `dist/dict/`，服务路由迁入引擎后端。
- 合并后插件必须从 headless 变回**有界面**：看板要占舞台，字典要进右栏；因此
  `plugin.toml` 去掉 `headless` / `show_in_sidebar=false` / 空 `slots`，恢复三槽位、
  入口文件与舞台声明，并声明 `default_view=true` 让开机默认落在看板。
- 废弃 `bank-console` 独立后端：它只有两条静态资源路由，原样迁成引擎路由即可，
  不新增能力、不改 API 形状。
- 被否方案：保留三支插件、只在前端隐藏分立入口——老师要的是整块撤销拆分，
  留三份清单就是留三份安装/卸载/版本口径。

## [DESIGN] 2026-11-30

- 插件 id 与库文件名不动；版本升大版本 4.0.0，明示「合并」而非增量功能。
- 入口：`[entry] frontend = "dist/index.html"`，即原数据看板页；舞台
  `center / embed / 数据看板 / priority 100 / singleton`。
- 字典：`capabilities` 含 `bank.dict`，`[[contributes.dict_panels]]` 指向
  `page_url = "/bank-console"`；右栏 rail 的 `dict.open` 仍由宿主以内嵌 iframe 打开，
  走 `?embedded=1&cat=...`，与拆分前同一条通道。
- 后端：`backend/console_routes.py` 提供 `GET /bank-console`（返回 `dist/dict.html`）
  与 `GET /bank-console/assets/{path}`（带路径穿越防护、媒体类型、no-cache），
  在 `routes.py` 里 `include_router` 挂到引擎既有 APIRouter 上，加载器仍只认单 router。
- 命令面：三条数据命令 `bank.list / bank.search / bank.get` 原样保留；插件不再是
  headless，宿主 `command.execute` 对这三条将改走 iframe 转发而不是回
  `COMMAND_HEADLESS`——语义变化写进 PLUGIN_SPEC，数据面仍以 Host API 为准。
- 体积：搬入的 `linkage_tree.js` 481 行、`plugin.css` 460 行为 451–550 警告区，
  记录不拆；`routes.py` 481 行属冻结台账老文件，台账实测值 469 → 481。

## [IMPL] 2026-11-30

插件仓（`E:\jiuzhang\jiuzhang-plugins`，基线 6994d2f）：

- 新建 `src/org.jiuzhang.bank-engine/dist/`：迁入看板 `index.html` / `plugin.css` /
  `plugin.js` / `rail.js`，迁入字典 `dict.html` 与 `dict/` 全部前端。
- `dist/plugin.js`：`PLUGIN_ID` 与跨端 `from` 改为 `org.jiuzhang.bank-engine`；
  `dist/index.html` 资源版本号改 `?v=4.0.0`。
- 新增 `backend/console_routes.py`（49 行）；`backend/routes.py` 挂载该 router。
- 重写 `plugin.toml`：4.0.0、min_host 1.2.1、kind tool、非 headless、
  slots `["question.card","stage.center","sidebar.right"]`、
  capabilities `["bank.provider","bank.dict","question.render"]`、read/write、
  `default_view=true`、uninstallable=false、三条命令、总线两订两发、字典面板一条。
- 删除 `src/org.jiuzhang.bank-console`、`src/org.jiuzhang.dashboard` 与两支旧 zip。
- 重打 `plugins/org.jiuzhang.bank-engine.zip`（1,021,018 字节 / 250 项，包内 4.0.0，
  无 `__pycache__` / pyc / db / dev / models / model_prefs）。
- `dist/dict/globals.js`：删除悬空的 `STORAGE_KEY` 导出。该常量早已随「全局设置改走
  宿主通道」删除，导出仍引用它，导致整个 `window.DcGlobals` 挂载失败、字典页
  两条未捕获错误且表格空白——属拆分前存量 bug，浏览器取证时发现，随本次合并修复。
- `plugins.json`：engine 4.0.0 / min_host 1.2.1 / 合并描述与 4.0.0 changelog，
  删 console 与 dashboard 两条；`README.md` 目录树三行并一行。
- `tests/test_dict_console.py`：三处 dashboard 路径改指 bank-engine（该测试基线即红，
  本次只修路径不让它因目录缺失而报错，不纳入验收）。

底座仓（`E:\jiuzhang\jiuzhang-operator`，基线 5743960）：

- 测试：`test_bank_api`（非 headless / 槽位 / 入口）、`test_command_registry`
  （版本表与「只保留三条数据命令」）、`test_plugin_bus_parity`（引擎两主题、console 空集）、
  `test_plugin_unplug_matrix`（四插件、默认页用例改引擎）、`test_dashboard_plugin`
  （id/目录/读写权限/四个原生文件扫描）、`test_dict_inplace` 与
  `test_dock_copy_contract`（`engine/dist/dict`、`dist/dict.html`）、
  `test_plugin_console`（样例改 paper-gen、去掉已删目录依赖）、`test_plugin_suite`
  （合并包内容与安装可见性）、`test_bank_split`（边界改写、合成 headless 清单证伪）、
  `test_file_size_contract`（台账 469 → 481）、`test_startup_prefs`（默认页引擎）、
  `test_questions_api`（引擎非 headless、入口以 `/dist/index.html` 结尾）。
- 探针：`tools/dashboard_probe.py`、`startup_probe.py`、`provider_uninstall_probe.py`、
  `norm_dict_table_probe.py`、`tools/suite_probe.py`、`tools/build_plugin.py`
  （合并描述）同步 id/路径/断言。
- 文档：`docs/PLUGIN_SPEC.md`（合并示例、四官方插件、headless 表述、三合一说明）、
  `docs/API_REFERENCE.md`（默认启动目标 `plugin:org.jiuzhang.bank-engine`）。

## [VERIFY] 2026-11-30

- 三查门禁（`bash scripts/check-quick-gate.sh`）：PASS 5/5；插件侧
  `parent.document` / `localStorage` / `fetch(` 命中均 0；体积预警 20 份（451–550 行，
  含搬入的 `linkage_tree.js` 481、`plugin.css` 460）。
- 定向单测：`bank_split + command_registry + dashboard + bus_parity` 71 OK；
  batch2 153 OK；`test_startup_prefs` 44 OK；`test_plugin_unplug_matrix` 3 OK；
  batch3 158 OK；`test_questions_api` 16 OK。合计 445 项全绿。
- 隔离真机探针（临时 `JZO_DATA_DIR` / `JZO_PLUGINS_DIR`、随机端口，不碰 65496）：
  GREEN。`/api/plugins` 只有四支官方插件且题库仅
  `org.jiuzhang.bank-engine`（非 headless、占左栏、入口 `/plugin-assets/.../dist/index.html`、
  三能力齐全）；`/api/startup` 默认与生效目标均 `plugin:org.jiuzhang.bank-engine`；
  `/api/bank/textbooks`、`/bank-console`、插件入口、字典页、
  `/api/bank/dashboard/stats`、`/api/bank/dashboard/heatmap` 六条路径全 200；
  临时目录自动生成 v2 库（5,029,888 字节）。
- 全量回归：`tools/run_all_tests.py` 全量跑（后台，日志
  `.system_generated/bank-merge/full_tests.log`，rc 记 `full_tests.rc`）：
  **146 模块 / 2847 用例 / 失败模块 0 / rc=0 / 全绿**。该轮在 `globals.js` 修复前；
  修复后复跑快门禁与受影响定向模块，见下条。
- 浏览器取证（Playwright Chromium，隔离临时目录与随机端口，日志
  `.system_generated/bank-merge/browser_probe.log`）：**GREEN**，9 项判据全过、零 pageerror。
  工作台默认只开 `plugin:org.jiuzhang.bank-engine` 一个页签（页签文字为插件名
  「九章题库」，宿主既有约定，舞台标题仍在清单里声明为「数据看板」）；底栏
  「数据看板已就绪」；右栏第二个 iframe 挂出四类导航（系统基石/实体维度/教研属性/
  记号标准）；点「系统基石」后画布原地出现
  `/bank-console?embedded=1&cat=foundation&sub=dict_subjects`，学科表渲染 16 行真实数据。
  截图：`browser-01-dashboard.png`、`browser-02-dict.png`。
- 修复后复验：`check-quick-gate.sh` PASS 5/5（三查 0 命中、体积预警 20 份不变）；
  `test_dashboard_plugin + test_dict_inplace + test_dock_copy_contract + test_plugin_suite +
  test_bank_split + test_plugin_console + test_bank_api + test_startup_prefs` 复跑
  194 项全绿；重打 zip 自检 4.0.0 / 250 项 / 无禁用文件 / `STORAGE_KEY` 归零。

## 偏离卡

1. `test_questions_api.py` 不在卡列清单里，但其断言引擎 headless / 不占左栏，合并后
   必红；按最小改动同步为非 headless、占左栏、入口以 `/dist/index.html` 结尾。
2. `test_plugin_console.py` 的样例插件卡改用 `org.jiuzhang.paper-gen`（卡建议 editor）：
   editor 常驻装但结构重，paper-gen 更轻且同样具备独立设置页形状。
3. `tools/suite_probe.py` 不在卡列的四支探针内，但其断言引擎 headless / 不占左栏，
   不同步会在下次探针时误报；按同一口径改为「启用、带看板入口且占左栏」。
4. `tools/command_contract_probe.py`（检查 05/11 断言引擎 headless 与
   `COMMAND_HEADLESS`）与 `.qoder/rules/R01-module-build.md`（仍提 dashboard `[engine]`）
   已知过期，均不在本卡范围，未改，留待后续。

## [VERIFY] 2026-12-01 · 4.0.1 三条数据命令补 command.execute

本小节对应 `debt-20261201` 卡：只补插件侧 command.execute 处理器、升 4.0.1、重打 zip，
并把底座侧过期探针/R01/测试/文档对齐；路由、库结构与数据路径零改。

- 插件仓（HEAD 1c1fdd8）：`dist/plugin.js` 新增 command.execute 分支，
  `bank_stats`（bank.stats）/`bank_search`（bank.list，query≤100、grade/difficulty/type
  白名单、limit→page_size 1–20 缺省 5、page=1、items 瘦身为 id/type/difficulty/stem≤120）/
  `bank_topics`（bank.topics，parent_id≤64、search→q≤60）三条真回执，未知命令回
  `UNSUPPORTED_COMMAND`、后端失败回 `INTERNAL_ERROR`；分支不依赖 DOM 与激活态。
  `plugin.js` 实测 503 行（wc -l），处 451–550 报警区，本次只记录不拆。
  版本 4.0.1（plugin.toml / index.html 三处 ?v= / plugins.json 一致）；
  `backend/bank_engine/__init__.py` 头注释 35 表→46 表。
- 重打发行包 `plugins/org.jiuzhang.bank-engine.zip`：1,021,791 字节 / 250 项 /
  包内 4.0.1 / 无 `__pycache__`·pyc·db·models·model_prefs；sha256
  `bc45efd488a4ca12858c1225f157403c8ae3a424c8560a65488a032371f46132`。
- 底座仓（HEAD 3a4387d）：`tools/command_contract_probe.py` 文档与 01/02 文案改
  「四个官方插件 / 12 条命令」，check05 改断言有界面（headless False、占左栏、
  三槽位、入口 `/dist/index.html`、三命令），check11 改真执行三条数据命令并校验
  返回形状，新增 `TOPICS_CMD`；`.qoder/rules/R01-module-build.md` §2.2 第 2 条改为
  「plugin.toml 顶层 version + min_host_version，`[engine]` host_version 仅存量兼容」；
  `docs/PLUGIN_SPEC.md` 表行与概述改 4.0.1 并注明补齐 command.execute 真执行；
  `tests/test_bank_split.py` 真实清单版本改 4.0.1；`tests/test_dashboard_plugin.py`
  新增 command.execute 静态护栏。
- 定向单测：`dashboard_plugin + bank_split + command_registry + dict_inplace +
  dock_copy_contract + plugin_suite` **116/116 OK**（rc=0）。
- 快门禁 `bash scripts/check-quick-gate.sh`：**PASS 5/5**；静态红线 ERROR 0 /
  WARN 15 / INFO 3；体积预警 21 份（含 `bank-engine/dist/plugin.js=503`）。
- 真机探针 `.venv/Scripts/python.exe tools/command_contract_probe.py 4.0.1`：
  **18/18 PASS**（00–17 共 18 条判据，卡面写 17/17 系少算一条）；
  check11 实测 `stats_total=0 / search_n=0 / topics_n=1`，三条均无
  `COMMAND_HEADLESS`；产物 `.system_generated/command_contract_probe/4.0.1/probe.toml`。
  本轮证据目录 `.system_generated/bank-merge/debt-20261201/`。
- 未决：`bank_topics` 的 `parent_id` 在插件清单/命令 schema 中标 ≤64，但宿主 relay
  `textValue(..., 20)` 与后端 `Query(max_length=20)` 仍按 20 截断；空 `parent_id`
  路径（探针覆盖）正常，非空长 id 的 64↔20 口径差未在本卡修，留作残债。
