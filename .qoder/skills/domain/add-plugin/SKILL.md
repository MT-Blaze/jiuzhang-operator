---
name: add-plugin
description: 在九章算子新增一支插件（沙箱 iframe UI 插件或 headless 工具插件）的标准动线：建目录、写 plugin.toml 契约、装能力、在插件仓登记清单与索引、补测试。当需要新增插件族或复制模板插件起步时使用。
---

# add-plugin：新增一支官方插件

> 原子范围：只负责"把一支新插件做到能被底座发现并在画布跑起来"，不含业务功能实现细节。
> 前提：已读 `docs/PLUGIN_SPEC.md`（契约唯一事实源）与 R01/R02/R03。

## 步骤

1. **起步**：从 `examples/template-plugin/` 复制目录结构（**只复制结构，代码从零手写——铁律一**），目录名 = 反向域名 id，如 `org.jiuzhang.<name>`；插件源码目录在兄弟仓 `E:/jiuzhang/jiuzhang-plugins/src/`（主仓无 `plugins/` 目录）。
2. **写 `plugin.toml`**：必须齐这 14 个必需键（`tools/check_plugin_package.py:28` `REQUIRED_FIELDS`，缺任一即被快门禁打回）：
   `id / name / version / api_version / schema_version / kind / min_host_version / license / author / description / capabilities / permissions / bus / slots`
   - 载体是 TOML：`bus` 为 `[bus]` 节，`entry`/`stage`/`contributes`/`engine` 按模板分节（见 `examples/template-plugin/plugin.toml`）
   - `license` 固定 `"Apache-2.0"`；`version` 与 `min_host_version` 必须是 `x.y.z`
   - **[L0] `[backend]` 与 `backend/` 目录成对出现**：要进程内后端能力就声明
     `[backend] module/factory/api_version` 并把代码放进 `backend/`；纯前端插件不写该表，
     也不得留 `backend/` 目录（`app/core/plugins/registry.py` `_normalize_backend`）
   - 需要 `[engine]` 节 `host_version` 时同步写，与 `min_host_version` 取更严（`app/core/plugins/lifecycle/update.py`）
3. **附 Apache-2.0 `LICENSE` 全文**到插件目录根（`app/core/plugins/registry.py` 缺文件即拒装）。
4. **实现**：`dist/index.html` + `dist/plugin.js`，私有逻辑按 editor 先例分 `core_*.js`（逻辑）/ `ui_*.js`（视图）。
   - 与宿主通信只走 `postMessage` 请求信封（兄弟仓 `org.jiuzhang.editor/dist/core_host.js`）
   - **[L0] 三查必须 0 命中**：`fetch(` / `parent.document` / `localStorage`；私有数据写 `extensions`（反向域名前缀键）
   - 命令面在 `[contributes]` 的 commands 声明，派发由宿主 `static/js/stage.js` → `stage_command.js`
5. **接宿主白名单**（若需要新请求族）：改 `static/js/stage.js` 白名单 + 新建/扩展 `static/js/stage_relay_*.js`，错误码走宿主大写蛇形（见 R02 §2）。这属于底座改动，必须单独在 [PLAN] 里说明理由。
6. **索引归插件仓库**：插件清单与索引由兄弟仓 `E:/jiuzhang/jiuzhang-plugins` 的 `plugins.json` 维护；**底座不随包索引、不内置任何插件条目或官方地址**，不要在本仓写 `plugins.toml` 或同步脚本。
7. **补测试**：`tests/test_<name>_plugin.py`，按 R04 只用 unittest、`.venv` 解释器；起服务的用例设 `JZO_RESTART_DISABLED=1`。
8. **打包**：`.venv/Scripts/python.exe tools/build_plugin.py <插件目录>`（插件目录在兄弟仓 `src/` 下；内部调 `validate_plugin`，不过校验就不产出）。

## 自检

- [ ] `bash scripts/check-plugin-package.sh` 绿（目录名==id、字段齐、`[backend]` 与目录成对、LICENSE 是 Apache-2.0）
- [ ] `bash scripts/check-plugin-boundary.sh` 绿（三查 0、插件 Python 只在 `backend/` 或 `dev/`、backend 不 import app）
- [ ] 新插件在底座画布里真能打开、报错时页签不拖垮宿主（`stage_frame.js` 30s 激活超时）
