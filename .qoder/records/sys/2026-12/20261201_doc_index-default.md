# 规则变更：插件索引输入框默认填官方地址（出网铁律①反转）

- 日期: 2026-12-01
- 类型: doc
- 执行者: 执行子会话（中央枢纽 4a0d74c0 下派）
- 等级: L1

## 变更内容

### 一、主公裁决（2026-12-01）

「插件索引」输入框默认填入官方索引地址，用户仍可改成自己的地址；
拉取仍必须由用户点击【拉取清单】发起，不自动拉取、不自动换源。
本裁决反转 2026-10-23 出网铁律①中「输入框默认留空、底座不预填」的旧口径，
出网必须由界面当场点击发起这一总原则不变。

### 二、官方默认地址唯一源

`https://gh-proxy.com/https://raw.githubusercontent.com/MT-Blaze/jiuzhang-plugins/main/plugins.json`

- 只写在 `static/js/plugins.js` 的 `DEFAULT_INDEX_URL` 常量一处；
- 页面初始化时若 `#plIndexUrl` 为空则经 JS 注入，HTML 不写 `value`；
- 本机实测该地址 200、应用 `fetch_index` 返回 4 条（bank-engine/paper-gen/handout/editor），
  index 解析无拒绝。

### 三、同步修改的规则与文档

| 文件 | 位置 | 新口径 |
|---|---|---|
| `docs/AGENTS.md` | §2 出网铁律① | 输入框默认填官方索引（唯一源 `DEFAULT_INDEX_URL`、JS 注入），用户可改；点【拉取清单】才发只读 GET，不自动换源 |
| `docs/AGENTS.md` | §9.1 L0 第 4 条 | 官方索引地址只许作为输入框默认值出现在 `DEFAULT_INDEX_URL` 一处，不得内置镜像或插件 zip 地址 |
| `docs/PLUGIN_SPEC.md` | §1.2 防跑路条 | 唯一例外指向 §1.3 的索引默认值 |
| `docs/PLUGIN_SPEC.md` | §1.3 标题与正文 | 默认官方索引、用户可改；默认值由 JS 注入、HTML 不写死 |
| `docs/PLUGIN_SPEC.md` | §1.5 出网时机 | 「只访问输入框里的那一个地址」 |
| `.qoder/rules/R01-module-build.md` | §2.4 | 同上，注明 2026-12-01 主公裁决 |
| `docs/API_REFERENCE.md` | `POST /api/plugins/index` 行 | 输入框默认填官方索引、用户可改，底座不自动拉取、不换源 |

### 四、测试反转

- `tests/test_plugin_index.py::test_05`：保留两处 HTML 输入框无 `value`；
  新增 `DEFAULT_INDEX_URL` 唯一性与初始化注入断言；运行时禁词扫描只放行完整官方默认 URL
  内部命中，`ghfast` / `jsdelivr` / 其它 `MT-Blaze` 路径仍禁，且地址全仓只许出现一次。
- `tests/test_settings_page.py::test_02`：改为默认值由 JS 注入、HTML 不含地址；
  `test_03`（加载不自动拉取）原样保留并通过。

## 涉及文件

- 修改：`static/js/plugins.js`、`static/plugins.html`、`static/settings.html`、
  `app/api/plugins.py`、`app/core/plugins/index/catalog.py`、
  `tests/test_plugin_index.py`、`tests/test_settings_page.py`、
  `docs/AGENTS.md`、`docs/PLUGIN_SPEC.md`、`docs/API_REFERENCE.md`、
  `.qoder/rules/R01-module-build.md`
- 新增：本记录、业务记录 `.qoder/records/biz/2026-12/20261201_index-default.md`
- 禁改区自查：LICENSE / AGENTS 铁律一二正文 / `question_contract.py` / 用户 `data/`（仅索引缓存）/
  插件仓 / `model_prefs.toml` / `models/` / 未跟踪 `tools/onnx_probe.py`——均未触碰

## 验证结果

- 定向单测 `tests.test_plugin_index` + `tests.test_settings_page`：37/37 PASS
- 快门禁 `bash scripts/check-quick-gate.sh`：PASS 5/5
- `.venv/Scripts/python.exe -m py_compile app/api/plugins.py app/core/plugins/index/catalog.py`：通过（当次实测）
- 真机 Playwright（127.0.0.1:65496）：8/8 判定 PASS；点击后 4 张条目卡、0 拒绝条目；
  设置页加载与切到「在线索引」子页均无 `/api/plugins/index` 请求
- 证据：`.system_generated/index-default/`
