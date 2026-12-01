# 业务记录 · 插件索引输入框默认填官方地址（#INDEX-DEFAULT）

【状态】 已交付（定向测试、快门禁与真机取证全绿；未 push）
【发起日期】 2026-12-01
【需求名】 index-default
【交付版本】 底座版本号未升（纯前端默认值与文案、注释、文档口径变更，接口形状不变）

## [REQ] 2026-12-01

主公裁决：『插件索引』输入框默认填入官方索引地址，仍允许用户改成自己的地址；
拉取仍必须由用户点击【拉取清单】发起，不自动拉取、不自动换源。

官方默认地址（唯一源）：

`https://gh-proxy.com/https://raw.githubusercontent.com/MT-Blaze/jiuzhang-plugins/main/plugins.json`

已实测：本机裸 raw.githubusercontent 不可达；该 gh-proxy 地址 200、约 0.98s、
应用 `fetch_index` 返回 4 条（bank-engine / paper-gen / handout / editor），index 解析无拒绝。

验收：

1. 两处页面（`/plugins`、`/settings`）输入框加载即预填默认地址，HTML 不含 `value`；
2. 不点击【拉取清单】时页面加载不发 `/api/plugins/index` 请求；
3. 点击后按默认地址只读拉取，条目卡正常渲染、无拒绝条目；
4. 定向单测与快门禁全绿；
5. 只提交底座仓，插件仓无本轮改动；不 push。

红线：不 push、不 force push/rebase/reset --hard/git clean、不写 git config；
按文件 add；不碰生产数据（本次只允许索引缓存写入）；不碰已装插件、LICENSE、
editor 的 `model_prefs.toml` 与 `models/`、未跟踪 `tools/onnx_probe.py`；
不派子 Agent；测试只用 `.venv` 解释器，长跑加 `-u`。

## [IMPL] 2026-12-01

- `static/js/plugins.js`：新增 `DEFAULT_INDEX_URL` 常量（全仓唯一一处地址）；
  初始化时若 `#plIndexUrl` 为空则注入；文件头注释与首屏占位文案改为新口径。
  不自动提交、不自动拉取，【拉取清单】逻辑原样。
- `static/plugins.html`：meta description 与正文小字改为「默认已填官方索引、可替换、
  仍需点击拉取」；输入框不写 `value`。
- `static/settings.html`：meta description 与「在线插件索引」小字同口径；输入框不写 `value`。
- `app/api/plugins.py::read_plugin_index` 与 `app/core/plugins/index/catalog.py` 模块 docstring：
  同步为新口径，行为零改动。
- `tests/test_plugin_index.py::test_05`：保留两处 HTML 无 `value`；新增 `DEFAULT_INDEX_URL`
  唯一性与初始化注入断言；运行时禁词扫描只放行完整官方默认 URL 内部命中，其它镜像仍禁，
  且地址全仓只许出现一次。
- `tests/test_settings_page.py::test_02`：改为默认值由共享脚本 JS 注入、HTML 不含地址；
  `test_03`（加载不自动拉取）保留。
- 文档同步：`docs/AGENTS.md`（§2 出网铁律①、§9.1 L0 第 4 条）、
  `docs/PLUGIN_SPEC.md`（§1.2、§1.3、§1.5）、`.qoder/rules/R01-module-build.md` §2.4、
  `docs/API_REFERENCE.md` 的索引接口行。
- 新增 `.qoder/records/sys/2026-12/20261201_doc_index-default.md` 规则变更记录。

## [VERIFY] 2026-12-01

- 定向单测（`.venv/Scripts/python.exe -u -m unittest tests.test_plugin_index tests.test_settings_page -v`）：
  Ran 37 tests · OK（37/37）。
- 快门禁 `bash scripts/check-quick-gate.sh`：PASS（5 项全过；命名、插件三查、包结构、
  静态红线 ERROR 0、版本单源 29/29）。
- `py_compile`（`app/api/plugins.py`、`catalog.py`）与 `node --check static/js/plugins.js`：通过。
- 真机 Playwright（127.0.0.1:65496，真实实例，只读拉取、未安装任何插件）：
  - `/plugins`：输入框预填默认地址；加载阶段 0 次索引请求；点击【拉取清单】后 1 次 POST、
    渲染 4 张条目卡（九章题库、组卷排版、讲义排版、录题工作台）、0 条拒绝，
    状态行「来自 https://gh-proxy.com · 可用 4 条」；
  - `/settings`：加载阶段预填且 0 次索引请求；切到「在线索引」子页仍 0 次请求。
  - 判定 8/8 PASS，另加设置页子面板可视取证 1/1 PASS。
- 真实数据影响：仅 `data/plugin_index_cache.toml` 被本次成功拉取更新
  （md5 a87c5498… → 8c4b1713…）；另有一次 `data/.local_token` 轮换（写接口契约行为）
  与 uvicorn 日志写入。未产生任何题库/插件安装写入。
- 插件仓 `git status --short`：无本轮改动（仅既有未跟踪 `model_prefs.toml`、`models/`
  与 `__pycache__/`）。
- 证据：`.system_generated/index-default/`（probe.log、probe.py、report.json、
  plugins-before/after.png、settings-load.png、settings-index-panel.png、status.txt）。
- 未 push。
