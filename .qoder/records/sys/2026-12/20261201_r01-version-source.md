# 规则变更：R01 版本源口径收敛（`[engine] host_version` 降为存量兼容）

- 日期: 2026-12-01
- 类型: rule
- 执行者: 执行子会话（中央枢纽 4a0d74c0 下派）
- 等级: L1

## 变更内容

### 一、口径改写

`.qoder/rules/R01-module-build.md` §2 第 2 条（原第 23 行）：

- 旧口径：插件版本「三处取更严」＝`plugin.toml` 顶层 `version` + `min_host_version`
  + `[engine]` 节 `host_version`（并点名兄弟仓 `org.jiuzhang.dashboard/plugin.toml:30`）。
- 新口径：版本取更严＝`plugin.toml` 顶层 `version` + `min_host_version`；`[engine]`
  `host_version` 仅为**存量兼容**（`app/core/plugins/lifecycle/update.py` 仍读，当前
  无插件声明），新插件不得新增。

### 二、事实核对（2026-12-01 实测）

- `dashboard` 插件已随 4.0.0 题库三合一删除，兄弟仓不再存在该目录；旧口径的点名失效。
- `app/core/plugins/lifecycle/update.py:144-162` 仍同时读取 `min_host_version` 与
  `engine.host_version` 取更严——兼容读取保留，未改代码。
- 插件仓 `src/{org.jiuzhang.bank-engine,paper-gen,handout,editor}/plugin.toml`
  grep `host_version` 命中 0，当前确实无插件声明。

## 涉及文件

- 修改：`.qoder/rules/R01-module-build.md`（§2 第 2 条，一行口径改写）
- 关联未改：`app/core/plugins/lifecycle/update.py`（存量兼容读取原样保留）
- 新增：本记录
- 体系资产变更清单：R01-module-build.md 改写 1 处；无资产新增 / 改名 / 删除。

## 验证结果

- 定向单测 `tests.test_dashboard_plugin tests.test_bank_split tests.test_command_registry
  tests.test_dict_inplace tests.test_dock_copy_contract tests.test_plugin_suite`：
  **116/116 OK**（rc=0）。
- 快门禁 `bash scripts/check-quick-gate.sh`：**PASS 5/5**（含版本单源 29 项全绿）。
- 命令契约真机探针 `tools/command_contract_probe.py 4.0.1`：**18/18 PASS**。
- 命名偏离：无（`20261201_r01-version-source.md` 符合 R00 的 `{日期}_{类型}_{主题}.md`）。
