# 回传单 · #MWG-RECON Modern Web Guidance 对照盘点（只读侦查）

【回执编号】 #MWG-RECON
【回执时间】 2026-11-21 18:31:00+08:00
【实际耗时】 约 17 分（系统钟：18:21 会话起 → 18:31 收口；含探针修正重跑）
【执行结果】 成功（只读侦查；零源码改动、零插件仓改动、零 data 写入、未启底座；新增回单与业务记录各一份，一笔本地提交，不 push）

正文逐条对齐卡面 A/B/C/D 四段。口径：两仓源码只读对照，实测以
`.venv/Scripts/python.exe` + Playwright Chromium 的 `about:blank` 特性探针为准；
浏览器版本号补证用 MDN BCD 原始 JSON（只读文档核对，无产品出网）。
基线：底座 `6d4a863`、插件仓无改动（仅主公既有两个未跟踪项），坐在其上只写 docs。

## 口径与边界（先钉死）

- 只读两仓：底座 `E:\jiuzhang\jiuzhang-operator\static\`，插件源
  `E:\jiuzhang\jiuzhang-plugins\src\`；**未扫、未改** `jiuzhang-operator/plugins/` 运行期副本。
- 零源码改动：两仓 `git diff` 为空；底座仅 `tools/onnx_probe.py` 为别卡未跟踪文件，未碰未 stage。
- 插件仓 `src/org.jiuzhang.editor/model_prefs.toml`、`src/org.jiuzhang.editor/models/`
  为既有未跟踪项，全程零触碰。
- 未启底座、未写 `data/`、未装 npx/Node 包；未动冻结 `latex_style_dict.py`（506）与
  `question_contract.py`（450）。
- 探针脚本与产物住 `.system_generated/modern-web-recon/20261121-1824/`（gitignore:18，不进提交），
  只开 `about:blank`，不连任何服务、不出产品网。

## 【改动清单】

- 新增：`docs/handoff/receipts/modern-web-recon.md`（本回单）。
- 新增：`.qoder/records/biz/2026-11/20261121_mwg-recon.md`（业务记录）。
- 新增（证据，不进 git）：`.system_generated/modern-web-recon/20261121-1824/`
  下 `probe_browser.py`、`probe.json`、`probe.toml`。
- 修改：无源码。`git status --short` 实测仅 `?? tools/onnx_probe.py`（别卡）。
- 删除：无。
- 禁改区自查：`LICENSE` / `AGENTS.md` 铁律 / `app/core/question_contract.py` /
  `latex_style_dict.py` / `data/` —— **均未触碰**（只读命令 + 两仓 diff 为空为依据）。

## 【包结构自检】

本次不涉及插件。插件仓零改动：`git status --short` 仅见主公既有两个未跟踪项
（`model_prefs.toml`、`models/`），无改、无新增。

## 【三查结果】（只读侦查，按「有没有偷造新代码」查）

- 两仓源码改动：`git diff --stat` 底座与插件仓均空 —— 命中 0。
- 原生特性现存用量（两仓 `static/` 与 `src/`，排除 `node_modules`/`.venv`）：
  `<details` 0、`inert` 0、`@container` 0、`content-visibility` 0、
  `loading="lazy"` 0、`text-wrap` 0、`aspect-ratio` 0、`:user-invalid` 0、
  `showModal` 0、`showPopover`/`popover=` 0、`startViewTransition` 0、
  `scheduler.yield` 0。**结论：候选清单里的原生轮子，现在一个都没用。**
- 已在用的原生：`scrollbar-gutter` 底座 4 处 / 插件 4 处；`scrollbar-color`
  底座 1 处 / 插件 2 处；另配 `::-webkit-scrollbar` 回退（见下「不做」）。
- 插件三查（fetch / parent.document / localStorage）本卡无新增插件代码，未触发；
  只读盘点中未发现新违例，未做全仓重查（不在本卡范围）。

## 【盘点】（A 段：现状，file:line 为准）

| # | 轮子类别 | 落点与体量（行） | 现状要点 |
|---|---|---|---|
| 1 | 宿主对话框/焦点圈禁 | `static/js/dialogs.js:16-42,48-141`（179） | 手搭 backdrop + `role=dialog` + `aria-modal`；Esc/Tab 手工循环；关闭还原焦点 |
| 2 | 第二套宿主对话框 | `static/js/dict_console/dialog.js:20-51`（151） | `DcDialog` 与 #1 近乎同构；必填项手工 `aria-invalid` |
| 3 | 工作区用户弹窗 | `static/js/ws_users.js:150-169,332-362`（374） | open/close + 自写 `trapFocus` + Esc/背景点击 |
| 4 | 备份恢复弹窗 | `static/js/st_backup.js:369-457`（537） | 自写 prevFocus 还原 + Tab 圈禁 + Esc |
| 5 | 设置页两枚弹窗 | `static/js/st_workspace.js:276-319,355-413,477-492`（564） | 切库、删库各一套 open/close + Tab 圈禁 + Esc |
| 6 | 插件卸载弹窗 | `static/js/st_plugins.js:303-338,406-408`（463） | 有 Esc，**无 Tab 圈禁**（`grep '"Tab"'` 0 命中）——既有 a11y 债 |
| 7 | 插件内弹窗管理 | `jiuzhang-plugins/src/org.jiuzhang.editor/dist/ui_modal.js:31-59,137-157`（173） | 全局 keydown 只认 `openModalNode()` 名单；焦点圈禁只扫 `button` |
| 7b | 同上·名单缺口 | `index.html:785,800` + `ui_dup_judge.js:341` / `ui_dup_judge_flow.js:136` | 重题池两枚 judge 弹窗经 `openModal` 打开，却不在 `openModalNode()` 名单 → **无 Esc、无圈禁** |
| 8 | 菜单/浮层定位 | `static/js/contextmenu.js:28-69`（134） | `place()` 手工视口夹取；pointerdown-outside/blur/Esc 全手写 |
| 9 | 页签溢出菜单 | `static/js/stage_tabbar.js:118-134`（411） | `getBoundingClientRect` 固定定位 + document click 关闭 |
| 10 | 字典组合框 | `jiuzhang-plugins/src/org.jiuzhang.editor/dist/ui_meta_combo.js:42,177-190,202-215,233-260,304`（359） | 自绘 listbox、`aria-activedescendant`、去抖、`flagInvalid` 手工标记 |
| 11 | 幽灵候选菜单 | `jiuzhang-plugins/src/org.jiuzhang.editor/dist/ui_capsule.js:187-190,245-281` | Esc/收菜单手写 |
| 12 | 页签 ARIA | `static/js/st_nav.js:14-99`（141） | 两组手写 tablist + Arrow/Home/End；无原生元素可替换 |
| 13 | 树/折叠 | `dict_console/chapters.js:163-214`、`linkage_tree.js:25-40`、`regions_tree.js:72-102`、`entity_shared.js:242-273` | 是「树」不是手风琴；`aria-expanded` 手工同步，不能拿 `<details>` 顶 |
| 14 | 表单告警 | `dc/dialog.js:20-26`、`ui_meta_combo.js:202-215`；CSS `panel_dialog.css:292`、`panel_meta.css:110`、`dict_console.css:270` | 全部手工 `aria-invalid` + 文案；无 `:user-invalid` |
| 15 | 滚动条 | `workspace_overlay.css:6-34`、`dict_console.css:13,171`、`effects.css:151-192` | 原生属性已用；另配 5 段 webkit 伪元素做 hover/滚动中态 |
| 16 | 原卷页图片 | `ui_columns.js:82-110`（`img` 在 91 行）、`ui_columns_scan.js:81` | 无 `loading`/`decoding`/尺寸；`load` 后补 `alignRows()` |
| 17 | 长文档分页 | `paper-gen/dist/core_layout.js:154-240,501-525`（695） | 自建测量分页 + `requestIdleCallback` 分片，已等价「手写虚拟化」 |
| 18 | 重复渲染器 | `handout/dist/ui_rich.js`（310） vs `paper-gen/dist/ui_rich.js`（321） | Markdown+LaTeX→DOM 两份，主要差类前缀；各带图片尺寸缓存 |
| 19 | 过渡/遮罩 | `workspace_controls.css:238-305`（含 reduced-motion 303）、`settings.css:269-347`、`ws_users.css:92-103` | CSS 动画 + `[hidden]` 切换；无 View Transitions |
| 20 | 可调分栏 | `static/js/splitpane.js`（290） | 三变量拖拽、iframe 指针事件切断、localStorage 记忆、键盘调宽 |

辅助事实：`ws_model_table.js:27` 用 `matchMedia("(min-width:1100px)")` 判「宽表」，
但表格实际活在可调宽的三栏里——这是容器查询的真实候选（见 B/择机）。

## 【候选原生 API 对照与三桶结论】（B 段）

可省行数是静态阅读估算（把对应 if/监听/属性赋值删掉后的净减），不是实测 diff。

| 候选 API | 现状 → 替换 | 估算可省 | 风险 / 回落 | 结论 |
|---|---|---|---|---|
| `<dialog>.showModal()` | #1-#7 七套 → 原生顶层、焦点圈禁、Esc、背景 inert、`::backdrop` | 约 300–330 行 JS（七处兜底/圈禁/还原） | 焦点顺序（首个按钮 vs 字段需 `autofocus`）；UA 默认样式与 `::backdrop` 需接管；顶层后 z-index 失效 | **立即做** |
| Popover API | #8/#9/#11 的「点外关、Esc 关、焦点管理」→ `popover=auto` + `showPopover()` | 约 40–60 行监听 | 定位仍手写（不引 Anchor）；与菜单语义/键盘导航需保留；`popover=hint` 本次实测有 | **立即做**（仅简单关闭型菜单） |
| `:user-invalid` | #14 必填告警 | 约 10–20 行（仅当配真 `<form>` 提交） | 自定义按钮不触发；须改 `type=submit` + `submit` 拦截，否则无收益 | **立即做（随 dialog 一起）** |
| `<details name>` | 无手风琴可换；页签/树语义不匹配 | 0 | 用 `<details>` 顶页签会丢 tablist 语义与箭头键；顶树会丢 tree 语义 | **不做** |
| `inert` | 弹窗背景由 `showModal` 天然获得；移动抽屉打开时可圈住背后内容 | 0（新行为） | 抽屉现在用 `visibility:hidden` 已移出 tab 序；额外 `inert` 属增益非减码 | **择机** |
| 容器查询 `@container` | `ui_model_table.js:27` 等按视口判宽；插件面板宽度随三栏变 | 0 JS（改 CSS） | 插件样式需逐屏回归；A4 画布测量不应改 | **择机**（先拿模型表试点） |
| Subgrid | 无明确对齐痛点 | 0 | 标记载荷大、收益小 | **不做** |
| `text-wrap: balance/pretty` | 标题/弹窗说明换行 | 0 JS，2 行 CSS | 无 | **立即做** |
| `scrollbar-color` / `scrollbar-gutter` | 已在用 | 0 | 不能用 `scrollbar-color` 表达 hover / `is-scrolling` 态；webkit 段是有意回退 | **已在用·不删回退** |
| `content-visibility: auto` | 插件长列表 | 0 JS | 分页/行高依赖真实布局；`contain-intrinsic-size` 估算会污染 `core_layout` 测量 | **不做（分页链）/择机（普通长列表）** |
| `loading="lazy"` + `decoding="async"` | #16 原卷页/扫描页 | 0 JS（加属性） | 打印/分页链必须先加载，**纸稿两插件不加** | **立即做（编辑器两处）** |
| `aspect-ratio` | 原卷页框预留 A4 比例 | 0 JS（1 条 CSS） | 裁切题图比例不一，仅整页用 `210/297` | **立即做（仅整页）** |
| `scheduler.yield` | #17 分片让出 | 约 5–10 行调度分支 | Chrome 129 才有；须保留 rIC/setTimeout 回退 | **择机** |
| View Transitions | 面板/弹窗切换动画 | 0 | iframe 沙箱内快照不跨界；大画布快照开销；reduced-motion 要手工尊重 | **不做主路径**；进出场改用 `@starting-style` + `allow-discrete`（择机） |
| Anchor Positioning | #8/#9/#10 定位 | 约 15 行 | Chrome 125+，Firefox/Safari 未齐；仍需翻转/夹取兜底 | **不做**（卡面预判一致） |
| `field-sizing: content` | `ui_columns.js:402-405` `growTextarea` | 约 4 行 | Chrome 123；需留 JS 回退，净收益小 | **择机** |
| `closedby` / `interestfor` | 弹窗关闭策略/触发者 | 0 | `closedby` Chrome 134 起（本次实测有，值 `none`）；`interestForElement` 实测 false | **不做**（基线内不可依赖） |
| 内置 AI | — | — | 产品已有本地识别引擎，不引浏览器模型 | **不做** |

### 立即做（低风险、减码明确、回退容易）

1. **宿主弹窗迁 `<dialog>`**：先 `dialogs.js` 试点，再 `st_plugins`（顺手补 Tab 圈禁）、
   `ws_users`、`st_backup`、`st_workspace`、`dict_console/dialog.js`。
   保留现有 `.ws-dialog*` / `.dc-dialog*` 类名与 DOM 结构，只把 backdrop/圈禁/Esc/还原
   交给原生；CSS 补 `dialog{border:0;background:transparent;padding:0}` 与 `::backdrop`。
   回退：特性检测 `showModal`，不满足走旧实现（旧代码可先留着）。
2. **简单菜单迁 Popover**：`stage_tabbar` 分组菜单、`contextmenu`、`ui_capsule` 幽灵菜单。
   保留自写 `place()` 与菜单键盘导航，只删「点外关/Esc/焦点回收」。
3. **图片属性**：`ui_columns.js:91`、`ui_columns_scan.js:81` 加 `loading="lazy" decoding="async"`；
   整页框加 `aspect-ratio:210/297`。`paper-gen`/`handout` 纸稿链**不加**。
4. **`text-wrap`**：页签标题、卡片标题、弹窗正文 `balance`/`pretty` 各一行。
5. **`:user-invalid`**：只在迁 `<dialog>` 时把必填表单变成真 `<form>` + `type=submit` 后启用；
   不单独硬上（否则不触发）。

### 择机做（等基线确认或需真机回归）

- `@starting-style` + `transition-behavior:allow-discrete`：dialog/popover 进出场，
  放在 dialog 迁移之后，`prefers-reduced-motion` 一并关掉。
- 容器查询：先试点 `ui_model_table` 的宽表判定（`matchMedia` → 面板 `@container`）。
- `content-visibility`：只在普通长列表（批列表、字典表格）试，不进分页测量链。
- `scheduler.yield`：`core_layout` 分片调度，保留 rIC 回退。
- `field-sizing: content`：替换 `growTextarea`，保留 JS 回退。
- `inert`：移动端抽屉打开时圈住主区（新增 a11y 增益）。

### 不做（兼容不足/与离线沙箱冲突/收益不足）

- Anchor Positioning、`closedby`、`interestForElement`、内置 AI、整包引入
  modern-web-guidance 或 npx skill。
- View Transitions 作为主路径。
- 用 `<details>` 顶页签/树；subgrid 大改；删除 webkit 滚动条回退段。
- 在 `paper-gen`/`handout` 上加懒加载或 `content-visibility`（会破坏分页测量/打印）。

## 【兼容实测】（C 段）

- 解释器：`.venv/Scripts/python.exe`；Playwright 1.65.2；Chromium **159.0.8154.6**（headless）。
- 脚本：`.system_generated/modern-web-recon/20261121-1824/probe_browser.py`；
  产物 `probe.toml` / `probe.json`；只开 `about:blank`，未启底座、未出网。
- 首轮两处探针自身错误已修正后重跑（18:27:51）：
  `closedBy` 被误写成小写 `closedby`；焦点还原测试未先聚焦 opener。
  首轮 `dialog_focus_restored_to_opener=""` 与 `closedby=false` 均为探针伪影，不再引用。
- `css_container_style_query` 首轮用 `CSS.supports('container-type','style')` 属误测，
  已改为真实 `@container style(--x:1)` 功能测试，结果 true。

| 项 | 实测值 | MDN BCD Chrome 起版 |
|---|---|---|
| `dialog` / `showModal` / `::backdrop` | true | 37 |
| `closedBy` | true（值 `none`） | 134 |
| Popover `showPopover` / `togglePopover` / `hint` | true | 114（公开基线；本次未逐条回读 BCD） |
| `:user-invalid` / `:user-valid` | true | 119 |
| `@container` / `container-type:inline-size` | true | 105 |
| `@container style(--x:v)` 功能实测 | true | 111（style queries） |
| subgrid | true | 117 |
| `text-wrap: balance` / `pretty` | true | 114 / 117 |
| `@starting-style` | true | 117 |
| `transition-behavior: allow-discrete` | true | 117 |
| `details[name]` 互斥 | true | 120 |
| `inert` | true | 102（公开基线） |
| `content-visibility: auto` | true | 85 |
| `contain-intrinsic-size` | true | 85（公开基线） |
| `aspect-ratio` | true | 88 |
| `scrollbar-gutter: stable` | true | 94 |
| `scrollbar-color` | true | 121 |
| `field-sizing: content` | true | 123 |
| `anchor-name` / `position-anchor` | true | 125 |
| `scheduler.yield` | true | 129 |
| `startViewTransition` | true | 111（公开基线） |
| `interestForElement` | false | 未进 Baseline |
| `requestIdleCallback` | true | 47（公开基线） |

功能项：dialog 打开即顶层、初始焦点在内部、Esc 可关、背景 inert、关闭后焦点回
`opener`；popover Esc 轻关闭；`:user-invalid` 提交前 false / 提交后 true；
`details[name]` 互斥成立；样式查询命中。
`dialog_close_event_fired=false` 是「Esc 后立刻读」的时序（close 事件排队），
不是浏览器缺陷；迁移时应在 `close` 回调里做事，勿同步读。

## 【基线（D 段，待主公拍板）】

现状：`start.bat:139` 用 `Start-Process $entry` 交系统默认浏览器；入口页
`static/index.html:5-25` 只做「Promise/fetch/CSS 变量/noModule」超宽门槛，
实际等价 Chrome 61+，且**只有入口页有**，设置页/工作台没有同款提示。

候选与理由：

| 候选 | 覆盖 | 代价 |
|---|---|---|
| A. Chromium 120（推荐） | 本卡「立即做」全部：dialog/popover/user-invalid/container/text-wrap/starting-style/allow-discrete/details name/lazy/aspect-ratio 全在 120 内 | 放弃 `scrollbar-color`(121)、`field-sizing`(123)、`anchor`(125)、`scheduler.yield`(129)；这些本就列择机/不做 |
| B. Chromium 121 | A + `scrollbar-color` | 仍不能删 webkit 回退（hover/滚动中态无法用原生表达），净收益≈0 |
| C. 最新版 −1 | 全绿（含 closedBy 134、yield 129） | 老师机更新滞后，支持面收窄，离线环境无法自动升级；违背「开箱即用」 |
| D. 不设硬门槛，只做能力降级 | 最宽容 | `<dialog>` 缺失时退回旧代码必须常驻，减税目标落空；浏览器提示也失去意义 |

建议：**设 Chromium 120 为可支持下限**（Edge 同版），`<dialog>` 迁移与图片/文本类
立即做均不受阻；择机项用 `CSS.supports` 渐进增强，不做 UA 硬判。
门槛落地方式（改源码）不在本卡，需主公点头另开卡：把入口页现有提示升级为
「能力检测 + 明确说明」，并复用到 `settings.html`/`workspace.html`。

## 【建议推进顺序】

1. **P0 弹窗试点**：`dialogs.js` 迁 `<dialog>`（保留类名/CSS），真机走键盘、Esc、
   遮罩点击、焦点还原；同卡修 `st_plugins` 卸载弹窗 Tab 圈禁。
2. **P0 图片属性**：`ui_columns.js` + `ui_columns_scan.js` 懒加载/异步解码/整页比例；
   验收看首屏解码与三栏行高对齐（`alignRows`）不回归。
3. **P1 其余宿主弹窗**：`ws_users` → `st_backup` → `st_workspace` → `dict_console/dialog.js`；
   每迁一处单独验收，旧圈禁代码删除前先对照。
4. **P1 菜单 Popover**：`stage_tabbar` 分组菜单先试，再 `contextmenu` / `ui_capsule`。
5. **P1 文本两行**：`text-wrap` 落到标题/弹窗正文。
6. **P2 动画**：dialog/popover 的 `@starting-style` + `allow-discrete`，尊重 reduced-motion。
7. **P2 容器查询试点**：`ui_model_table` 宽表判定改面板容器。
8. **P2 插件内弹窗**：`ui_modal.js` 与 judge 名单缺口单独开插件仓卡（本卡只报不改）。

## 【测试与探针】

- 单测：未跑。本卡零源码改动，无新增模块；不适用。
- 真机探针：已跑（见 C 段），脚本与产物路径：
  `E:\jiuzhang\jiuzhang-operator\.system_generated\modern-web-recon\20261121-1824\`
  （`probe.toml`、`probe.json`、`probe_browser.py`）。判据：CSS 21 项、JS 17 项、
  功能 13 项，逐项 true/false 已入 toml；两处探针伪影修正后重跑。
- 前端真人路径：**未走**。本卡未改前端、且明令不启底座，无页面可走；
  不做「看起来没问题」的口头背书。
- 文档补证：MDN BCD 原始 JSON（`raw.githubusercontent.com/mdn/browser-compat-data`）
  只读核对 dialog / user-invalid / container / starting-style / allow-discrete /
  details / field-sizing / text-wrap / content-visibility / aspect-ratio /
  scrollbar-gutter 等起版；未装包、未碰产品接口。

## 【未决问题与偏离】

- **基线待拍板**：Chromium 120 是建议值，不是既成事实；主公未点头前，任何「按 120
  写死」的门槛都不落源码。
- **探针只代表本机 Chromium 159**：老师机实际版本未知；`360/QQ` 等双核浏览器
  可能回落 IE 内核（入口页现有提示可兜住，但设置页没有）。
- **跨内核未测**：Safari/Firefox 只在 BCD 上看版本，未真机跑；Windows 出货以
  Chromium 为主，但若老师手动换浏览器，需按能力降级。
- **可省行数是静态估算**：真正迁移时以 diff 为准；安全垫是「旧实现先留、验收后再删」。
- **既有 a11y 债已发现未修**（只读不越权）：`st_plugins` 卸载弹窗无 Tab 圈禁；
  插件 `ui_modal.openModalNode()` 漏掉 `epJudgeConflictModal`/`epJudgeDelModal`，
  两弹窗当前无 Esc/圈禁。已在盘点表点名，修复归后续卡。
- **偏离**：卡面允许「少量 WebFetch 到 MDN/caniuse」；本次只取 BCD 原始 JSON
  （体积小、可核对），未访问 caniuse 页面。
- **未验证**：`scrollbar-color` 与 webkit 回退并存时各内核的真实视觉差异；
  懒加载在插件 iframe 内滚动容器中的触发时机（需真机截图卡验证）。

## 【需拍板】

1. 最低基线取 **Chromium 120**（推荐）/ 121 / 最新−1 / 只做降级？
2. 是否开「宿主 `<dialog>` 迁移」卡（P0 试点 + 顺手补 `st_plugins` 圈禁）？
3. 是否开「插件仓弹窗统一」卡（`ui_modal` + judge 名单缺口）？
4. 是否开「浏览器门槛升级」卡（入口页提示升级并复用到设置/工作台）？
