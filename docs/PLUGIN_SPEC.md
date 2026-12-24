# 九章算子插件规范 v1.0

## 章节导航

> 行号会漂，以章节标题搜索为准；本表行号为 2026-11-18 实测。每会话必读 §1；其余章节按本次改动面按需读对应章/节，不必全文读。

| 章 | 标题 | 起始行 | 何时读 |
|---|---|---:|---|
| §1 | 设计哲学（1.1 白嫖条款 / 1.2 纯 zip / 1.3 索引 / 1.4 在线安装 / 1.5–1.6 能力→工具 / 1.7 双轨更新 / 1.8 套件硬依赖） | 24 | **每会话必读**（红线/出网铁律） |
| §2 | 插件分类（2.1–2.16） | 226 | 插件/宿主API会话按需读对应小节 |
| §2.3 | UI 渲染插件 Renderer（含 2.3.2 plugin.toml 字段、2.3.4 安全边界） | 302 | 插件会话 |
| §2.6 | 插件数据通道 Host API 转发 | 628 | 宿主API会话 |
| §2.8 | AI 开发铁律与第三方插件模板 | 739 | 插件会话 |
| §2.14 | 能力路由字典 Command Registry | 1060 | 宿主API会话 |
| §2.15 | 官方插件能力与接口说明书 | 1235 | 按需查 |
| §2.16 | AI 命令面 command_list / command_execute | 1365 | 宿主API会话 |
| §3 | 多工作区隔离 | 1453 | 工作区相关改动 |
| §4 | 插件生命周期 | 1511 | 安装/更新/卸载改动 |
| §5 | 错误处理 | 1528 | 按需查 |
| §6 | 版本兼容 | 1552 | 发版会话 |
| §7 | 附录：测试要求 | 1560 | 测试/探针会话 |
| §8 | 如何用 AI 写插件 | 1570 | **仅插件会话** |

## 1. 设计哲学

**万物皆插件（Harness）**：所有扩展能力（AI 模型、数据源、UI 渲染）均通过统一协议接入，宿主提供沙箱隔离与生命周期管理。

### 核心原则
- **沙箱隔离**：插件运行在 iframe 或独立进程中，不得直接访问宿主内存。
- **统一协议**：所有插件通过 `postMessage` 或标准化接口通信。
- **可插拔**：插件替换无需重启服务，支持热加载。
- **最小权限**：插件仅能访问显式授权的 API 与资源。

### 1.1 白嫖条款（不可撤销）

个人版永久开源免费，本节约束**每一个插件**，是硬约束而非宣传语。

**插件禁止包含或要求以下任何一项**：

| 禁止项 | 说明 |
| --- | --- |
| 注册 / 登录 | 不得要求邮箱、手机号、账号或任何身份信息 |
| 卡密 / 激活码 / 序列号 | 不得有许可证文件、密钥兑换、离线激活码 |
| 试用期 / 到期时间 / 功能开关 | 不得因「授权状态」降级或锁功能 |
| 机器指纹 / 设备绑定 | 不得采集机器标识用于授权 |
| 联网回连校验 | 不得为授权目的发起任何网络请求（业务数据请求不在此列，且必须显式声明权限） |
| 远程禁用 / 心跳 / 遥测催费 | 不得存在云端可关闭功能的通道，不得为催费上报使用状态 |
| 水印 / 导出限制 | 不得在用户产出（试卷、讲义、导出文件）上加水印或数量限制 |

**配套约束**：

- 底座**不提供**任何「授权校验」Host API，也**禁止**将来新增。插件即便想接也无处可接。
- 违反本节的插件在评审阶段直接拒收；已落地的按 [AGENTS.md](AGENTS.md) 铁律二处理并移除。
- 能力不可用（缺密钥、断网、超时）时插件必须**显式降级**并给出可读提示，不得弹窗阻断、不得伪装成「需要激活」。底座对「静默失效」零容忍。

### 1.2 插件分发格式：纯 zip 包，无专属后缀

- **唯一格式**：一个标准 zip 包，**解压即用**。禁止 `.jzo` 或任何自定义后缀/容器格式——对齐主流生态，任何压缩软件、浏览器下载、`unzip` 都能打开它，跑路风险为零。
- zip 只是打包与传输容器，不是运行时格式。安装**永远由用户亲手发起**，共三条等价的路：① 亲手解压后把目录放进 `plugins/`；② 把本地 zip **拖进工作台任意位置，或到「设置与控制」页（`/settings`）拖入/选中文件**，由底座校验后落地（`POST /api/plugins/install`，过一次性写令牌）；③ 在「插件索引」页点某条目的**【在线安装】**，由底座按该条目直链下载那一个 zip 后走同款校验落地（`POST /api/plugins/install-url`，见 §1.4，2026-10-24 军令追认）。底座**绝不自动安装、绝不自动拉取任何远程 zip、绝不自动更新**——每一次安装都必须由用户当场亲手发起（交一个本地文件，或点一次【在线安装】）。静默安装的唯一例外见本节末「官方例外：随包种子插件首启静默安装」。
- **底座禁止写死任何插件下载源**（防跑路）：代码与配置里不得出现任何内置的插件下载源、索引镜像、插件 zip 的 CDN 域名或自动更新 URL（索引输入框默认值是唯一例外，见 §1.3）；底座也**不随包发布插件索引**。允许的出网口子只有两个，且都由用户当场点击发起：§1.3 的索引拉取（输入框默认填官方索引、用户可改，底座不换源）与 §1.4 的在线安装（只下用户点选条目的那一个 zip）。除此之外底座不替用户访问任何远程地址。
- **套件包**：顶层带 `suite.toml` 的 zip 按 §1.8 一次安装多个子插件（如题库引擎 + 配套业务插件），整包同进同退；单插件包仍按 `<id>/` 版式，两种包都走同一条安装接口。
- **安装接口的安全底线**：上传的 zip 必须先解压到临时暂存区、逐条目过安全校验、再过完 `plugin.toml` 全套契约校验，才允许落地 `plugins/`。拒绝加密条目、符号链接、绝对路径、盘符路径、`..` 穿越、嵌套 zip；条目数与解压总量设上限（防 zip 炸弹）；已存在同名插件时默认拒绝（`409 exists`），只有用户显式确认 `replace` 才覆盖。落地目录名以清单 `id` 为唯一事实来源。实现见 `app/core/plugin_install.py`。
- **包结构**：zip 顶层目录名即插件 id，其内含 `plugin.toml` 与 `dist/`、`templates/` 等资源：

```text
org.example.card.zip
└── org.example.card/
    ├── plugin.toml
    ├── dist/{plugin.js,styles.css}
    └── templates/card.html
```

- **禁止项**：嵌套 zip、加密条目、绝对路径、`..` 路径穿越、符号链接、超出清单声明的可执行文件。底座对插件资源的解析一律拒绝越界路径（`app/core/plugins.py`）。
- **无签名 / 无摘要 / 无授权校验**：底座不验插件包的数字签名、不比对哈希白名单、不检查许可证状态。清单是否可信由用户自行判断（见 §1.3「地址是用户选的，底座只负责读」）。
- **安装**：两条等价的路，都是用户亲手发起——① 把 zip 拖进工作台任意位置，或到「设置与控制」页（`/settings`）拖入/选中，底座校验后落地；② 自己解压，把目录放进 `plugins/`。二者都无需注册、无需联网、无需重启（发现阶段见 §4）。
- **卸载**：删除该目录。底座不得在别处留存插件运行态残留；插件私有数据只能写在题目 `extensions`（反向域名前缀），随题目数据一起被用户拷走或删除。

**种子插件首启静默安装已退役**：该官方例外随 v0.8.0 清理 demo-bank 一并撤销，底座不再保留任何自动安装通道。`examples/demo_plugin.zip` 仅作为示例与测试夹具保留，不会被底座自动装入。

除此之外不存在任何自动安装通道：插件必须由用户当场亲手发起（见上文与 §1.3）。

### 1.3 插件索引标准（远端 TOML/JSON，默认官方索引、用户可改）

索引是一份**纯静态配置**，任何人（个人 Gitee 仓库、对象存储、局域网 Nginx）都能发布；底座对它只做「拉取 + 结构校验 + 展示」，**不解压、不安装、不执行**。底座**不随包发布索引**；官方索引地址只作为输入框默认值，唯一写在 `static/js/plugins.js` 的 `DEFAULT_INDEX_URL` 常量里（2026-12-01 主公裁决），HTML 不写死地址；清单可以是 TOML，也可以是 JSON——JSON 只经 `app/core/wire.py` 读入内存对象，不落盘、不转存、不再生成新的 `.json` 文件。

- **拉取入口**：`POST /api/plugins/index`，请求体 `{"url": "..."}`。地址来自前端「插件索引」页或「设置与控制」页（`static/plugins.html` / `static/settings.html`，两处复用同一实现）的输入框，**默认由 JS 填入官方索引地址，用户可改成任意地址**；点【拉取清单】才对该地址发起一次只读 GET——底座不在用户不点击时访问任何地址。
- **不换源**：底座只访问输入框里的那一个地址，不内置备用镜像、不自动回退到其他主机。失败时返回可读原因（连不上、HTTP 状态、解析失败），由用户决定改地址后重试。
- **为什么这个只读接口要带写令牌**：它会替用户向外部发起请求（另一个口子是 §1.4 在线安装），不给令牌等于让浏览器里另一个页面的脚本白嫖本机网络身份。令牌仍是 [`AGENTS.md`](AGENTS.md) 约定的一次性轮换令牌。
- **地址守卫**（`app/core/plugins/index/catalog.py`）：只接受 `http` / `https`；必须有主机名；**拒绝携带用户名口令**；拒绝 `file:`、`data:` 与相对路径——即不发任何请求前先拒。单次拉取上限 512 KB、条目上限 200。
- **容错口径**：单条写错只让那一条出局并给出可读原因（`rejected[]`），**不得**把整份清单判死；无法连接、无法解析、版本不符一律返回 400 + 人话，不得 500。

结构（可运行样例见 [`examples/plugins-index.example.toml`](../examples/plugins-index.example.toml)）：

```toml
index_version = "1.0"
name = "示例索引"
updated_at = "2026-10-21"

[[entries]]
id = "org.example.card"
name = "经典卡片渲染器"
version = "1.0.0"
zip_url = "https://example.org/plugins/org.example.card-1.0.0.zip"
mirrors = ["https://example.cn/plugins/org.example.card-1.0.0.zip"]
kind = "renderer"
api_version = "jzo-plugin/1"
description = "一句话说明，最长 200 字"
homepage = "https://example.org/plugins/card"
```

- **必填**：`index_version`（恒为 `"1.0"`）、`entries`；每条必填 `id`（反向域名，与目录名一致）、`name`、`version`（语义化）、`zip_url`（http(s) 可直达的 zip 地址）。
- **可选**：`mirrors`（≤8 条备用地址，同样必须 http(s) 且不带凭证）、`kind`、`api_version`、`min_host_version`（该条目所需的最低底座版本，语义化；缺省视为不设限）、`description`、`homepage`。
- **可选的顶层 `[host]` 块**（底座自更新用，见 §1.7）：`version`、`zip_url`、`mirrors`、`notes`；字段非法只让 `host` 块自己出局，不牵连 `entries`。
- **索引不是授权体系**：`updated_at`、`api_version` 只用于展示与人工判断，底座**绝不**据此拒绝加载旧插件、强制升级或远程禁用——那会直接违反 §1.1。

### 1.4 在线安装（按需下载单个 zip，2026-10-24 军令追认）

用户在「插件索引」页拉取清单后，点某条目卡片上的**【在线安装】**，底座才去下载**那一个** zip 并安装。这是主库瘦身（插件本体不随包分发）的配套能力，契约如下：

- **入口**：`POST /api/plugins/install-url`，请求体 `{"url": "...", "mirrors": [...], "replace": false}`，带一次性写令牌。`url` 与 `mirrors` 只能来自用户当场点选条目的同一条目——底座不跨条目借源、不在后台自己装东西。用户点一次【在线安装】，底座先试 `zip_url`，失败后按该条目 `mirrors` 顺序各试一次（主源 30 秒、镜像各 20 秒），仍然只下载那一个 zip。
- **地址守卫**：与 §1.3 完全同款（`validate_index_url`）——只收 http(s)、必须有主机名、拒绝凭证、拒绝 `file:` / `data:` / 相对路径，不发请求前先拒；非法地址在联网前整体拒绝（`400 bad_url`）。
- **下载约束**（`app/core/plugin_download.py`）：单包上限 50 MB（与本机上传同口径，超限即掐断）；阻塞 IO 一律放线程池执行，**不得阻塞事件循环**——下载再慢，底座其他页面照常响应。
- **失败回滚**：下载半途失败只是丢弃内存里的字节；安装复用 §1.2 的「暂存区校验 + 原子改名落地」，任何一步失败 `plugins/` 都**零残留**。已存在同名插件默认 `409 exists`，用户显式确认 `replace` 才覆盖。响应回传实际命中的 `source_host`，前端如实展示。
- **校验不降格**：在线安装的 zip 走与本机拖装**完全相同**的全套安全与契约校验（§1.2 禁止项一条不少）；「在线」只改变 zip 的来路，不改变任何门槛。
- **白嫖条款照旧**：在线安装不是授权通道——不注册、不卡密、不签名校验；索引与 zip 地址是否可信由用户自己判断。

### 1.5 插件能力 → 对话工具（Function Calling，v0.5.1）

对话助手可以直接调用已安装插件的**只读能力**，让「拆分第一题」这类指令真正执行，而不是只回一句计划。

- **工具来源**：底座扫描 `plugins/*/plugin.toml`，只把清单里显式声明的能力翻译成 OpenAI `tools`：`question.import` → `import_questions`，`question.render` → `render_question`。没有这两类能力的插件不会出现在工具表里，避免给模型假工具。工具名统一为 `plugin_<id 净化>`。
- **参数约束**：`action` 用枚举，`question_no` 限 1–200，`question_id` 必须匹配 `q_` 前缀；模型给的参数一律视为不可信，由底座重新校验后才执行。
- **执行边界**：后端**不执行插件 JS**（前端插件仍只在沙箱 iframe 里跑）。工具只读两处数据：插件自带的 `seed/questions.toml`（≤2 MB、≤200 题）与当前工作区题库；不写库、不触网、不读环境变量、不碰插件私有状态。
- **路由**：模型返回 `tool_calls` 时由后端拦截执行；模型漏判或 Provider 不支持工具时，宿主只对**高置信句式**（明确题号 + 拆分/渲染/导入）做兜底路由，响应里 `route=host` 如实标注，绝不把兜底伪装成模型决策。
- **呈现**：插件结果作为自然语言气泡返回，前端在气泡上显式标注「[已调用插件]」，并展示真实执行的插件名。
- **不做**：不开放插件自定义任意函数、不执行工具返回的代码、不把工具结果写回题目结构。

### 1.6 AI 搜索插件索引与安装确认卡（v0.5.5）

对话助手可以**找插件**，但安装权永远在人手里。

- **宿主工具**：底座额外注册两件自有工具（不属于任何插件）：`search_available_plugins`（按用途关键词搜索）与 `suggest_install`（对已知 id 生成安装建议卡）。
- **零联网搜索**：工具只读**用户亲手点过【拉取清单】之后落盘的索引缓存**（`data/plugin_index_cache.toml`）；没有缓存就如实提示先去「设置与控制」拉取，底座与模型都不得替用户发起网络请求。
- **严禁静默安装**：命中后只生成 `install_card`（安装确认卡）渲染在对话区，写明来源主机；**只有用户点击卡片上的【确认安装】**，前端才带一次性写令牌调用 `POST /api/plugins/install-url`，走与手动在线安装完全同款的守卫与校验（§1.4），409 时另行确认覆盖。
- **呈现**：卡片数据是纯 JSON（`ui_json` 围栏），前端 `textContent` 组装；模型不得手写 install_card，也不得声称已安装。
- **红线不变**：模型与工具链不自动更新、不批量下载、不跨条目猜地址——§1.1 白嫖条款与防跑路红线一寸未松。唯一的批量出网例外是人在界面上点的【一键更新全部插件】，其边界见 §1.7。

### 1.7 双轨更新：底座与插件（v0.8.3，2026-10-23 主公裁决）

> **交付状态（2026-10-24 军令 #13 任务 10 补齐并真机验证）**：检查/更新端点（`/api/plugins/update/check`、
> `apply`、`pending`、`pending-clear`、`host-apply`）、设置页按钮、`plugin.updated` 广播、`update.bat` 生成与重启续更
> 均已落地。真机证据见 `tools/update_probe.py`（21/21：单条/一键热更、两层 `min_host_version` 拦截、数据必保、
> 底座包校验、开发工作树拒绝覆盖、`update.bat` 沙箱真跑、工作台控制台广播）；底座版本号仍以 `app/__init__.py` 为准。
> 唯一未验证项：在装好的发行包上真正替换正在运行的底座（开发机执行会覆盖工作树，按 ADR-006 由人手工验收）。

更新能力分两条轨道：**插件热更新**（不重启底座）与**底座自更新**（需重启）。两条轨道共用同一份插件索引文档作为唯一远程事实来源，都不新增内置下载源。

**出网时机（裁决 1，逐字生效）**：底座**严禁后台静默自动拉取**——没有定时器、没有启动时顺手检查、没有页面可见性触发的轮询。唯一入口是用户在「设置与控制台 → 插件」面板亲手点击【检查更新】，这一次点击才发一次只读 GET（复用 §1.3 的地址守卫，只访问索引输入框里的那一个地址、不自动换源，不解压、不执行）。检查成功后，前端才拿到「哪些插件有新版本」这张表。

**批量下载的豁免边界（裁决 2）**：底座**严禁后台静默自动拉取。但允许用户手动点击【一键更新全部插件】按钮后，触发单次批量下载。** 三个限定词都是硬边界——
- **手动**：按钮只能由人点，任何代码路径（含对话工具、`plugin_search`、启动钩子）都不得代为触发；
- **一键**：一次点击对应一次批量任务，任务范围就是本次检查结果里「有更新且兼容」的那些条目，不多不少，不跨条目借源；
- **单次**：任务跑完就结束，不排队、不续跑、不定时重试；失败条目如实逐条列出，由人再点一次。

**版本比较与兼容校验**：本地版本读各插件 `plugin.toml` 的 `version`，远端版本读索引条目同名字段，按语义化版本（`主.次.修订`，数字段逐段比大小，非数字段按标识符序）判定「更高」；**版本号写坏、缺字段、id 对不上**的条目只让它自己出局并在界面列出原因，不牵连其他插件。兼容校验：条目或本地清单声明了 `min_host_version` 时，与底座 `app.__version__` 比对，不够则该条目标记为**需先更新底座**，红色按钮变灰提示、更新任务跳过它——**绝不覆盖本地代码**。

**热更新的死命令（裁决 3 的前半）**：更新一个插件 = 下载该条目 `zip_url`（失败按同条目 `mirrors`）→ 走 §1.2/§1.4 **完全同款**的暂存区校验 → 只覆盖 `plugins/<id>/` 下的**代码目录**。**严禁触碰 `data/` 目录**：工作区的物理题库、插件私有数据、启用状态、令牌、日志都不在更新的写范围内；校验不通过的 zip 在落地前就被整体丢弃，失败零残留（与在线安装同一套原子改名语义）。已装插件的更新天然需要 `replace=True`，但只针对同一 `id` 的目录，不得改名换目录。

**更新完成后的广播**：设置页每成功落地一个插件，就把本次结果 `postMessage({jzo:"plugins.updated", updated:[{id, from, to}]})` 给宿主；工作台监听后经事件总线广播 `plugin.updated`（载荷 `{id, from, to}`），刷新插件列表与左栏入口状态；若该插件正占据中央画布，宿主触发它的 iframe 重新水合。**全程无需刷新浏览器、无需重启底座**——旧脚本随 iframe 重载自然退出，不参与新事件。

**底座自更新与重启续更（裁决 3 的后半）**：索引顶层 `host` 块（§1.3）声明底座新版本；用户点击底座【更新并重启】后，底座把新版本 zip 下载到**临时目录**并完整校验，成功后生成一次性临时脚本（`%TEMP%\jzo_update_<pid>.bat`）：脚本等父进程退出 → 用 `robocopy` 覆盖程序文件，**排除并保护** `data/`、`.venv/`、`.git/`、`dist/`、`__pycache__/`、`.system_generated/`、`engines/` → 重新拉起底座 → 删除自身。排除项在 `/XD` 里只写**目录名**（军令 #13 沙箱真跑实测：传目标绝对路径在「阶段 → 根」方向不生效，`data/` 会被覆盖）。重启时底座读取本机待更新状态文件（`data/update_state.toml`，唯一允许写进 `data/` 的更新痕迹，只存版本号与待办 id，不含题目数据），若上一轮用户点过「一键更新全部」而其中插件因底座重启没更完，则**接着把剩下的补齐**，补齐只消费这份本机清单，不再额外出网。UI 保持极致静默：全过程只在底部日志区逐行输出更新记录，不弹窗、不遮罩。开发工作树（存在 `.git`）拒绝覆盖重启，只生成脚本供人工执行。

**防跑路红线照旧**：更新提示只是提示——用户可以永远不点；底座不因版本旧而拒绝加载插件、不锁功能、不远程禁用（§1.1）。索引地址由用户当场可改，改过之后不自动换源。

### 1.8 插件套件与硬依赖 requires（v1.0.3，2026-11-07）

**问题**：题库能力由「数据引擎 + 视图插件」两支组成，分开安装时老师要装两次、还容易只装 UI 得到一个空壳。**解法**：允许把有依赖关系的插件打成一个**套件包**，一次安装、同进同退；依赖声明是硬约束，缺了就不启用。

**套件包版式**：标准 zip，顶层是 `suite.toml` + 各子插件目录（目录名仍等于各自清单 `id`，结构与单插件包完全一致）：

```text
org.example.bank-suite.zip
├── suite.toml
├── org.example.bank-data/
│   ├── plugin.toml
│   └── ...
└── org.example.bank-view/
    ├── plugin.toml
    └── dist/...
```

> 官方题库不采用套件包：三合一后的 `org.jiuzhang.bank-engine` 以单插件发布
> （引擎＋字典＋看板同包），套件机制只为整包安装与测试保留。

`suite.toml` 字段：

| 字段 | 必填 | 规则 |
| --- | --- | --- |
| `schema_version` | 是 | 固定 `"1.0"` |
| `id` | 是 | 反向域名；只作套件标识，不落地成插件目录，不得与成员 id 相同 |
| `name` | 是 | 1–64 字，安装结果里给人看的套件名 |
| `version` | 否 | 语义化版本；打包脚本缺省取成员最高版本，仅用于展示 |
| `description` | 否 | ≤200 字 |
| `plugins` | 是 | 非空数组（≤16），每个元素是套件内成员的插件 id，不得重复 |

**安装语义**（`app/core/plugin_install.py`）：

- 顶层有 `suite.toml` 即按套件安装；单插件包仍是原来的两种版式，互不混淆。
- 套件包顶层**只许**出现 `suite.toml` 与 `plugins` 声明的成员目录；多一个未声明的顶层目录整包拒绝（不静默忽略别人的插件）。
- 全部成员先解压到同一暂存区、逐个过完 §1.2 全套安全与契约校验，再开始落地；**整包同进同退**：任何一步失败按备份回滚，`plugins/` 不留半套。
- 已存在任一同名插件且未显式 `replace` 时整包 409，不覆盖任何一个；`replace=true` 时逐个备份旧目录、失败全部还原。
- **依赖预检**：成员的 `requires` 若既不在本套件里、也不在本机已装插件里，整包拒绝（`400 missing_dependency`），提示补装依赖或安装完整套件。
- 套件必须**自带全部依赖**（`requires` 闭包），缺一个成员就打不出套件、也装不上——套件的目的就是「一次装完」，不是「先装一半」。
- 安装响应回 `plugins[]`（本次落地的全部插件）与 `suite`（套件元信息），单插件安装时 `plugins` 只有一项、`suite` 为 `null`。套件安装**不写任何启用状态**：已装插件原状态保持不变。

**`requires` 硬依赖**（`plugin.toml` 可选字段）：

- 值是非空数组（≤16），每项是反向域名插件 id；不得依赖自己、不得重复。写坏**拒绝安装**（与 `bus` 的宽容归一不同：少一条依赖会变成空壳，必须让作者当场看见）。
- **发现阶段防呆**：底座每次发现插件都按 `requires` 算依赖闭包（可传递、可成环）。只要依赖不在「已装且未被停用」的集合里，该插件就被置为 `enabled=false`，并在 `/api/plugins` 回 `dependency_blocked: true`、`missing_requires[]`、`dependency_error`（人话原因）；顶层 `dependency_blocked[]` 汇总全部被卡住的插件。左栏、舞台、右栏认领、命令路由因此都不会出现空壳界面。
- **启动自检**：底座启动时跑一次同一份发现逻辑，把被依赖卡住的插件逐条写进控制台警告；自检失败只记日志，不拖垮启动。
- 依赖只是加载顺序与可用性约束，**不是授权体系**：不校验版本、不比对签名、不联网、不远程禁用（§1.1 照旧）。
- 打包脚本 `tools/build_plugin.py --suite` 会自动按 `requires` 拓扑排序成员、校验闭包与重复 id，并产出 `dist/plugins/<suite-id>.zip`。

---

## 2. 插件分类

本章分三类：§2.1 的 AI 模型档与 §2.2 的数据源是**底座内部扩展**（Python 模块，随底座一起发布）；只有 §2.3 的 UI 渲染插件是**用户可自己写、以 zip 安装的插件**。只想写插件的人可以直接跳到 §2.3。

### 2.1 AI 模型插件（Provider）
提供大模型对话能力。**新增一家供应商只需在 `app/core/providers/` 放一个模块，不改底座、不改前端。**

> 注意：Provider 是底座内置的 Python 模块，不是 zip 插件。想写可安装的插件，看 §2.3。

**运行时契约**（`app/core/provider.py`）：
```python
class AIProvider(ABC):
    async def chat_completion(...) -> dict[str, Any]   # 返回 {content, usage, model, mock}
    @property
    def provider_name(self) -> str
    @property
    def is_mock(self) -> bool
```

**注册契约**（`app/core/providers/`，已落地）：模块必须导出无参函数 `profiles() -> list[ProviderProfile]`，底座启动时以 `pkgutil.iter_modules` 扫描本目录（文件名以 `_` 开头的模块跳过），名称冲突直接抛错。

```python
@dataclass(frozen=True)
class ProviderProfile:      # app/core/providers/__init__.py
    name: str               # 唯一标识，如 "bailian"
    label: str              # 显示名称
    base_url: str           # 只从环境变量读
    api_key: str            # 只从环境变量读，禁止硬编码
    model: str              # 只从环境变量读，禁止硬编码模型版本
    env_prefix: str = ""    # 该档环境变量前缀（如 "JZO_BAILIAN_"），仅作命名约定
    is_configured -> bool   # api_key 与 base_url 均非空
```

**活跃档**：只由环境变量 `JZO_AI_PROVIDER` 决定；未设置时取默认档 `openai-compatible`（默认档缺席时取首个已注册档）。底座不再提供 UI 切换，也不把活跃档写入工作区配置。

**降级红线**：`is_configured` 为假时构造出的客户端必须走 Mock 分支并在响应里回 `mock: true`，**不得**抛异常、**不得**假装是真模型产出（对齐 §1.1 的「显式降级」）。对外只暴露「是否已配置 + base_url 的 netloc」，密钥永不下发（见 [STACK.md](STACK.md) §1.6）。

**配置来源**：底座**不提供**模型配置界面或切换 API。Key / Base URL / 模型名一律由本机 `.env` 静默读取（`.env` 已 gitignore），启动时装载进环境变量；密钥**永不入库、永不写日志、永不下发前端**（AGENTS §5 / STACK §1.6）。`.env` 路径可被 `JZO_ENV_FILE` 覆盖（测试 / 启动器专用）。

**内置档**（`app/core/providers/builtin.py` 与 `local.py`，环境变量名即契约的一部分）：
- `openai-compatible` — `JZO_AI_BASE_URL` / `JZO_AI_API_KEY` / `JZO_AI_MODEL`（默认档）
- `bailian` — `JZO_BAILIAN_BASE_URL` / `JZO_BAILIAN_API_KEY` / `JZO_BAILIAN_MODEL`
- `siliconflow` — `JZO_SILICONFLOW_BASE_URL` / `JZO_SILICONFLOW_API_KEY` / `JZO_SILICONFLOW_MODEL`
- `ollama`（本地预留位，`local.py`）— `JZO_OLLAMA_BASE_URL` / `JZO_OLLAMA_API_KEY` / `JZO_OLLAMA_MODEL`；Ollama 自带 OpenAI 兼容接口，无需真密钥，Key 填任意占位（如 `ollama`）即可点亮。

### 2.2 数据源插件（DataSource）——预留，当前不可安装
提供外部数据接入能力（题库同步、OCR 服务、云存储等）。

> 底座自 **1.2.0** 起提供通用后端插件运行时（见 §2.2.1）；数据源插件本身仍按下述目标契约预留。
> 后端插件是本地受信代码，跑在底座解释器里，不是沙箱；它的边界由「只准 import
> `jzo_plugin_sdk` / 标准库 / 三方库」守住，而不是由 iframe 隔离守住。

#### 2.2.1 后端插件运行时（v1.2.0）

清单可选声明一张 `[backend]` 表，底座启动时按它装载插件后端：

```toml
[backend]
module = "backend"      # 包内相对路径：目录（须有 __init__.py）或单个 .py；禁止绝对路径与 ..
factory = "create"      # 工厂函数名，缺省 create
api_version = "1.0"     # 当前只支持 1.0
```

- **工厂契约**：`create(ctx) -> 后端对象`。`ctx` 是 `jzo_plugin_sdk.PluginContext`
  （`plugin_id` / `plugin_dir` / `workspace_data_dir` / `workspace_id` / `host_version` / `logger`）。
  后端对象必须带 `router: APIRouter`；可带 `start()` / `stop()`（同步或 async 均可）。
  对象按清单声明的 `capabilities` 登记为能力提供者，底座内部经
  `app.core.plugins.backend.client.call("<capability>", "<method>", ...)` 调用。
- **路由**：后端自有路由在装载时挂到主应用，路径由插件自己定义（题库引擎仍是
  `/api/bank/engine/*`，前端无需改动）。
- **路径**：`backend/` 目录必须真实存在；声明了却缺失、或存在 `backend/` 却没声明，
  安装与打包校验都直接拒绝。`headless = true` 的插件可以只有 backend、没有界面。
- **依赖红线**：backend 下所有 `.py` 在装载前做 AST 扫描，出现 `import app` /
  `from app ...` 立刻拒绝并报文件与行号；只能用 `jzo_plugin_sdk`、标准库与三方库。
- **失败隔离**：单个后端装载或启动失败只记日志、标记该插件后端不可用，不拖垮底座启动；
  依赖它的条目按「插件不可用」显式报错，**绝不返回假数据**。
- **数据落点**：插件数据库一律写 `ctx.workspace_data_dir/<自己的子目录>`，
  绝不写进插件代码目录；题库引擎的 v2 库仍在 `data/banks/`。
- **生效时机**：安装/卸载后端插件后进程内不会热装载或热卸载，接口回包带
  `restart_required`，重启底座后生效。
- **打包**：`backend/` 随插件 zip 发布；`dev/`、`models/`、`*.db`/`*.pyc` 等仍被
  打包器排除，单个插件包上限 10 MB。

**接口契约**：
```typescript
interface DataSource {
  id: string;           // 唯一标识，如 "org.jiuzhang.mineru"
  name: string;         // 显示名称
  version: string;      // 语义化版本
  capabilities: string[]; // ["ocr", "sync", "storage"]
  
  init(config: Record<string, string>): Promise<void>;
  query(action: string, params: any): Promise<any>;
  destroy(): Promise<void>;
}
```

**通信协议**：通过 `postMessage` 与宿主交换数据，消息格式：
```json
{
  "type": "jzo-plugin/query",
  "payload": {
    "action": "ocr_page",
    "params": { "image_url": "...", "language": "zh" }
  },
  "requestId": "uuid-v4"
}
```

### 2.3 UI 渲染插件（Renderer）：从零写一个能装上的插件

本节写给第一次写插件的人：照着做，半小时能装上一个自己的插件。可运行的模板在 [`examples/template-plugin/`](../examples/template-plugin/)，整目录照抄再改名最省事。

#### 2.3.1 五步装上一个自己的插件

1. **建目录**：目录名就是插件 `id`（反向域名，如 `com.example.card`），后面必须与 `plugin.toml` 里的 `id` 一字不差。
2. **写 `plugin.toml`**：字段逐项见 §2.3.2，直接抄下面的例子。
3. **放 `LICENSE`**：插件根目录必须有 `LICENSE` 文件，内容是 GNU AGPL-3.0 全文（复制仓库根目录那份即可）。
4. **写入口页**：`dist/index.html` 是入口，`dist/plugin.js` 写逻辑；样式放 `dist/plugin.css`，在入口页里正常 `<link>` 即可。
5. **打包安装**：把整个插件目录压成 zip（zip 最外层是 `id/` 目录，别只压 `dist/`），然后任选一条路：拖进工作台任意位置 / 到「设置与控制」页手动安装 / 解压后把目录放进 `plugins/` / 在插件索引页点【在线安装】。装完打开 `/api/plugins`：`plugins[]` 里有你的 id 就成功了；`rejected[]` 会用中文写清哪条不合格。

目录长这样：

```text
com.example.card/
├── plugin.toml
├── LICENSE
├── README.md            # 可选
└── dist/
    ├── index.html       # entry.frontend 指向这里
    ├── plugin.js
    └── plugin.css       # 可选，与入口同目录
```

入口页最小写法（和官方占位插件同款）：

```html
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>我的题卡</title>
  <link rel="stylesheet" href="./plugin.css">
</head>
<body>
  <div id="root" hidden></div>
  <script src="./plugin.js"></script>
</body>
</html>
```

#### 2.3.2 plugin.toml 字段逐项说明

最小可用清单：

```toml
schema_version = "1.0"
id = "com.example.card"
name = "我的题卡"
version = "0.1.0"
api_version = "1.0"
kind = "renderer"
description = "一句话说明这个插件做什么，最多 200 字。"
author = "你的名字"
license = "AGPL-3.0-only"
slots = ["question.card"]
capabilities = ["question.render"]
permissions = ["questions:read"]

[entry]
frontend = "dist/index.html"
```

| 字段 | 必填 | 规则（写错会被拒装） |
| --- | --- | --- |
| `schema_version` | 是 | 固定 `"1.0"` |
| `id` | 是 | 反向域名，全小写，至少两段（如 `com.example.card`）；**必须与目录名一致** |
| `name` | 是 | 1–64 字，给人看的名字 |
| `version` | 是 | 语义化版本，如 `1.0.0` |
| `api_version` | 是 | `"1.x"` 形式；主版本不是 1 一律拒装 |
| `kind` | 是 | `renderer` / `importer` / `exporter` / `tool` |
| `description` | 是 | 1–200 字 |
| `license` | 是 | 只接受 `"AGPL-3.0-only"`；目录里还必须真有 `LICENSE` 文件 |
| `entry` | 是 | 表，只认 `entry.frontend`：包内相对路径，必须位于 `dist/` 下，且文件真实存在 |
| `slots` | 是 | 非空数组，取值 `question.card` / `question.detail` / `question.paper` / `answer.panel` / `stage.center`（v0.6.0，中央画布，见 §2.4）/ `sidebar.right`（右栏辅助面板，见 §2.9） |
| `capabilities` | 是 | 非空数组，取值 `question.render` / `question.import` / `question.export` / `question.edit`（v0.6.2 录题写入）/ `paper.generate` / `handout.render` / `bank.provider`（§2.6.1）/ `models.catalog`（§2.6.2）；`renderer` 必须含 `question.render` |
| `permissions` | 是 | 数组，可为空；取值 `questions:read` / `questions:write` / `assets:read` / `assets:write` / `storage:plugin` / `ai:invoke` / `export:file` |
| `author` | 否 | 字符串 |
| `ui` | 否 | 右侧面板控件声明（v0.5.5，见下）；只允许「文本 + 指令模板」，禁止 HTML/脚本；坏控件逐条丢弃，全坏回落到底座按能力生成的默认面板 |
| `stage` | 否 | 中央画布接管声明（v0.6.0，见 §2.4）；对象。写了 `stage` 就必须同时在 `slots` 里带上 `stage.center`，否则拒装 |
| `bus` | 否 | 事件总线订阅/发布白名单（v0.6.0，见 §2.5）；表。不写时按 subscribe 仅 `ui.params.changed`、publish 仅 `region.dock` 兜底 |
| `contributes` | 否 | 能力路由声明（v0.11.2，见 §2.14）；表，只认 `contributes.commands` 数组（≤32 条，每条含 `id`、`title`、`description`、`requires_user`、`params_schema`、`returns`，后四项可选）。坏条目**逐条丢弃**并进 `commands_rejected`，不拒装；`org.jiuzhang.*` 只能由官方插件声明；`requires_user: true` 表示执行前须用户当场确认；`params_schema` 是封口的 JSON Schema 保守子集，供调用方/AI 发车前校验参数 |
| `show_in_sidebar` | 否 | 布尔（v0.8.0）。缺省 `true`：插件在工作台左栏占一个入口。**显式填 `false`** 时不出现在左栏（仍可经对话工具、被其它插件调用或在「设置→插件管理与控制」里管理）——适合纯渲染/后台型插件不抢位。底座对插件的**启用/停用**是另一本账，落在本机 `data/plugin_state.json`，不属于清单 |
| `min_host_version` | 否 | 语义化版本字符串（v0.8.3）。声明本插件能跑的**最低底座版本**；【检查更新】时底座拿它与自身 `__version__` 比对，不够则该插件的更新被标为「需先更新底座」并保持原样不覆盖。**缺省视为不设限**。此字段只用于更新提示，底座**绝不**据此拒绝加载已装插件或远程禁用（§1.1） |
| `requires` | 否 | 字符串数组（v1.0.3，见 §1.8）。声明硬依赖的插件 id，如 `["org.jiuzhang.bank-engine"]`；全部依赖可用插件才启用，缺一个就 `enabled=false` 并给出人话原因。写坏（非数组、非法 id、自依赖、重复）直接拒装。依赖不校验版本、不联网 |
| `backend` | 否 | 表（v1.2.0，见 §2.2.1）：`module`（包内相对路径，缺省 `backend`）、`factory`（缺省 `create`）、`api_version`（只支持 `"1.0"`）。`backend/` 目录必须存在；存在 `backend/` 却不声明同样拒装。后端只准 import `jzo_plugin_sdk` / 标准库 / 三方库，出现 `import app` 即拒 |

> **最常见的坑**：`protocol`、`entry_url`、`assets` 是**宿主返回**的字段，不是 `plugin.toml` 的写法。清单里写它们不会被读取；照老教程写还缺 `schema_version` 和 `entry.frontend`，会被直接拒装。CSS 也不用登记，放 `dist/plugin.css` 并在入口页 `<link>` 即可。
>
> 想写 `importer`（让对话能读你自带的题库）：在插件根目录放 `seed/questions.toml`，一个 `[[questions]]` 数组，最多 200 题、文件不超过 2 MB，每题符合[题目契约](QUESTION_CONTRACT.md)，并在 `capabilities` 里声明 `question.import`。

**`ui` 字段（v0.5.5 右侧面板）**：顶层三键 `title`、`hint`、`controls`（`[[ui.controls]]` 数组），控件总数 ≤8。
- `select`：键为 `type`（`"select"`）、`key`、`label`、`options`（`[[ui.controls.options]]` 的 `value` / `label` 对）、`default`；`key` 匹配 `^[a-z][a-z0-9_]{0,15}$`，选项 ≤12，值与标签纯文本。当前值随对话 `context.ui.values` 注入模型，模型可用 `update_params` 代人切换——但人类手动改过的字段以人类为准。
- `button`：键为 `type`（`"button"`）、`id`、`label`、`command`；`command` ≤200 字，`{key}` 占位符在点击时替换为面板当前值，点击等于在对话区发送该指令。
- 不写 `ui` 时底座按 `kind`/`capabilities` 生成默认面板（导入类给年级/难度下拉 + 随机出题等按钮），保证右栏永远可操作。

#### 2.3.3 和宿主说话：消息协议

宿主把插件放在沙箱 iframe 里，双方只用 `postMessage` 交换三种消息：**宿主发请求，插件回响应；另外双方都可以发单向通知**。

请求（宿主 → 插件）：

```json
{
  "protocol": "jzo-plugin/1",
  "id": "本次请求的随机 id",
  "kind": "request",
  "method": "question.render",
  "payload": { "slot": "question.card", "question": { "id": "q_...", "stem": "题干" } }
}
```

响应（插件 → 宿主）——成功：

```json
{ "protocol": "jzo-plugin/1", "id": "原样带回", "kind": "response", "ok": true, "result": { "html": "<article>...</article>", "height": 96 } }
```

失败：

```json
{ "protocol": "jzo-plugin/1", "id": "原样带回", "kind": "response", "ok": false, "error": { "code": "INVALID_PAYLOAD", "message": "缺少 stem", "retryable": false } }
```

通知（双向，v0.6.0 新增）——单向、不带 `id`、不需要回复，收到就照做，**必须幂等**（同一事件重发不得产生副作用）。通知用 `event` 字段命名事件，不用 `method`：

```json
{ "protocol": "jzo-plugin/1", "kind": "notification", "event": "ui.params.changed", "payload": { "key": "difficulty", "values": { "grade": "高一", "difficulty": "基础" }, "by": "human" } }
```

宿主会发来的方法：

| method / event | kind | 插件要做什么 |
| --- | --- | --- |
| `plugin.activate` | request | 初始化，回 `{ "ready": true }`（可附 `plugin_id`、`api_version`）；`payload.slot` 为 `stage.center` 时表示接管中央画布，可以开始铺自己的整屏界面（§2.4）。**30 秒内必须回**，超时按插件故障处理 |
| `plugin.deactivate` | request | 清理定时器与监听，回 `{ "ready": false }` |
| `question.render` | request | 按 `payload.slot` 渲染 `payload.question`，回 `{ "html": "...", "height": 数字 }` |
| `theme.changed` / `locale.changed` / `question.updated` | request | 记下变化即可，回 `{ "accepted": true }`；不需要可忽略 |
| `ui.params.changed` | notification | 右栏面板参数变了（人改或 AI 改），按 `payload.values` 重绘自己；挂载时也会补发一次当前值 |
| `plugin.deactivate`（`payload.reason = "lru"`） | notification | 被 LRU 休眠前的尽力通知：宿主不等回复就摘 iframe，插件应把该保存的状态提前存好 |
| `plugin.suspend`（`payload.reason = "background"`） | notification | **只对清单里 `stage.weight = "light"` 的插件发**（军令 #16 模块三，§2.13）：该页签切到后台了，iframe 与 DOM 都还在，请自己把定时器、轮询、动画收起来；`requestAnimationFrame` 循环要停，别在看不见的页上白烧 CPU |
| `plugin.resume`（`payload.reason = "foreground"`） | notification | 与 `plugin.suspend` 成对：该页签回到前台，把刚才收掉的定时器/循环恢复原样。两条通知都可能因快速切页而紧邻到达，插件必须幂等 |

插件可以发给宿主的通知（只有白名单话题会被转发，见 §2.5）：

```json
{ "protocol": "jzo-plugin/1", "kind": "notification", "event": "region.dock", "payload": { "text": "已按高一 + 基础筛出 3 题" } }
```

完整的 `dist/plugin.js` 骨架（可以直接用）：

```javascript
(function () {
  "use strict";
  var PROTOCOL = "jzo-plugin/1";
  var params = {};           // 右栏面板当前值，由 notification 维护

  function redraw() {
    // 按 params 重绘自己的界面；同参数重复调用必须得到同样结果
  }

  function reply(target, id, result) {
    target.postMessage(
      { protocol: PROTOCOL, id: id, kind: "response", ok: true, result: result },
      "*"
    );
  }

  function fail(target, id, code, message) {
    target.postMessage(
      {
        protocol: PROTOCOL, id: id, kind: "response", ok: false,
        error: { code: code, message: message, retryable: false }
      },
      "*"
    );
  }

  function escapeHtml(text) {
    return String(text == null ? "" : text)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  window.addEventListener("message", function (event) {
    var msg = event.data;
    if (!msg || msg.protocol !== PROTOCOL) return;

    // 单向通知：不回复，但要幂等
    if (msg.kind === "notification") {
      if (msg.event === "ui.params.changed") {
        params = (msg.payload && msg.payload.values) || {};
        redraw();          // 重绘多少次结果都一样，才叫幂等
      }
      return;
    }
    if (msg.kind !== "request") return;

    if (msg.method === "plugin.activate") {
      return reply(event.source, msg.id, { ready: true, plugin_id: "com.example.card" });
    }
    if (msg.method === "plugin.deactivate") {
      return reply(event.source, msg.id, { ready: false });
    }
    if (msg.method === "question.render") {
      var payload = msg.payload || {};
      var question = payload.question || {};
      if (typeof question.stem !== "string") {
        return fail(event.source, msg.id, "INVALID_PAYLOAD", "题目缺少 stem。");
      }
      return reply(event.source, msg.id, {
        html: '<article class="my-card">' + escapeHtml(question.stem) + "</article>",
        height: 96
      });
    }
    fail(event.source, msg.id, "UNSUPPORTED_METHOD", "未实现的方法：" + String(msg.method));
  });
})();
```

五条硬规则：① 先校验 `protocol`，再按 `kind` 分流，不认识的消息直接丢弃；② 响应必须原样带回 `id`；③ 一律回 `event.source`，不要猜父窗口；④ 不认识的**请求**回 `UNSUPPORTED_METHOD`，不要静默吞掉；⑤ **通知**不回复、不报错，但必须幂等（宿主会重发，例如挂载时补发一次面板参数）。

#### 2.3.4 安全边界（宿主兜底，但你别踩线）

- **沙箱**：iframe 带 `sandbox`、无 `allow-same-origin`，插件拿不到宿主 DOM、Cookie、localStorage 或写令牌；与宿主只靠 `postMessage` 说话。沙箱为 `allow-scripts allow-modals`：`allow-modals` 只用来放行用户当场点击的 `window.print()`（Chromium 会静默丢弃缺该关键字的沙箱打印），插件不得拿 `alert` / `confirm` / `prompt` 当常规界面。
- **只读 `dist/`**：资源只从 `/plugin-assets/<id>/dist/...` 发出，只认 `.html` / `.css` / `.js` / `.svg` / `.png` / `.webp` / `.woff2`；包外路径、`..`、符号链接一律 404。
- **不能联网**：入口页 CSP 为 `default-src 'none'; script-src 'self' <底座源>; style-src 'self' <底座源>; img-src 'self' <底座源>; connect-src 'none'; base-uri 'none'; form-action 'none'`，`fetch` / `XHR` / 远程图片全被拦；图片只能用底座托管路径或 `asset://`。
- **返回值会被净化**：插件回传的 HTML 过宿主白名单，`<script>`、内联事件属性、`javascript:` 链接、远程样式与 `@import` 都会被剥掉。别依赖它们，写了也白写。
- **碰不到密钥与文件**：插件拿不到环境变量、模型密钥、数据库和文件系统；需要数据只能走宿主授权范围内的消息。

#### 2.3.5 当前进度（先说清楚，免得装完找不到）

`v0.6.0` 的工作台是四区 IDE 骨架，插件有两条可见路径：

1. **对话工具**：装好的插件出现在左栏插件区与 `/api/plugins`，`question.import` / `question.render` 进入对话工具表（说「拆分第一题」走的就是它），结果以 `ui_json` 富卡片回显在对话页签里；
2. **中央画布**：清单里声明了 `stage` 的插件（§2.4），被点击后在画布开一个沙箱 iframe 页签，收到 `plugin.activate`（`slot: "stage.center"`）后自己铺整屏界面，并可通过 `bus` 白名单往底栏/左栏/右栏推事件（§2.5）。

仍未接回的是**宿主逐题调度的 `question.card` 卡片位**——即宿主拿到一批题目后逐条下发 `question.render`、把返回的 HTML 净化后插进页面上的卡片位。随包示例 `org.jiuzhang.demo-bank`（v0.2.0）走的是第 2 条路径：它在画布里自己渲染题目列表，不依赖宿主逐题下发。按本节写好的插件届时接回卡片位无需改动。

---

### 2.4 舞台接管（Stage）：让插件占据中央画布（v0.6.0）

底座学 VSCode：**左栏、右栏、底栏永远归宿主**，只有中央画布可以被插件接管。画布顶部是一条 Tabs：

- `设置与控制台` 是唯一的**原生页签**（不进 iframe），带关闭叉；关掉后可从左栏底部入口重新打开。
  画布**不设兜底页**：所有页签关掉后中栏保持留白，宿主不塞任何占位文案，也不自动补页；
- 声明了 `stage` 的插件默认占**一个页签**（按插件 id 去重，重复点击只是切回）；若清单写 `"singleton": false`，重复点击会开出 `插件名 #2`、`#3`，各页签拥有独立 iframe 与独立 `plugin.activate`；
- 页签可关闭；关闭即停用并摘除 iframe。

清单里这样声明（完整示例见 [`examples/demo_plugin/plugin.toml`](../examples/demo_plugin/plugin.toml)）：

```json
{
  "slots": ["question.card", "stage.center"],
  "stage": {
    "region": "center",
    "mode": "takeover",
    "title": "示例题库",
    "priority": 10,
    "singleton": true
  }
}
```

| 字段 | 必填 | 规则 |
| --- | --- | --- |
| `stage.region` | 否 | 只认 `"center"`；写别的值等于没写（左/右/底栏不接受插件接管） |
| `stage.mode` | 否 | `embed`（默认，与其他页签共存）/ `takeover`（切到该页签即占满画布）/ `fullscreen`（额外隐藏左右栏与底栏，只看插件）。非法值回落 `embed` |
| `stage.title` | 否 | 页签标题，≤24 字，超长截断；缺省用 `name` |
| `stage.weight` | 否 | `light` / `heavy`（军令 #16 模块三），缺省 `heavy`，非法值回落 `heavy`。底座先归一后备消费：`light` 表示插件切后台时可浅休眠（收 `plugin.suspend`，见 §2.3.3），不占常驻 iframe 名额；`heavy` 计入「同时存活不超过 3 个」的 LRU 账 |
| `stage.priority` | 否 | −100…100，超出被夹紧。**v0.6.1 起真实消费**：插件页签按优先级从高到低排列（同优先级按打开先后），原生「对话」页签永远排第一；左栏插件列表也按同一数值排序。 |
| `stage.singleton` | 否 | 默认 `true`：同一插件只允许一个页签。填 `false` 时允许开多个页签（键为 `plugin:<id>#2`…，标题追加 `#2`），用于对照阅读、双栏组卷等场景。 |

硬约束：

- **写了 `stage` 就必须在 `slots` 里带上 `stage.center`**，否则拒装（报错原文含 `stage.center`），防止「有接管声明却没有插槽授权」这种假能力；
- 反过来只写 `slots: ["stage.center"]` 而不写 `stage`，按 `mode: "embed"`、`title = name` 兜底，不拒装；
- `fullscreen` 只切宿主的全屏标志位，**不会改写用户手动折叠/拖拽的偏好**：退出全屏后左右栏与四区尺寸原样回来；
- 页签数量不设上限，但**同时存活的重型 iframe 最多 3 个**（LRU，只数 `stage.weight = "heavy"` 的页签）：超出的按「最久未使用」休眠——宿主先发一条 `plugin.deactivate` 通知（不等回复），再摘掉 iframe，页签上标「休眠」。点回页签自动重挂并重新 `plugin.activate`。所以插件必须做到「随时可被摘掉、随时可重新激活」，别把状态只存在内存里指望它长命；`light` 页签不占这个名额、也不被摘文档，它走浅休眠（切后台收 `plugin.suspend`、回前台收 `plugin.resume`），详见 §2.13；
- 激活请求 30 秒不回、iframe 加载失败，页签就地显示故障说明与「底座仍可继续使用对话页」，不影响其他页签（§5.2）。

---

### 2.5 事件总线（HostBus）：跨区通信与发布白名单（v0.6.0）

宿主内置一条最小事件总线（`window.JzoBus`，约 130 行，零依赖）。它的职责只有一句：**让右栏的参数改动能找到中央画布里那个具体的插件，让插件的输出能找到底栏**。

话题语法：`^[a-z][a-z0-9_]*(\.[a-z0-9_*]+){1,3}$`（2–4 段小写点分，支持 `*` 单段通配与 `**` 多段通配）。单话题订阅者上限 32，总线保留最近 60 条事件留痕供排查。

宿主在用的话题：

| 话题 | 方向 | 载荷 |
| --- | --- | --- |
| `ui.params.changed` | 右栏 → 画布/插件 | `{ pluginId, key, values, revisions, by }`；`by` 为 `human` / `ai`，人类手改过的字段永远压过 AI 设定 |
| `layout.changed` | 分隔条 → 全局 | `{ by, pane, value, sizes }`；`by` 为 `drag` / `key` / `reset` / `restore`（刷新还原时发 `restore`，底栏据此不回写日志，免得刷屏） |
| `region.dock` | 插件/宿主 → 底栏 | `{ text, topic?, pluginId?, level?, tone?, detail? }`；`text` 截断 200 字，纯 `textContent` 落 DOM，不解析 HTML。**分级归档**：`level`（`note` / `info` / `system` / `warn` / `error`，兼容旧 `tone` 的 note·warn·error）为 `warn` / `error` 时，整行连同 `detail`（完整堆栈 / Response 原文）自动追加进【报错诊断】，普通提示进【运行日志】——不许只留一句干巴巴的 `Not Found` |
| `region.left` / `region.right` / `stage.selection` | 插件 → 宿主区域 | 预留：宿主接受但不解释内容，逐条记录到底栏 |
| `stage.tab.sleep` | 画布 → 内部 | `{ key, pluginId }`，休眠留痕 |
| `basket.changed` | 画布 → 内部 | `{ action, total, pluginId }`；题篮被插件增删后广播，组卷/讲义插件可据此刷新（v0.6.1）。`action` 为 `add` / `remove` / `clear`。 |
| `editor.collect_files` | 插件 → 宿主 → 画布插件 | `{ pluginId, raw: { files } }`；插件把收到的文件转交宿主，宿主只投递给**画布页签**那个实例（军令 #27）。用途：同一插件的辅助栏实例与画布实例是两张 iframe，文件要落到画布的收集筐只能走宿主中转。 |
| `editor.canvas_state` | 画布插件 → 宿主 → 辅助栏面板 | `{ pluginId, raw: { hover?, scroll? } }`；宿主只投递给**右栏面板**那个实例（军令 #29）。`hover` 是悬停题号（-1 表示移开），`scroll` 表示画布正在滚。用途：录题工作台的画布与辅助栏是两张 iframe，呼吸灯与批次折叠这类跨帧联动只能走宿主中转。 |
| `editor.dup_review` | 辅助栏面板 → 宿主 → 画布插件（及反向收窗） | `{ pluginId, from:"panel", phase:"open", report }` 或 `{ pluginId, phase:"closed" }`；宿主只投递给**同一插件的**另一帧（军令 #31）。`report` 就是 `GET /api/pending/items/{id}/duplicate` 的整份出参，带 `incoming` / `existing` 两份题目文档。用途：查重命中后的对比浮层必须画在**画布**那帧——辅助栏按军令 #23 绝不放渲染预览，而这一窗要比的是渲染结果。 |
| `editor.clean_review` | 辅助栏面板 → 宿主 → 画布插件 | `{ pluginId, open, key, sections }`；`sections` 每段带 `field`（`stem` / `solution`）、`label`、清洗前后两段正文（`before` / `after`）、`changed` 与命中的 `rules`，`open:false` 表示收窗。宿主只投递给**录题插件的画布帧**；画布不在场时宿主直接回投 `editor.clean_review_state`（军令 #31 · 4.3）。用途：LaTeX 清洗不许「点一下就覆盖中栏源码」，先看对照、逐段点【采用替换】才回填。 |
| `editor.clean_review_state` | 画布插件 → 宿主 → 辅助栏面板 | `{ pluginId, key, phase, reason }`；`phase` 取 `opened` / `closed` / `tab_not_live`。面板据此决定四颗采用/放弃钮是否可点：画布页签不在场或 2 秒没回执就降级为「只报摘要、按钮锁死」，**绝不静默直填**（军令 #31 · 4.3）。 |

插件侧的发布白名单在清单 `bus` 字段里声明：

```json
{ "bus": { "subscribe": ["ui.params.changed", "stage.tab.activated"], "publish": ["region.dock"] } }
```

| 字段 | 规则 |
| --- | --- |
| `bus.subscribe` | 只接受宿主已定义的入站事件，未定义项逐条丢弃；缺省 `["ui.params.changed"]`。当前全集（#29 补齐，#31 增 `editor.dup_review`，4.3 增 `editor.clean_review` / `editor.clean_review_state`）：`ui.params.changed` / `layout.changed` / `stage.tab.activated` / `stage.tab.opened` / `stage.tab.closed` / `stage.tab.sleep` / `stage.selection` / `theme.changed` / `question.updated` / `system.question_updated` / `basket.changed` / `plugin.updated` / `panel.button.click` / `editor.apply_patch` / `system.open_editor` / `system.pending_updated` / `editor.collect_files` / `editor.canvas_state` / `editor.dup_review` / `editor.clean_review` / `editor.clean_review_state` |
| `bus.publish` | 只接受 `region.dock` / `region.left` / `region.right` / `stage.selection` / `editor.collect_files` / `editor.canvas_state` / `editor.dup_review` / `editor.clean_review` / `editor.clean_review_state`；**`layout.*` 与 `ui.params.*` 永远发不出去**——插件不许反过来改宿主布局或伪造面板参数；缺省 `["region.dock"]` |
| 条目总数 | ≤12（`_BUS_MAX_TOPICS` 单源，判据只认这个常量），超出的截断；整个 `bus` 写坏（不是对象）时按缺省值兜底，不拒装 |

插件发事件的实际写法就是一条通知（见 §2.3.3）：`{ kind: "notification", event: "region.dock", payload: { text: "..." } }`。宿主收到后先查白名单，不在名单里的**丢弃并在底栏写明「想发未授权事件 xxx，已丢弃」**——不静默、不抛错、不断链。

订阅者异常彼此隔离：任何一个处理函数抛错都不会中断其余订阅者，宿主只在底栏记一笔。这条与「插件坏了，底座还能用」是同一件事的两个方向。

---

### 2.6 插件数据通道（Host API 转发，v0.6.1；写入通道 v0.6.2）

插件在沙箱里拿不到数据库、文件系统与写令牌（§2 铁律）。需要题库/题篮数据时，插件向宿主发一条 **request**，宿主查完再回 **response**：

```js
// 插件 → 宿主
{ protocol: "jzo-plugin/1", id: "p1_x8", kind: "request",
  method: "bank.list", payload: { grade: "高一", page: 1, page_size: 12 } }

// 宿主 → 插件
{ protocol: "jzo-plugin/1", id: "p1_x8", kind: "response", ok: true,
  result: { items: [...], total: 0, page: 1, page_size: 12, total_pages: 0 } }
```


> **2026-12-15 精简**：官方插件零调用的 Host API 方法已从宿主中继与白名单移除：
> `bank.random` / `bank.create` / `bank.delete` / `bank.review` / `bank.topic_notes` / `bank.sources` / `bank.topics` / `bank.engine_exam_points` /
> `basket.add` / `basket.active_add` / `meta.scenes` / `meta.tags` / `meta.tag_remember` / `pending.reidentify` / `pending.reidentify_spans` /
> `agent.refine` / `plugins.list` / `workspace.state` / `plugin.install_url` / `stage.open_editor` / `norm.*`。
> 写题走 `bank.engine_create` / `bank.update`；第二批同时退役了无前端入口的旧兼容 HTTP 面（大纲/教研笔记/待审/随机一题/
> 旧新增与删题/一题多卷来源列表/`POST /api/basket`/旧字典单行与引用 GET），详见 `API_REFERENCE.md` 顶部变更说明。
> 引擎内部 provider 能力 `question_sources` 与 `update_question(sources=...)` 保留给查重池合并追加来源。
>
> **2026-12-24 组卷排版 v2.0.0 恢复/新增**：`basket.add` 与 `POST /api/basket` 随组卷左栏入篮恢复（上表精简记录中的 `basket.add` 退役作废）；
> `bank.list` 恢复 `textbook`/`chapter`/`topic`（知识点即考点，任一关联命中即算）并新增 `grade`/`rules`（≤8 条多条关键词条件）与空格多词 AND、`#题号`；
> 新增 `bank.paper_catalog`（筛选级联）、`paper.*`（组卷后端配置/记录/预览/导出）与 `ai.complete`（仅 `ai:invoke`，复用 AI 配置中心）。

| 方法 | 用途 | 关键约束 |
| --- | --- | --- |
| `bank.list` | 分页取题 | `grade` / `difficulty` / `type` / `module` / `chapter` / `textbook` / `topic` / `rules` / `q` / `page` / `page_size`；`page_size` ≤100，搜索词 ≤100 字；`q` 空格多词 AND、`#题号`；`rules` 为 `{field,operator,keyword}` ≤8 条；面板的展示值「全部」由宿主翻译为「不过滤」 |
| `bank.paper_catalog` | 组卷筛选级联目录 | 只读；教材册次 / 章节 / 章节知识点 / 知识点 / 题型 / 难度 / 年级 / 模块 |
| `bank.search` | 公共题库只读检索（活跃 provider） | 与 `bank.get` 共用 `sharedBase`，按当前活跃 provider 查 `/questions`；参数同 `bank.list`（`q` / `grade` / `difficulty` / `type` / `module` / `chapter` / `textbook` / `page` / `page_size`）；供没有自有库的页签（如讲题台）选题，只读、不改任何题库 |
| `bank.stats` | 年级/难度/题型/章节计数 | 只读 |
| `bank.get` | 单题全文 | `id` 必须匹配 `^[A-Za-z0-9_-]{1,80}$` |
| `bank.update` | 修改一道题 | 需 `questions:write`；`payload.sources` 给了就整组重挂（空数组只留主来源），`question.source: null` 清空主来源；其余口径见 `API_REFERENCE.md` §2.7 |
| `basket.list` | 读题篮 | `expand: true` 时附带题目全文 |
| `basket.add` | 加入题篮 | 需 `questions:write`；`question_id` 必须在活跃题库存在；同题幂等；`plugin_id` 由宿主按页签代填 |
| `basket.remove` | 移除一题 | 需要题目 id |
| `basket.clear` | 清空 | 无参数 |
| `paper.config_load` / `paper.config_save` | 组卷配置与我的模板 | 工作区 `paper_gen_config.toml`；写走令牌 |
| `paper.records_list` / `paper.records_get` / `paper.records_save` / `paper.records_delete` | 试卷记录 | 每卷一份 `paper_gen_record_<id>.toml`；写走令牌 |
| `paper.preview` | XeLaTeX 成品预览 | 写令牌；返回 `preview_id` 与页面尺寸；页面图走 `/api/paper-gen/preview/<id>/pages/N` |
| `paper.export` | 导出并宿主侧下载 | 目标：学生/解析/原位/集中答案/答题卡 PDF、TeX 源码包、Word、一键打包；二进制由宿主落盘 |
| `paper.pandoc_status` | pandoc 探测 | 只读 |
| `ai.complete` | 最小通用 AI 对话 | 仅 `ai:invoke`；写令牌；复用 AI 配置中心「解题→元数据→首个可用账号」或预置档；未配置回 400 人话 |
| `asset.upload` | 上传框选/切出的题目配图（军令 #13） | 需 `assets:write` 权限；`payload.data_url` 只接受 PNG / JPEG / WebP 的 base64 data URL，解码后 ≤8 MiB；文件名由底座生成，返回 `{id, uri, mime, bytes, sha256}`，`uri` 可直接写进 `\includegraphics{...}` 与 `images[].uri` |
| `text.clean_latex` | 脏 LaTeX 规则清洗（军令 #21） | `payload.text` ≤20000 字，超长直接回 `BAD_REQUEST`，**不截断**；返回 `{ok, text, changed, rules[], options[]}`。底座实现只有 `app/core/content/question_parser.py` 的 `clean_dirty_latex` 一处：定界符、等价记号、`\displaystyle`、`\fillin`、文本宏转 Markdown、列表与 `choices` 环境；同一输入永远同一输出，不调模型、不碰题库 |
| `layout.model_status` | 本地 YOLO 模型仓库快照 | 只读；返回 `{hardware:{ready,providers,gpu,hardware_label}, models:{...}, download}`，`models` 的键按插件目录 `model_config.toml` 实际配置的型号返回（当前发行只有 `full`）。不出网、不碰库，插件据此决定是否弹下载窗与播报哪一路硬件 |
| `layout.model_download` | 按需下载本地 YOLO 模型 | 需 `questions:write`；`payload.kind` 只认 `model_config.toml` 已配置的型号（当前发行只有 `full`），未配置的型号直接回 400，下载地址只来自该文件的镜像，**请求体不能带 URL**；必须由界面点击发起，禁止启动时自动拉取；先写 `.tmp`，只有大小达到 `min_bytes` 且与 `Content-Length` 一致才原子改名为 `.onnx`，半截文件直接丢弃；后台线程落盘到当前工作区 `plugins/org.jiuzhang.editor/models/`，失败零残留。模型目录与 `.onnx` 等后缀一律不进插件发行包（打包硬上限 10MB） |
| `dict.catalog` | 字典导航分类目录 | 只读**插件清单贡献的** `contributes.dict_panels`：按启用插件的贡献逐个取 `catalog_url` 并合并返回分类键、标题、说明与表清单；不碰库、不出网 |
| `dict.open` | 把某张字典表原地铺进当前画布 | `payload.category` 只认当前目录里已知的分类键，`payload.table` 可选、给了就必须是该分类下的表名（缺省取该分类第一个二级标签）。宿主在**当前页签面板内**叠一层该分类所属插件声明的 `page_url`（附 `?embedded=1&cat=…&sub=…`），**不新开画布页签**；再点同一枚标签即收起该层、画布回到原插件。返回 `{key, title, active, category, table}`，`active=false` 表示本次是收起。插件不能传 URL，也拿不到字典页 DOM |

安全边界：

- **插件身份只来自页签**：宿主用 `tab.plugin.id` 拼接口，插件在 payload 里自报 `plugin_id` 一律忽略，防止 A 插件读 B 插件题库；
- 写令牌由宿主代取（`/api/settings`，一次性），只放进宿主发出的请求头，**插件永远看不到令牌**；
- 每次调用限流 80 次 / 10 秒 / 页签，单次转发 20 秒超时；超限回 `RATE_LIMITED`，不会把本机 SQLite 打满；
- 方法白名单之外一律回 `UNSUPPORTED_METHOD`，插件无法借宿主访问任意 URL；
- `text.clean_latex` 是**任何插件**都能用的确定性工具，不属于智能体专属那排，也不需要 `ai:invoke`；
- **智能体专属的那一排**（`ui.params.set` / `editor.apply_patch` / `ai.center` / `ai.account_*` / `ai.assign` / `ai.models` / `ai.recognize` / `ai.complete`）除白名单外还要查页签插件清单里的
  `ai:invoke` 权限，未声明一律 `PERMISSION_DENIED`——助手插件的完整边界见 §2.10；
- 写入类方法（`bank.update` / `bank.engine_create` / `asset.upload` / `pending.*` 写）在宿主侧先查页签插件的 `permissions`，未声明 `questions:write` / `assets:write` 直接回 `FORBIDDEN`，不进入后端。

当前使用方：[`org.jiuzhang.bank-engine`](../plugins/org.jiuzhang.bank-engine/plugin.toml) 是题库三合一包——同时声明 `bank.provider` / `bank.dict` / `question.render`，承接 `/api/bank/*` 全部读写、字典页 `/bank-console` 与左栏看板，另对外声明两条只读数据命令；纯净发版只随包冻结 `schema.sql`，不携带真题，见 ADR-003；[`org.jiuzhang.editor`](../plugins/org.jiuzhang.editor/plugin.toml) 经 `bank.engine_create` / `bank.update` 写入新题与多来源、经 `asset.upload` 落地框选或本地上传的配图，并经 `text.clean_latex` 调用底座统一清洗（【清洗当前题 LaTeX】按钮，辅助栏 `#epAiClean`）。后续组卷、讲义插件复用同一通道，不新增协议。

#### 2.6.1 题库 provider 可替换（v0.8.2，军令 #20 拆分后）——底座不写死存储引擎

官方引擎 `bank-engine` 只是**默认的**题库 provider，不是唯一的。任何第三方插件只要满足三条，就能被底座当作活跃题库使用：

1. **清单声明能力** `capabilities: ["bank.provider"]`，并在 `permissions` 里声明 `questions:read`（要接受写入再加 `questions:write`）；
2. **实现标准读方法**：`bank.list` / `bank.stats` / `bank.get` / `bank.update`，出参结构必须逐字符合 Question dataclass 契约（含 `id` 全局身份、Markdown + LaTeX 文本、`extensions` 反向域名键）；
3. **不越界**：数据只经 Host API 与总线进出，插件不得直连数据库、文件系统、环境变量或密钥（AGENTS 铁律二）。

路由口径（缺一即违规）：

- **谁在用**：宿主（`static/js/stage.js`）启动时向 `GET /api/bank/provider` 取「当前活跃 provider」，把 `bank.get` / `bank.update` 等**跨页签共享**的通道指向它；`bank.list` / `bank.stats` 与题篮仍按**页签自己的 plugin.id** 走 `/api/bank/plugins/{plugin_id}/…`。
- **谁在选**：活跃 provider 落在本机 `data/workspaces/<id>/bank_provider.json`（按工作区隔离）；界面切换入口已于 2026-12-15 随无调用路由一并退役。旧版 `org.jiuzhang.core-bank` 的配置在引擎已安装时自动映射为 `bank-engine`，读取结果带 `migrated_from` 如实回报。
- **怎么选得上**：被设置的 id 必须**已安装**且**声明了 `bank.provider` 能力**，否则底座拒绝写入并回 400；读取时若配置的 provider 已卸载或不合规，**回退默认 provider 并如实回报 `fallback_reason`**——「插件坏了，底座还能用」（AGENTS §2）。
- **不许写死**：底座与插件代码里不得出现官方题库插件 id 作为路由目标（打包/索引/测试夹具除外）。默认值只允许出现在 `app/core/bank_provider.py` 的 `DEFAULT_PROVIDER_ID` 与 `LEGACY_PROVIDER_IDS` 两处；录题画布不设默认 id，一律按插件清单能力（`question.edit`）解析，解析不到就显式报缺，不猜。
- **契约不变**：换 provider 不换协议。`question.json` 是唯一标准结构（§2.5 与 AGENTS §3），provider 私有数据只能写进 `extensions`，底座不解释。

> **当前边界（如实说明，别当已交付）**：官方 provider 的存储层仍是 v0.6.3 冻结的 7 张关系表 + 两张版本表，`app/core/bank.py` 的结构守卫按 `bank/schema.sql` 校验。第三方若要用 JSON / MySQL / 自研结构**服务同一套 `bank.*`**，还缺一个 provider 反向 RPC 运行时（§2.2 数据源插件的预留位，与 §6.1「后端插件运行时」同源）；在那之前，可替换的是**路由与身份**，不是**存储引擎本身**。

#### 2.6.2 模型目录归插件（models.catalog，2026-11-19 配置归插件卡）——底座不写死模型名单

模型清单、三态判定规则、人话说明、显存门槛与勾选语义是**插件财产**，不是底座业务：

1. **清单声明能力** `capabilities: ["models.catalog"]`，并在插件根目录随包发行 `catalog.toml`（`[[entries]]` 数组＋`vram_note`/`[[vram_tier]]`）。目录随插件更新**整份覆盖**＝清单可更新；老师的勾选偏好 `model_prefs.toml` 是教师财产，升级时保留（与 `models/` 权重同口径）。
2. **底座只做通用规则解释器**：每条 entry 声明 `rule`，取值 `import_probe` / `weight_present` / `task_assign` / `mineru_local` / `vlm_local` / `vram_gate` / `blocked` 七种＋参数；三态（ready/degraded/blocked）与人话文案全部来自目录数据。底座不认识某条 rule 时判 blocked 并明说「底座不认识这条规则，请更新底座」，绝不静默。
3. **路由按声明找提供者**：底座按 `models.catalog` 能力发现已启用插件，读其安装目录 `plugins/<id>/catalog.toml`；目录缺失或损坏＝空目录，引擎下拉只剩 auto。版面/识别的具体档队列（`plan_layout`/`plan_recognize`）、旧名兼容（`aliases_layout`/`aliases_recognize`）与路由人话注记（`route_note_layout`/`route_note_recognize`）同样由目录声明，底座只认步骤实现名（python/yolo/cloud/ocr/local/ai/mineru/mineru_local/vlm_local），不认模型 id。
4. **勾选代笔只写请求插件自己的目录**：`models.prefs_save` 按页签 `plugin.id` 落盘，未声明 `models.catalog` 的插件回 FORBIDDEN（宿主 relay 与后端双重校验）；写令牌鉴权不变。`data/` 全树不得出现 `model_prefs.toml`。
5. **三态规则是通用契约留底座**：Python 录题路由同步要用三态闸口，问不了沙箱 iframe，所以规则解释器与闸口（`_gate` 不静默）留在底座；模型清单/说明/门槛/勾选全归插件 catalog＋prefs。
6. **自动分流与重认取席也归目录（T6）**：catalog 可带 `[auto]` 段（`image_seat`/`text_formula_seat`）声明自动分流的默认座；老师在配置页「自动分流默认」改座经 `models.prefs_save` 落 `auto_image_seat`/`auto_text_formula_seat`（选「自动」沿用 `[auto]`）。entry 可声明 `capability = "formula"`：不进识别下拉，只供审核重认与组合路公式座取席。默认座未就绪＝显性失败清单＋人话引导，绝不静默换座。配套宿主转发：`models.vlm_status`（只读安装进度）/`models.vlm_install`（点击发起，写令牌＋questions:write）/`pending.return_batch`，实现在 `static/js/stage_relay_t6.js`（审核重认 `pending.reidentify` 已于 2026-12-15 退役）（整块下架：删该文件＋workspace.html script 行＋stage.js 两处点名）。

### 2.7 多版本教材与考点并集（v0.8.2 地基）

主公定调的终极架构：**一个老师的题库要同时挂多套教材目录**。三条硬规则，存储层已把不变量钉进 CHECK：

1. **考点表是并集**：`topics` 里层别为 `tp_kx` 的考点节点**不属于任何教材版本**——
   `ck_topics_taxonomy_shared CHECK (substr(id,1,5) <> 'tp_kx' OR textbook_id IS NULL)` 直接拒掉「把考点绑版本」。
   谁有新考点，就往这个池子里加；**同一考点全库只有一行**。
2. **大纲树是子集视图**：`textbooks` 一行一个教材版本（人教A版 / 苏教版 / 北师大版…），
   `topics` 里 `tp_bo` / `tp_ch` / `tp_se` 是**版本目录节点**，必须带 `textbook_id`；
   左侧大纲树按版本取，取到的就是该版本的子集，不是全库。
3. **跨版本靠映射表**：`node_topic_map(outline_node_id, topic_id, textbook_id, sort_order)` 是
   「版本目录节点 → 考点」的多对多。同一考点可以同时出现在人教A版第三章和苏教版第五章下；
   题目本身**一行都不复制**——题目只经 `question_topics` 指向考点，换版本不改题目、不改题-考点关联。
   两条 CHECK 把方向钉死：`outline_node_id` 只许 `tp_bo/tp_ch/tp_se`，`topic_id` 只许 `tp_kx`。

**接入第二个教材版本的正确姿势**（苏教版来了该做什么，只此一条路）：

```sql
INSERT INTO textbooks (id, name, publisher, edition, is_default, created_at, updated_at)
     VALUES ('tb_xxxxxxxx', '苏教版', '江苏教育出版社', '', 0, …);   -- ① 只加一行版本
INSERT INTO topics (id, parent_id, textbook_id, name, path, …)              -- ② 只加它自己的
     VALUES ('tp_boYYYYYYYY', NULL, 'tb_xxxxxxxx', '必修第一册', …);        --    目录节点
INSERT INTO node_topic_map (outline_node_id, topic_id, textbook_id, sort_order, created_at)
     VALUES ('tp_boYYYYYYYY', 'tp_kx…', 'tb_xxxxxxxx', 0, …);               -- ③ 指向既有考点
```

**禁止**：复制考点节点、给考点填 `textbook_id`、把题目按版本再录一遍、
在 `node_topic_map` 里挂「章→章」「节→节」这类非考点目标（CHECK 会拒）。

**结构版本与升级**：`PRAGMA user_version = 2`。老库（v0.6.3 七表）由底座首启就地升级
（`app/core/bank.py` 的 `upgrade_structure`），也可离线跑 `tools/migrate_bank_v082.py --apply`；
升级前自动落 `<库名>.pre-v082.bak` 备份，自检（行数 / 外键 / 完整性 / 并集不变量 /
映射可还原原树 / 映射行数对账）不过就整事务回滚。`topics` 用「建新表搬数据」而不是
`ALTER ADD COLUMN`——ALTER 加不上 CHECK，那样新建库有不变量、迁移库没有，一份代码面对两套结构必出错。

**展示口径**：多教材版本的地基由本节表结构承载；宿主 `bank.topics` 通道已随 2026-12-15 精简退役
（无前端入口），后续如需多版本大纲 UI 再按新通道设计，本轮不假装 UI 已就绪。

---

### 2.8 AI 开发铁律与第三方插件模板（2026-10-23 军令 #06）

第三方老师将普遍用 AI 代写插件。为让 AI 一次生成**不破坏底座架构**的代码，本节把插件契约压成
六条可逐字转述给大模型的**铁律**，并提供模块化多文件模板 [`examples/template-plugin/`](../examples/template-plugin/)
（打包产物 `examples/template-plugin.zip`，重打包脚本 `examples/build_template_plugin.py`）。
可直接复制给任何大模型的完整提示词见 [README.md「如何用 AI 开发九章算子插件？」](../README.md)。

| # | 铁律 | 契约依据 |
| --- | --- | --- |
| 1 | **严禁点对点耦合**：插件之间不直接调用、不共享全局状态、不互相找 iframe，所有跨插件通信必须且只能经底座中转——状态广播走事件总线，点名做事走能力路由字典（`command.list` / `command.execute`，§2.14）；第三方不得占用 `org.jiuzhang.*` 命令命名空间 | §2.5、§2.14、AGENTS 铁律二 |
| 2 | **数据读写走宿主 API**：严禁插件直连底座数据库/文件系统/环境变量/密钥，题库数据只能经 `bank.*` / `basket.*` 请求-响应通道换取；注意**公共真题库**（`bank.get` / `bank.update` / `bank.engine_create` / `bank.engine_meta` / `bank.engine_knowledge`）与**插件自带库**（`bank.list` / `bank.stats`，需随包放 `bank/schema.sql`）是两类通道 | §2.6、§2.3.4 |
| 3 | **状态同步走事件总线**：改状态必须经 `kind:"notification"` 广播，事件名必须在清单 `bus.publish` 白名单内；严禁调用其他插件函数、严禁伪造 `ui.params.*` / `layout.*` | §2.5 |
| 4 | **UI 隔离在沙箱 iframe**：视图封闭在专属沙箱内，严禁越权操作父窗口 DOM/Cookie/localStorage；与宿主唯一通道是 `window.parent.postMessage` | §2.3.4 |
| 5 | **环境依赖只用原生 JS/CSS**：严禁引入重型前端框架与 CDN 资源（CSP `connect-src 'none'` 会拦死远程加载），公式一律 Markdown + LaTeX | §2.3.4、AGENTS §4 |
| 6 | **单文件不得超过 1000 行**：JS 按职能拆成 `ui_xxx.js` / `core_xxx.js`（见 §2.8.1），CSS 按域拆成多份（见 §2.8.2），渲染一律数据驱动（公共资产 `/static/common/ui_reactive.js`，见 §2.8.3） | §2.8.1、§2.8.2、§2.8.3 |

**请求封包 `id` 的形状（2026-10-23 真机取证补上的硬约束）**：宿主在消息入口用
`^[A-Za-z0-9_-]{1,80}$` 校验 `kind:"request"` 的 `id`，**不匹配的请求不转发到数据通道**，
而是当场回一条 `ok:false` + `code:"BAD_REQUEST_ID"` 的同 id 回执，并在底栏「输出日志区」记一笔
`plugin.error`（v0.8.3 军令 #07 批复 2 之前的旧行为是整体静默丢弃，开发者只能干等插件自己的超时）。
因此插件不得拿带点号的插件 id 当请求 id 前缀（`org.example.template_1` 这类写法历史上一发出海即沉）；
官方插件与模板统一用 `"p" + 自增序号 + "_" + Date.now().toString(36)`。
插件侧仍必须为每个请求设超时并给出可读提示，不得静默吞掉。

**`engine.host_version`（模板新增的可选声明块）**：模板清单带 `"engine": {"host_version": "1.0.0"}`，
表示「本模板按哪一版底座的契约生成」，供 AI 与人工对照用；**底座更新检查消费的仍是顶层
`min_host_version` 字段**（§1.7 裁决 2 的兼容校验，§2.3.2 字段表）。两者值可以相同，但语义不同：
`engine.host_version` 是参照说明，`min_host_version` 是硬约束声明。底座对 `engine` 块不解释、不校验、
不据此拒绝加载（§1.1 防跑路红线同样适用于这个新字段）。

模板 zip 必须与官方占位包一样通过全套 `validate_plugin` 契约（`tests/test_plugin_install_url.py::
OfficialIndexFileTest::test_03c_template_plugin_zip_passes_full_plugin_contract` 钉死），
请求 id 过守卫由 `test_03d_template_request_id_passes_host_message_guard` 钉死，
真机链路（左栏入口→沙箱页签→activate 回执→宿主 API 往返→`region.dock` 落底栏→坏 id 当场回执与底栏记账）由
`tools/template_plugin_probe.py` 取证：2026-10-25（军令 #20 拆分后复跑）模板在
带 `bank-engine` 引擎的隔离工作区里跑黄金路径 **18/18**，沙箱内实测取题与渲染全通；
且不进 dist 发放包（`build_release.bat` 的 `/XF` 排除，胖仓库红线）。

#### 2.8.1 JS 按职能拆文件（2026-11-01 终极军令任务五，长期铁律）

**任何插件目录下的单个 JS 文件不得超过 1000 行**（`dist/` 与 `src/` 都算，注释与空行一并计入）。
超了就按**职能**切成小文件，一条文件只讲一件事：

| 前缀 | 装什么 | 例 |
| --- | --- | --- |
| `plugin.js` | 启动与装配：取 DOM 引用、建 ctx、接线事件、把各模块实例拼起来 | 官方录题器就叫这个名字 |
| `core_xxx.js` | **不带 DOM** 的纯逻辑：协议封装、状态机、数据整形、缓存与节流 | `core_bus.js`、`core_tabs.js`（宿主侧同名规范） |
| `ui_xxx.js` | 只管「数据 → DOM」：渲染函数、事件到状态的映射、样式类名切换 | `ui_capsule.js`、`ui_breath.js` |

拆法固定为**工厂 + 上下文**，不许把内部变量挂到 `window` 上共享：

```js
// ui_xxx.js —— 只吃 ctx，只认数据，不认别人的私有状态
(function (global) {
  "use strict";
  function create(ctx) {           // ctx 由 plugin.js 装配好传进来
    var ui = global.JzoReactive.reactive({ open: false });
    JzoReactive.watch(function () { ctx.root.setAttribute("data-open", String(ui.open)); });
    return { ui: ui, toggle: function () { ui.open = !ui.open; } };
  }
  global.JzoXxx = { create: create };
})(window);
```

`plugin.js` 按次序 `<script>` 引入（沙箱没有模块加载器，也不许自造），加载次序即依赖次序：
公共资产 → `core_*` → `ui_*` → `plugin.js`。

**为什么要钉死这条**：录题器曾经一份 `plugin.js` 写到 5800 行，AI 一次改不动、人眼一次看不完，
改一处牵连八处，探针失败只能整文件回滚——文件体积就是回归成本的上界。

#### 2.8.2 CSS 按域拆文件

**单个 CSS 文件同样不得超过 1000 行**，按**域**切开，域的名字要对得上界面区块，不许留一份
「什么都往里塞」的 `plugin.css`：

- 官方录题器的分法：`layout.css`（骨架与三区几何）/ `panel.css`（辅助栏控件）/ `effects.css`（灯、闪烁、过渡）。
- 每个文件顶部一行注释写清「本文件管哪一块」；选择器不跨文件重复定义同一条属性，
  后加载的文件只许补充，不许靠加载次序打架。
- 变量一律集中在骨架文件的 `:root`，别处只引用不重定义。

#### 2.8.3 公共资产：`/static/common/`

底座随包发一份公共资产目录 [`static/common/`](../static/common/)，插件沙箱直接用宿主源引用
（沙箱 CSP 的 `script-src` 已授权宿主自身的源，见 §2.3.4）：

```html
<script src="/static/common/ui_reactive.js"></script>
```

- `ui_reactive.js`：约 110 行的微型响应式引擎（`Proxy` + 微任务），**所有插件的数据驱动渲染都走它**，
  插件里不许再各存一份副本，也不许自造第二套「改数据要手写 DOM」的土办法。
- 用法：`var ui = JzoReactive.reactive({...})`，`JzoReactive.watch(render)` 登记渲染函数，
  事件处理器**只改数据**，伸手改 DOM 的活儿全交给 watch。同一轮里的多次赋值只渲染一次。
- 公共资产只有底座能改；插件**不得**向 `/static/common/` 写入，也不得假设它是同源可枚举目录。
- 模板 `examples/template-plugin/` 已把它作为标配带进骨架，新插件从模板起步就自带数据驱动。

### 2.9 右栏辅助面板（sidebar.right，2026-10-24 军令 #13；主权交替由军令 #15 重定）

右栏**默认折叠，没有固定住户**。它是底座提供的空容器：业务插件声明 `"slots": ["sidebar.right"]` 后，
**只有当它自己是当前画布页签时**才接管右栏；切走该页签，面板随之卸载——**没有插件认领时插槽不隐藏**，
兜底是一块可读说明（「当前页签没有右栏面板」），绝不把右栏留成白屏，也绝不复活底座私有的业务 DOM。
字典维护导航就是三合一题库包 `org.jiuzhang.bank-engine` 自己的 `sidebar.right` 面板，底座壳里不写死这份 UI。

```json
{
  "id": "org.example.inspector",
  "slots": ["sidebar.right"],
  "capabilities": ["question.render"],
  "permissions": ["questions:read"],
  "entry": { "frontend": "dist/index.html" }
}
```

契约：

- **接管者只认当前画布页签**：`claimant(plugins, activePluginId)` 只在「当前激活的画布页签所属插件」里找
  认领者；其他插件即使声明了 `sidebar.right` 也不参与。页签切换（`stage.tab.activated` / `stage.tab.closed`）
  触发 `JzoContextPanel.sync()` 重挂，右栏主权跟着画布走。
- **没有固定住户**：没有认领者时插槽显示 `.ws-context-slot-note` 兜底文案，不隐藏、不白屏；
  同一个插件可同时声明 `stage.center` 与 `sidebar.right`，按 `plugin.activate` 的 `slot` 各自渲染。
- **隔离与协议不变**：面板同样是 `sandbox="allow-scripts allow-modals"` 的沙箱 iframe（不透明源），
  走 `jzo-plugin/1`；挂载后宿主发 `plugin.activate`，payload 为 `{"slot": "sidebar.right"}`，
  插件照常回 `{ready: true}`。
- **Host API 与画布页签完全一致**：`bank.*` / `basket.*` / `draft.*` 都可用，写操作仍由宿主代持
  一次性令牌，插件看不到令牌；`bus.publish` 白名单同 §2.5（`region.right` 专供向本栏投递文本）。
- **激活失败要能退回**：`plugin.activate` 超时或报错时，宿主记录 `context.panel.error` 并卸载该认领者、
  显示兜底说明，绝不把右栏留成白屏。
- **尺寸自适应**：右栏可拖拽、可折叠（宽度 0），面板必须按容器宽度自适应；
  面板吃掉右栏剩余高度并在内部自行滚动，禁止撑破右栏。
- **刷新时机**：插件装卸、停用、覆盖升级都会让 `/api/plugins` 清单签名变化，右栏随之重挂；
  运行中的面板 iframe 不热替换代码（§4），与画布页签同规则。

### 2.10 AI 助手插件的权限边界（2026-10-24 军令 #15，长期铁律）

「右侧对话框」不是底座的一部分，它是 [`org.jiuzhang.chat`](../plugins/org.jiuzhang.chat/plugin.toml)
这只普通插件：不透明源沙箱 iframe、`jzo-plugin/1` 协议、没有 DOM 特权、没有库连接、没有令牌。
本节钉死四条，任何实现与本文冲突时以本文为准。

**1）助手能看见的世界只有一份快照。** 宿主把 `stateSnapshot()`（当前任务、阶段、provider、活跃插件、
面板控件与取值）作为 `workspace.state` 的响应交给它；助手**不许**读 `window.parent` 的 DOM、
`document.cookie`、`localStorage` 或任何宿主全局变量。对话记忆走 `draft.save` / `draft.load`，
由宿主代持本机存储——助手自己一次 `fetch` 都不发。

**2）助手的每一次「动手」都是标准 API 请求。** 模型侧的 function calling 与助手插件的请求，最终都由底座
`relayAgent()` 转发到 `/api/*`；除下表之外一律回 `UNSUPPORTED_METHOD`。

| 方法 | 用途 | 边界 |
| --- | --- | --- |
| `agent.chat` | 把自然语言交给模型，取回内容 / `tool_calls` / `actions` | 需 `ai:invoke` 权限；写令牌由宿主代持，不进插件上下文 |
| `agent.refine` | 选中题干后请求 AI 改写 | 同上，只回文本，不碰 DOM |
| `editor.apply_patch` | 把改写结果交回录题插件 | 需 `ai:invoke`；由总线投递，助手拿不到目标插件实例 |
| `plugin.install_url` | 安装卡「确认安装」这一条 URL | 只在老师当场点击后发起；不解压清单外的地址（§1.4） |
| `ui.params.set` | 请求底座把面板控件设成某个值 | **只能设值**，不得请求点击按钮（见第 3 条） |
| `stage.open_editor` | 智能跳转：开录题页签并带题号 | 宿主打开页签后发 `system.open_editor` 通知目标插件，题号长度钳制、超时不重试 |
| `plugins.list` | 读已安装插件清单 | 只读；助手据此判断「种子题库在不在场」，不在场就不许谎报有例题 |
| `workspace.state` / `draft.save` / `draft.load` | 快照与对话记忆托管 | 见第 1 条 |

**3）AI 没有手。** 严禁模拟鼠标、键盘或系统事件：助手插件不得构造 `MouseEvent` / `KeyboardEvent` /
`PointerEvent`，底座也不得提供「触发面板按钮」的通道（`trigger_button` 已从契约、后端与前端三侧绝迹）。
面板按钮的语义是**人机共驾里的「人」那一侧**：老师点按钮，宿主广播总线事件 `panel.button.click`，
助手插件收到后以 `origin: "panel_button"` 自己发这一轮对话。反过来，AI 想改参数只能请求 `ui.params.set`，
并在老师手动改过同一控件时被「你刚手动改过」提示压制。

**4）智能跳转是「说去哪」而不是「替你去」。** 后端把工具结果装配成 `data.actions`
（白名单只有 `open_editor`，去重后最多 3 条），助手渲染成气泡下方的动作按钮；
老师点击后才发起 `stage.open_editor`，底座打开录题页签并把题号作为 `system.open_editor` 通知送达。
整条链路里 AI 只产出意图，落地动作全部由用户的当场点击与底座代码完成——
与出网铁律同源（AGENTS §2）。


### 2.11 右键分工、输入铁律与「无全局快捷键」口径（2026-10-24 军令 #16 模块一；#18 第二步裁剪）

本节把「右键归谁、Enter 归谁、左栏顺序归谁」三件事一次说死，并明确底座**永不提供快捷键注册 API**。
实现侧的三个零依赖模块是 `static/js/prefs.js`（`JzoPrefs`：左栏树算法、相对时间）、
`static/js/contextmenu.js`（`JzoMenu`：右键菜单）、
`static/js/dialogs.js`（`JzoDialogs`：改名/确认弹窗，替代原生 `prompt`/`confirm`）。

**1）输入铁律：`Enter` 换行，`Ctrl + Enter` 发送。**

- 管的是**聊天/多行输入框**。裸 `Enter` 一律只换行，任何插件都不许把它绑成「发送」；
  发送只在 `Ctrl+Enter`（`Ctrl` 与 `Meta` 同等接受）时发生，且必须走与发送按钮同一个出口函数。
- 单行搜索框不算聊天框：`Enter` 即检索仍然有效（`Ctrl+Enter` 同样接受），不改这行为。
- 控件上的键盘激活（`Enter`/`Space` 点按钮、拖拽手柄、工作区切换）属原生可访问性，与本铁律无冲突。
- 这条组合键只归**当前聚焦的那个输入框**，不进任何宿主键位表——底座没有全局键位表。

**2）右键分工：三区三种口径，中栏一律不拦。**

| 区域 | 底座提供的菜单项 | 硬约束 |
| --- | --- | --- |
| 左侧插件栏（插件行） | 【新建文件夹】【停用插件】【重命名】 | 军令逐字三项必备；另加可逆项【移出文件夹】（仅当该插件已有归属） |
| 左侧插件栏（文件夹行） | 【重命名】【解散文件夹】 | 解散只把成员放回顶层，**不删任何插件** |
| 底部日志栏 | 【复制本条】【复制全部（当前视图）】 | **绝不提供【清空】**——清空只归头部那颗按钮；菜单源码里连这个词都不出现 |
| 中间画布 | 无 | 宿主对画布**一个 `contextmenu` 监听都不挂**，右键完全交给插件自己决定 |

工作台左栏与底栏是全仓仅有的两处宿主右键。菜单项一律 `textContent` 落 DOM，不拼 `innerHTML`；
键盘可达（`↑`/`↓` 环绕、`Enter`/`Space` 执行、`Esc` 关闭、关闭后焦点还给触发元素），触控目标 ≥44px。

**3）底座永不提供快捷键注册 API（2026-10-24 军令 #18 第二步，长期铁律）。**

- 清单字段 `shortcuts`、插件通知 `shortcut.invoke`、插件请求 `shortcut.press`、后端
  `/api/plugins/shortcuts` 端点，以及 `data/plugin_state.json` 里的键位持久化，已整层删除。
  新写的清单字段不会被读取，也不存在任何隐藏开关把它打开。
- 底座自身同样不再占用全局组合键：此前 `sidebar.toggle` 等五条宿主动作随同一层一并退役。
  插件的键盘交互只发生在**它自己的沙箱 iframe 内**，由插件自己的监听器处理；宿主不替插件分发按键，
  也不裁决键位归属。
- 架构原因：不透明源 iframe 里的按键永远冒泡不到宿主文档，跨边界的「全局快捷键」在这个模型下无法
  可靠成立。删掉它既是精简，也是把「键盘这件事归谁」说清楚——**输入框的归输入框，插件的归插件**。

**4）左栏分组与顺序的唯一事实来源是后端。**

左栏那棵树（文件夹与插件的顺序、归属）存在 `data/plugin_state.json` 的 `sidebar` 里，
`/api/plugins` 以 `sidebar` + `sidebar_customized` 返回；工作台的每次拖拽、建夹、改名、解散都经
`POST /api/plugins/sidebar` 整棵树写回（乐观渲染，失败回滚并在底栏报错）。
早期存在浏览器 `localStorage` 里的顺序只做**一次性搬迁**（后端树为空且本会话未搬过时才搬，搬完即打标、永不双向同步）。
文件夹不许嵌套：把文件夹拖进文件夹会当场降级成「排在它后面」。

### 2.12 控制台插件面板：显示、排序、时间与两处对齐（2026-10-24 军令 #16 模块二）

「设置→插件管理→管理与控制」那张卡片列表与工作台左栏是**同一份偏好的两个视图**，
两者的口径由本节定死；实现侧仍是 `prefs.js` 出的算法（`displayName` / `relTime`），
控制台不得另抄一份。

**1）卡片只显示两种名字，绝不给「改回来」的出口。**

- 大字＝**自定义昵称**（老师起的），没起过就回落官方原名；小字＝**官方原名 + 版本号**，永远如实写着包里的名字。
- 昵称只写本机 `data/plugin_state.json` 的 `nicknames`，经 `POST /api/plugins/{id}/nickname` 落盘；
  **不改 `plugin.toml`、不改清单、不进插件包**——卸载重装后插件本体照旧，昵称也照旧（只要没清状态文件）。
- 卡片尾部只给【启用/停用】【改昵称】【卸载】三个动作；
  **坚决不设「恢复默认名」那类按钮**（清空输入框即回落，不需要一个专门按钮去宣告这件事）。
- 列表**平铺不折叠**：一卡一插件，没有 `<details>`、没有折叠开关；分组不作为折叠容器出现，
  只在卡片尾部以小标签写明「组：×××」，未进组的明写「未分组」。

**2）顺序是硬要求，不是「差不多就行」。**

| 段 | 排序口径 |
| --- | --- |
| 已启用 | 与左侧导航栏 **100% 同序**：读 `/api/plugins` 的同一棵 `sidebar` 树，先展平（文件夹行紧接其成员）再逐条排卡片；树上还没有的新插件只能补在末尾，**绝不插队** |
| 已停用 | 按 `disabled_at` 时间戳**先后**升序；时间戳早于本版本、库里没有记录的，一律沉到最末并写明「本机未记录」 |

「已启用」整段永远排在「已停用」之前，停用即沉底、启用即归位（回到树上那个位置）。

**3）相对时间只在渲染那一瞬算一次。**

`relTime(iso, now)` 的 `now` 在 `renderInstalled()` 入口取一次，全表共用；
GitHub 口径（刚刚 / N 分钟前 / N 小时前 / N 天前 / N 个月前 / N 年前）。
控制台与工作台**都不许为时间文案挂定时器**（`setInterval` / `requestAnimationFrame` 一律不许出现在这条链路上）：
数字只在重读偏好那一刻跟着变，放着不动就原样留着。

**4）两处视图必须当场对齐，靠同源 `postMessage` 回声，不靠刷新。**

- 控制台里任何一次改写偏好（启停、昵称、分组）成功后调 `tellWorkspacePrefs()`，
  向宿主发 `{jzo: "prefs.changed"}`；工作台收到即重拉 `/api/plugins` 重绘左栏。
- 反向同理：工作台里 `commitTree`（拖拽/建夹/改名/解散）、`renamePlugin`、`disablePlugin` 成功后调
  `notifyConsolePrefs()`，向内嵌的控制台 iframe 发同一条消息；控制台收到即重读列表，
  带 `prefsReloadBusy` 闸门防自激回声。
- 两个方向都**必须校验 `event.origin === window.location.origin`**；这条通道只传「该重读了」这个信号，
  不传数据，真正的值一律回源 `/api/plugins`。

**5）安全边界不变。** 卡片、菜单文案全部 `textContent` / `createElement` 落 DOM，
控制台这条链路里不许出现 `innerHTML`；昵称是老师自己输入的字符串，显示时同样不解析成 HTML。

### 2.13 画布页签：沉浸全屏、溢出横滚、分组合并与休眠分层（2026-10-24 军令 #16 模块三）

这一节四件事都发生在宿主壳里，插件**不需要也无法配合**——除了第 4）条的休眠通知。写在这里是为了
让「插件为什么没收到 `plugin.suspend`」「为什么我的 iframe 被摘了」这类问题有据可查。

**1）双击页签 = 沉浸全屏。**

- 底座真调 Fullscreen API（`document.documentElement.requestFullscreen()`），浏览器地址栏随之退场；
  拿不到真全屏（无手势、被企业策略拦）时 CSS 沉浸照旧生效，不为此打断老师的手势；
- `.ws-page` 上只翻两枚属性：`data-immersive`（是否在沉浸中）与 `data-immersive-rail`（沉浸中左栏浮层是否被呼出）。
  **绝不动 `data-side` / `data-ctx` / `data-dock`**——老师的折叠偏好是另一本账，退出沉浸后必须原样回来；
- 沉浸中左栏是真的 `display:none` 摘走（0 宽轨道拦不住内容的 min-content，只压变量会留下一条 320px 的僵尸栏），
  右栏与输出日志区照旧在场：要的是「这一页独占卷面」，不是「只剩这一页」；
- 退出有三条通道，但只允许一条落地（`exitImmersive()` 先判 `immersiveKey`，后到的哑火，不刷两行日志）：
  再双击同一页签、按 `Esc`、`fullscreenchange`。`Esc` 走两条腿——浏览器原生退全屏 + 底座 keydown 兜底
  （自动化环境里浏览器常把 `Esc` 留给页面自己处理）；宿主弹窗在场（`.ws-dialog-backdrop`）时底座**不抢** `Esc`，
  那一下属于关弹窗；
- 沉浸中不提供呼出左栏的全局键（军令 #18 第二步已删掉全部宿主全局快捷键）；点左栏的折叠/展开按钮
  仍可把左栏以覆盖层浮出（只翻 `data-immersive-rail`，不动 `data-side`），全屏不退；
- 插件侧：沉浸全程**不重挂 iframe、不重发 `plugin.activate`**，视口变宽变高由你自己的 CSS 自适应；
  不许假设自己占满视口，也不许去读 `document.fullscreenElement`——沙箱里读不到，读到了也不该拿它当依据。

**2）超过 10 个页签：固定 120px + 横滚 + 左右小箭头。**

- 阈值只数**插件页签**（`pluginTabs.length > 10`）；原生页签（设置与控制台）不计入这条账，但跟着一起横滚；
- 挤爆后 `.ws-page.ws-tabs-many` 生效，页签一律 `flex: 0 0 120px`；
- 只有真放不下（`scrollWidth > clientWidth`）才亮出左右两枚小箭头；滚轮在页签栏上转成横向滚动
  （`passive: false` + `preventDefault`），**箭头隐藏时不接管滚轮**，不许抢走页面纵向滚动的地盘；
- 箭头滑动走 `scrollBy`，`prefers-reduced-motion` 下退化为瞬时滚动；
- 实现坑（run5 真机抓出来的）：`scroll` / `resize` 回调是不带参数调 `paintOverflowBar()` 的，
  若照参数读 `undefined`，一滚就把挤爆态的类摘掉、箭头跟着消失，页签滚到一半再也滚不动——
  回调没带参数时**必须自己把页签数数回来**。

**3）分组合并：只在挤爆时启用，组内凑满 2 页才收。**

- 分组归属只认清单里的 `folder_id`（后端从偏好树反查，见 §2.11 第 4）条），没进任何文件夹的插件共用一个【未分组】集合；
- 组名页签的显示名来自左栏那棵树（`folder.name`）：workspace 每拉到一次清单、每改一次树都 `JzoStage.setSidebarTree(tree)`
  同步过来，树是唯一事实来源，画布自己绝不另存一份分组；
- 单击组名摊开子页签（`aria-expanded` / `aria-haspopup` 同步跟上），同一时刻只摊开一个，点别处即收；
  下拉用 `position:fixed` 挂在页签栏外面——`#wsTabs` 为了横滚必须裁剪溢出，跟着被裁就等于「点开看不见」；
- 下拉里点开一页 = 切页 + 收摊，组名页签用 `is-active` 标明「当前正在这一组」；切页只补涂标记，
  不重排 DOM（重排会打断键盘焦点）；
- **与军令逐字的口径偏离，如实写明**：合并与溢出阈值绑在一起，且组内只有 1 页时保持平铺——
  单页收成下拉只是多一次点击，不换来任何横向空间；没挤爆时维持老师习惯的「一插件一页」。

**4）休眠分层：light 浅休眠，heavy 才进 LRU 深休眠。**

- `stage.weight = "light"`：切后台**不摘文档**，只发 `plugin.suspend`（`payload.reason = "background"`），
  回前台补发 `plugin.resume`；页签标「浅休眠」，DOM、滚动位置、内存状态全在；
- `stage.weight = "heavy"`（缺省，非法值回落 heavy）：同时存活的重型 iframe 上限 3 个，超出按「最久未使用」
  发 `plugin.deactivate` 通知后摘文档，点回页签自动重挂并重新 `plugin.activate`；
- **深休眠名额只数 heavy**：轻量页签再多也不挤占重型页签的存活名额，反之亦然；
- 权重由插件自己声明，底座不替插件判断；声明 `light` 就要负责在收到 `plugin.suspend` 时真的把定时器、
  轮询、`requestAnimationFrame` 循环收掉，否则浅休眠形同虚设。收/唤醒的往返样板见取证夹具
  [`examples/stage_weight_probe_plugin/`](../examples/stage_weight_probe_plugin/)（它把收到的原话经 `region.dock` 带回底栏）。

**5）不许扩到插件侧的事。** 沉浸、分组、横滚都是宿主壳的 DOM 手势，插件不得反向请求「把本页签设为全屏」
「把我归进某组」——目前没有这类 Host API，也不许新增（AGENTS §2：底座只做鉴权、导航、总线、生命周期）。


### 2.14 能力路由字典（Command Registry，v0.11.2 军令 #19）

插件之间不许直连（铁律二），但「点了导出 Word，到底谁来干」需要一个可查、可路由、可解释的名字表。
能力路由字典就是这张表：**清单声明 → 宿主内存字典 → 调用方查表 → 宿主转发给目标插件**。
调用方永远拿不到目标插件的 iframe，也永远不需要知道它是谁。

**1）清单写法。** 插件在 `plugin.toml` 顶层写 `contributes.commands`：

```json
"contributes": {
  "commands": [
    {
      "id": "com.zhang.bank.tidy_tags",
      "title": "整理标签",
      "description": "把题库里的同义标签收敛成规范写法；只改标签，不动题干。",
      "requires_user": true,
      "params_schema": {
        "type": "object",
        "properties": {
          "scope": {"type": "string", "enum": ["全部", "当前筛选"], "description": "整理范围"}
        },
        "additionalProperties": false
      },
      "returns": "{touched, tags:[string]}"
    }
  ]
}
```

- 最多 32 条；`id` ≤96 字符、`title` ≤32 字符、`description` ≤160 字符、`returns` ≤240 字符
  （超出截断，中文按字算）；
- `id` 必须是**小写反向域名、至少三段**，段内允许 `_`（蛇形命名），段间用 `.` 或 `-`：
  正则 `^[a-z0-9][a-z0-9_]*(?:[.-][a-z0-9_]+){2,7}$`，最多 8 段；
- `title` 是给老师看的短名，不是内部键；`description` 是给调用方（含 AI）看的一句话说明，
  写清「做什么、改不改数据」；`returns` 是返回结构的**文字摘要**（形如 `{field, field2}`），
  供调用方解读结果，不做机器解析；
- `requires_user` 可选布尔：为 `true` 时宿主在转发前弹一次**用户确认**，用户拒绝即回
  `COMMAND_DENIED`，请求根本到不了目标插件。导出、覆盖、批量删改这类高副作用命令应当声明；
  非布尔值一律按 `false` 处理（不猜作者意图）；
- `params_schema` 可选，**缺省表示「这条命令不吃参数」**，底座仍会归一成
  `{"type":"object","properties":{},"additionalProperties":false}`。它只接受 JSON Schema 的
  保守子集（v0.11.2 军令 #20）：
  - 顶层必须是 `type: "object"`，参数对象**一律封口**（`additionalProperties` 只能是 `false`，
    不写也按 `false` 归一）——声明之外的键在发车前就被拒绝，这是「上下文防绑架」的第一层；
  - 支持关键字：`type`、`description`、`enum`、`items`、`properties`、`required`、
    `minimum`、`maximum`、`minLength`、`maxLength`、`minItems`、`maxItems`、
    `additionalProperties`；**出现任何未知关键字该条命令整条丢弃**（不做「看似生效」的声明）；
  - `type` 只认 `string` / `number` / `integer` / `boolean` / `array` / `object`；
  - 上限：嵌套 ≤4 层、参数 ≤16 个、`enum` ≤16 项、序列化后 ≤4096 字节；
    `required` 里的参数必须在 `properties` 中声明且不重复；
  - `description` 是参数级说明，单条 ≤120 字；不支持 `$ref`、`oneOf`、`pattern` 等高级关键字。
  - 底座**不会**替插件校验运行期参数；宿主字典与 AI 工具会按这份 schema 在发车前拦截，
    插件仍应自己再校验一次（调用方可以绕过宿主直接编造 context，见第 8 条）；
- 坏条目**逐条丢弃**并记账（`commands_rejected`），不整包拒装——与 `stage` / `bus` 的宽容归一同一口径。
  插件照样能装、能用，只是那一条命令进不了字典。装完打开 `GET /api/plugins` 就能看到账。

**2）官方五大分类与命名空间。**

| 分类 | 用途 | 示例 |
| --- | --- | --- |
| `input` | 把外部内容带进底座（PDF/图片导入、OCR 入口） | `org.jiuzhang.action.input.import_pdf` |
| `process` | 对已有内容加工（AI 精修、公式规范化） | `org.jiuzhang.action.process.ai_refine` |
| `output` | 把内容带出底座（导出、打印） | `org.jiuzhang.action.output.export_word` |
| `data` | 数据层动作（通常由底层 Host API 承担，命令只做入口） | `org.jiuzhang.action.data.bank_stats` |
| `view` | 面板与 UI 挂载（打开某块界面、切到某个视图） | `org.jiuzhang.action.view.open_dashboard` |

- `org.jiuzhang.*` 是官方命名空间，**只有插件 id 同样以 `org.jiuzhang.` 开头的清单才能声明**；
- 官方命令还必须以 `org.jiuzhang.action.` 开头、第三段落在上面五类之一、且有叶子名
  （`org.jiuzhang.action.output.export_word`）。写成 `org.jiuzhang.render.card` 或
  `org.jiuzhang.action.output` 都会被逐条丢弃；
- 第三方用**自己的反向域名**（如 `com.zhang.bank.tidy_tags`），鼓励按五大分类的语义词取叶子名，
  但不得占用 `org.jiuzhang.*`。底座不做签名/摘要校验（白嫖条款 §1.1），所以这条只是
  「声明与命名空间自洽」，**不是身份认证**——装了谁的插件是老师自己的选择。

**3）字典的生命周期。** 字典是宿主内存里的一张表，不落盘：

- 每次 `GET /api/plugins` 都由宿主前端整表重建：停用、卸载的插件连同它的命令一起退场；
- 同一个命令 id 被多个插件声明时，按**插件 id 字典序先到先得**，后来者丢弃并记账
  （`commands_rejected` 里写明被谁占用）；
- 字典条目不包含「当前是否可执行」——目标页签没开时宿主会为它开一页（见第 5 条），
  所以「查得到」就等于「能调到」，除非目标插件自己加载失败。

**4）两个 Host API。**

| 方法 | 载荷 | 返回 |
| --- | --- | --- |
| `command.list` | 无 | `{commands: [{id, title, plugin_id, plugin_name, requires_user, description, params_schema, returns}]}`，按 `id` 升序；不含越权与停用项 |
| `command.execute` | `{command_id, context}`；`context` 是可 JSON 化的对象，序列化后 ≤16384 字符 | `{command_id, plugin_id, result}`——`result` 是目标插件自己的回包，序列化后 ≤65536 字节 |

无界面插件（`headless: true`，如纯数据引擎插件）没有 iframe：它的数据命令由底座后端直接执行，
`command.list` 照常列出；从宿主页签发起的 `command.execute` 会回 `COMMAND_HEADLESS`，
提示「这组参数请走对应 Host API 或 AI 工具链」，不会假装成功。

目标插件收到的宿主请求是：

```js
{ kind: "request", method: "command.execute",
  payload: { command_id, context, from, trace } }
```

- `from` 是调用方插件 id（由宿主按页签判定，**不信 payload 自报**），
  目标插件可以据此决定「这活儿接不接」；
- `trace` 是宿主盖章的转发链（目标插件 id 数组），调用方自己伪造的部分会被截断；
  链路 ≥4 跳直接回 `COMMAND_LOOP`；
- 目标插件的回包原样放进 `result`；目标回 `ok:false` 时调用方拿到 `COMMAND_FAILED`。

**5）自动开页签与就绪等待（宿主侧语义，插件不用配合）。**

- 目标插件当前没有页签 → 宿主为它开一个画布页，底栏明说「已为它开一个画布页」；
- 目标页签在休眠 → 宿主先唤醒再发请求；
- 新开/唤醒后最多等 10 秒拿到 `plugin.activate` 的 `ready`，超时回 `COMMAND_NOT_READY`——
  绝不把请求 postMessage 给空窗口（那会石沉大海）；
- 右栏面板形态的插件直接投递，不强行搬到画布。

**6）调用安全加固（宿主侧，插件不用配合）。**

- **高副作用需确认**：清单标 `requires_user: true` 的命令，宿主在转发前用宿主自绘对话框问一次，
  文案写明「谁请谁做什么」；用户点拒绝、按 Esc、点遮罩，调用方都拿到 `COMMAND_DENIED`，
  目标插件完全不知情（请求没有发出）。`command.list` 与 `GET /api/plugins` 都带这个标记；
- **结果设上限**：目标回包序列化后超过 65536 字节 → `COMMAND_RESULT_TOO_LARGE`；序列化不了
  （循环引用等）→ `COMMAND_RESULT_INVALID`。批量数据请分页或改走宿主 API，不要一次塞满 iframe；
- **按目标串行**：同一目标页签/面板上的 `command.execute` 排队执行（插件命令常是「读—改—写」，
  并发插队会丢更新）；不同目标互不排队。同一目标同时挂起超过 8 条 → `COMMAND_BUSY`；
- **慢命令有回音**：排队或执行超过 1 秒仍未回，宿主先向调用方发一条 `notification`：
  `{event: "command.pending", payload: {command_id, code: "COMMAND_PENDING", target_plugin_id}}`，
  底栏同时记一笔；请求本身继续等，最终仍以真实结果或错误收尾——**通知不是失败回执**；
- **自动开页有上限**：命令为「当前没有页签」的目标自动开页，最多累积 5 个（只数命令开出来的页签，
  老师自己点开的不占名额）；超过即回 `COMMAND_LIMIT`，绝不无限刷屏；
- **可视化自查**：设置与控制 → 插件 → 管理与控制 底部的「命令能力字典（只读）」表列出当前生效的
  每一条命令、提供方与「执行前需确认」标记，与 `command.list` 同源；被丢弃的声明显式列在下方。

**7）错误码。**

| code | 含义 |
| --- | --- |
| `BAD_REQUEST` | `command_id` 形状不对，或 `context` 超过 16384 字符 |
| `COMMAND_NOT_FOUND` | 字典里没有这条命令：目标未安装、已停用、没声明，或越权声明被丢弃 |
| `COMMAND_TARGET_MISSING` | 字典登记了，但清单里找不到目标插件 / 它没有可加载的入口页 |
| `COMMAND_NOT_READY` | 目标页签 10 秒内没就绪（加载失败或卡住） |
| `COMMAND_LOOP` | 转发链达到 4 跳，疑似循环调用 |
| `COMMAND_DENIED` | 该命令标了 `requires_user: true`，用户当场拒绝了这次执行 |
| `COMMAND_RESULT_TOO_LARGE` | 目标回包序列化后超过 65536 字节 |
| `COMMAND_RESULT_INVALID` | 目标回包无法序列化（循环引用、BigInt 等） |
| `COMMAND_BUSY` | 同一目标已挂起 8 条命令，队列已满 |
| `COMMAND_LIMIT` | 命令自动开出的画布页签已达 5 个上限 |
| `COMMAND_HEADLESS` | 目标是无界面插件，不能经 iframe 转发；数据命令请走对应 Host API 或 AI 工具链 |
| `COMMAND_FAILED` | 目标插件执行时回了 `ok:false`（含参数不符 `BAD_PARAMS`），或 30 秒内没回包（宿主对插件请求的统一超时） |
| `RATE_LIMITED` | 与其它 Host API 共用配额：每页签 10 秒最多 80 次 |

**8）插件侧义务。**

- 只处理自己清单里声明过的 `command_id`，其余一律回 `UNKNOWN_COMMAND`（模板里有样板）；
- `context` 是**调用方带来的线索，不是授权凭据**：别的插件可以编造任意 context。
  要动题、动文件，仍走对应 Host API 的权限校验，别拿「context 说这题已选中」当许可；
- 命令语义要写清楚、执行要收敛：一次调用只做声明里的那件事，不要顺带清库、改全局偏好；
- 高副作用命令老实标 `requires_user: true`：这不是不信任调用方，是让老师知道「现在有人要动东西了」；
- 结果保持小而准：一次回包别超过 64 KB，批量数据让调用方分页取；
- 不许在 `command.execute` 里无限回调别的命令；确需链式协作时把 `trace` 原样带上，让宿主计数。

**9）自查清单（装完必看）。**

1. `GET /api/plugins` → 自己的插件条目里有 `commands`，`commands_rejected` 里没有自己的 id；
2. 插件里 `callHost("command.list")` → 能看到自己的命令和 `plugin_id`，高副作用命令带 `requires_user: true`；
3. 故意把 id 写成 `org.jiuzhang.xxx`（第三方）→ 应当出现在 `commands_rejected` 且查不到，
   说明命名空间闸门生效；
4. 在另一个插件里 `callHost("command.execute", {command_id, context})` → 目标页签被开出、
   收到原样的 context，回包里有 `plugin_id` 与 `result`；
5. 给命令标 `requires_user: true` 再调一次 → 宿主弹确认框，点「拒绝」应拿到 `COMMAND_DENIED`
   且目标插件没有执行痕迹；点「允许」才正常执行；
6. 打开「设置与控制 → 插件 → 管理与控制」，底部字典表里能看到自己的命令与「需确认」标记。

完整可跑样板见 [`examples/template-plugin/`](../examples/template-plugin/)（声明 `org.example.template.echo`
并实现 `command.execute` 分支；页面里自带「查能力字典」「调度示例命令」两个调用方按钮）。


### 2.15 官方插件能力与接口说明书（v0.11.2 军令 #20）

本节是四个官方插件对外承诺的**能力清单**，面向第三方二开与 AI 工具链：每个 `command_id`
要传什么、会返回什么、会动到什么，逐条写死。字段以各插件 `plugin.toml` 的
`contributes.commands` 为准；本节与清单冲突时以清单为准并修文档。

**1）读法与通则。**

- **参数对象一律封口**：下表列出的键就是全部合法键，多一个键即 `BAD_PARAMS`；
  没列参数的命令必须传 `{}` 或不传 `context`；
- **数据类型**：`string` 按字计数；`enum` 只接受列出的字面值（中文值逐字匹配）；
  `integer` 不接受字符串数字；`array` 不接受单值；
- **标识口径**：题目 id 只认标准结构里的 `q_` 公开 id（正则 `^q_[A-Za-z0-9_-]{1,78}$`），
  考点/大纲节点只认 `tp_` 公开 id。**任何命令都不接受数据库行号（`rowid`）、表名、列名、
  SQL 片段、文件路径或环境变量名**——这些不是标准结构的一部分，传了也不会被解释；
- **风险分级**：`只读`（不落库、不改编辑内容）＜`视图`（只改本插件筛选/排版态）＜
  `写库`（改题目数据）≈`系统动作`（打印/覆盖正在编辑的内容）。`requires_user: true`
  的命令在执行前必须由老师当场确认；确认卡至少要能说清「哪个插件、做什么、动多少数据」；
- **执行通道**：
  - `iframe`：宿主把请求转发给插件页签；目标没开时宿主会先开页（见 §2.14 第 5 条）；
  - `headless`：无界面插件，由底座后端直接执行，不经过 iframe；宿主页签发起的通用
    `command.execute` 会回 `COMMAND_HEADLESS`，AI 工具链与对应 Host API 走原生通道。

**2）官方插件一览。**

| 插件 id | 名称 | 版本 | 形态 | 通道 | 命令数 |
| --- | --- | --- | --- | --- | --- |
| `org.jiuzhang.bank-engine` | 九章题库 | 4.0.1 | 引擎＋字典＋看板三合一，`bank.provider` / `bank.dict` / `question.render` | iframe（数据命令另走 Host API） | 2 |
| `org.jiuzhang.paper-gen` | 组卷排版 | 1.0.1 | iframe 视图 | iframe | 2 |
| `org.jiuzhang.handout` | 讲义排版 | 1.0.1 | iframe 视图 | iframe | 3 |
| `org.jiuzhang.editor` | 录题工作台 | 2.27.7 | iframe 视图 | iframe | 4 |

合计 11 条命令。`bank-engine` 4.0.1 撤销 #SPLIT-03：字典页与数据看板并回同一插件，
插件 id 与库名 `org.jiuzhang.bank-engine.v2.db` 保持不变、零数据迁移；旧 `bank-ui`、
`bank-console`、`dashboard` 目录均已删除（§2.6.1、§2.7）。两条 `data.*` 命令仍只读；
4.0.1 补齐 command.execute 真执行，宿主转发给插件、插件转后端只读查询，不随界面改动。

**3）`org.jiuzhang.bank-engine`（九章题库：引擎＋字典＋看板三合一）。**

所有命令只读，只返回标准结构的摘要，不返回答案、解析与原始 SQL 行。

| 命令 id | 标题 | 参数 | 返回 | 风险 |
| --- | --- | --- | --- | --- |
| `org.jiuzhang.action.data.bank_stats` | 题库统计 | 无（`{}`） | `{total, grades:[{id,name,count}], difficulties:[{id,name,count}], types:[{id,name,count}], chapters:[{id,name,count}], textbooks:[{id,name,count}]}` | 只读 |
| `org.jiuzhang.action.data.bank_search` | 题库检索 | `query` string ≤100；`grade` enum `高一/高二/高三`；`difficulty` enum `L1/L2/L3/L4`；`type` enum `single_choice/multiple_choice/fill_blank/solution`；`module` string ≤64；`limit` integer 1–20（缺省 5） | `{total, items:[{id, type, difficulty, difficulty_label, module_name, module_code, volume_code, usage_count, stem(≤120字)}]}`；`stem` 截到 120 字，`total` 是命中总数而非返回条数 | 只读 |

- `bank_stats` 的 `grades` 来自来源表（没标注年级的题不计入），`chapters`/`textbooks`
  按大纲子树汇总题量；
- `bank_search` 是**摘要检索**：调用方要读全文或答案，必须再走 `bank.get` 这类受权限
  约束的 Host API，不能指望从检索结果里拼出整题；
（考点大纲命令 `bank_topics` 已于 2026-12-15 精简退役，随无前端入口的大纲树一起移除。）

**4）`org.jiuzhang.paper-gen`（组卷排版，iframe）。**

| 命令 id | 标题 | 参数 | 返回 | 风险 |
| --- | --- | --- | --- | --- |
| `org.jiuzhang.action.process.generate_paper` | 重排练习卷 | `answers` enum `显示/隐藏`；`density` enum `标准/紧凑`；`title` string ≤48 | `{questions, pages, answers, density, title}` | 视图 |
| `org.jiuzhang.action.output.export_paper` | 打印或导出 PDF | 无（`{}`） | `{questions, pages, printed}` | 系统动作（`requires_user`） |

- `generate_paper` 按当前题篮重排 A4 卷面；三个参数都可省略，省略即保持当前设置。
  `title` 为空白时回落「数学练习卷」；命令不向题篮增删题；
- `export_paper` 先把卷面补齐（补答案框、补页脚）再调起系统打印，`printed: true` 只代表
  打印对话框已调起，不代表老师真的打印了。

**5）`org.jiuzhang.handout`（讲义排版，iframe）。**

| 命令 id | 标题 | 参数 | 返回 | 风险 |
| --- | --- | --- | --- | --- |
| `org.jiuzhang.action.process.render_handout` | 重排讲义 | `size` enum `标准/大字` | `{chars, pages, size}` | 视图 |
| `org.jiuzhang.action.input.set_handout_markdown` | 替换讲义原稿 | 必填 `markdown` string 非空、≤20000 字 | `{chars, pages}` | 覆盖编辑内容（`requires_user`） |
| `org.jiuzhang.action.output.export_handout` | 打印或导出讲义 | 无（`{}`） | `{chars, pages, printed}` | 系统动作（`requires_user`） |

- `render_handout` 按当前原稿整篇重排，`chars` 是原稿字符数、`pages` 是排出的 A4 页数；
- `set_handout_markdown` 会**整体替换**左侧原稿并重排，老师正在写的内容会被覆盖；
  调用方必须在确认卡里展示「将替换 N 字原稿」，不得静默调用；
- `export_handout` 与 `export_paper` 同口径：打印对话框调起即回 `printed: true`。

**6）`org.jiuzhang.editor`（录题工作台，iframe）。**

| 命令 id | 标题 | 参数 | 返回 | 风险 |
| --- | --- | --- | --- | --- |
| `org.jiuzhang.action.input.open_question` | 打开题目编辑 | 必填 `question_id` string `q_` 公开 id | `{question_id, editing}` | 只读载入（会替换表单内容） |
| `org.jiuzhang.action.process.clean_latex` | 清洗当前题 LaTeX | 无（`{}`） | `{touched}` | 改未保存内容（`requires_user`） |
| `org.jiuzhang.action.input.save_question` | 保存当前题目 | 无（`{}`） | `{question_id, created}` | 写库（`requires_user`） |
| `org.jiuzhang.action.process.create_variant` | 派生变式题 | 无（`{}`） | `{question_id, parent_id}` | 写库（`requires_user`） |

- `open_question` 不给参数时无法执行；载入成功回 `editing: true`，题目不存在或读失败
  回 `COMMAND_FAILED`。载入会替换工作台当前表单：调用方应先提示老师，未保存内容走
  草稿箱保护，但**不要把「载入」当成无损操作**；
- `clean_latex` 只规范化题干、选项、答案与解析的 LaTeX 写法，`touched` 是被改动的字段/选项
  计数；`touched: 0` 表示无需清洗；改完会标脏并排队草稿保存；
- `save_question` 的 `created` 表示本次是否新建（`false` 为更新编辑态原题）；表单校验
  不通过回 `COMMAND_FAILED`，不会写库；
- `create_variant` 永远新建一题（底座重新签发 `q_` id），`parent_id` 是来源题；原题不变。
  它**不是**「覆盖保存」，调用方不得把它当更新用。
- 批次公共元数据经宿主中继调用 `/api/meta/*`（场景 / 学校 / 交叉标签）：明细学校只存 `school_id`，
  简称冲突按 409 `short_name_conflict` 原话拦下，缺全称走 AI 补全后由老师确认建档；
  标准名 = `年份-地区-主体-场景-类型-学科` 实时拼接，改元数据淡色闪「已更新」，手改即暂停联动。
  题目契约 3.0 的 `source` 收 `body` / `scene_type` / `school` / `school_id` / `school_ids`
  （`app/core/question_contract_source.py:135-137`、`app/core/question_contract_source.py:157-162`）；
  学校名 `school`（≤64 字符）仍可随题写入，与 `school_id` / `school_ids` 并存，校名展示回 `schools` 字典查。

**7）对调用方（含 AI）的硬约束。**

1. **先查表再调用**：用 `command.list` 拿 `params_schema`，按 schema 组 `context`；
   多一个键、类型不符、枚举超界都应在发车前拦下，不要靠目标插件兜底；
2. **`context` 只是线索，不是授权**：所有写操作仍由目标插件/宿主按权限再校验一次；
   调用方不能因为「命令声明了写库」就跳过确认；
3. **不透传底层 id**：只传标准结构里的 `q_` / `tp_` 公开 id；数据库行号、表名、文件路径、
   SQL 一律不进 `context`。上下文里出现这类键，官方命令一律按 `BAD_PARAMS` 拒绝；
4. **高副作用必须确认**：`requires_user: true` 的命令在 AI 工具链里会转成「执行确认卡」，
   卡没点「确认」之前绝不发车；用户拒绝、按 Esc 或关卡片都按拒绝处理；
5. **结果是摘要，不是全量导出**：官方命令最多回 64 KB；要批量数据请分页走 Host API，
   不要把命令当数据库游标用；
6. **同一条命令只做声明里的事**：调用方不得假设 `generate_paper` 会顺手导题库、
   `save_question` 会顺手清标记、`export_paper` 会顺手改考点树。

**9）自查（第三方二开最短路径）。**

1. `GET /api/plugins` 确认七个官方插件的 `version` 与本表一致、`commands_rejected` 为空；
2. `callHost("command.list")`，用返回的 `params_schema` 生成表单或 AI 工具定义；
3. 先调只读命令（`bank_stats`/`bank_search`）验证取数与摘要口径；
4. 再调只改本插件状态的命令（`generate_paper`/`render_handout`）确认不动题目数据；
5. 最后在人工确认后调写库/打印命令，核对 `requires_user` 确认卡与返回值；
6. 故意多传一个键、把 `grade` 写成不存在的值、把 `question_id` 写成数据库行号——
   都应得到明确的参数错误，且不产生任何副作用。

### 2.16 AI 命令面：`command_list` / `command_execute`（v0.11.2 军令 #20 第三部分）

对话 Agent 与第三方插件都能「查表 + 调度」，但 AI 不是操作员：它只能读字典、
交上下文，执行与否、怎么执行由底座决定。工具实现在 `app/core/command_tools.py`，
接进 `app/api/agents.py` 的 `tools` 列表；宿主侧 `command.list` / `command.execute`
仍是同一条 iframe 转发通道（§2.14），两者共用同一份清单字典。

**1）两件工具。**

| 工具名 | 参数 | 用途 |
| --- | --- | --- |
| `command_list` | `plugin_id?`（≤96）、`requires_user?`（bool）、`category?`（input/process/output/data） | 读当前启用插件的命令字典：id、标题、提供方、说明、`params_schema`、`returns`、风险等级、是否 headless |
| `command_execute` | `command_id`（必填）、`context?`（对象） | 按字典执行一条命令；`context` 必须严格符合该命令的 `params_schema` |

`command_list` 的结果与设置页「命令能力字典」、`GET /api/plugins` 的 `commands`
逐字同源；AI 只能照返回内容回答，不得编造命令或参数。

**2）上下文反绑架（发车前五道校验）。**

1. **封口**：`params_schema` 顶层一律 `additionalProperties: false`；多一个键就拒；
2. **底层保留键直接拒**：`sql` / `table` / `column` / `rowid` / `db_path` / `path` /
   `file` / `token` / `secret` / `password` / `workspace_id` 等一律不进 `context`；
3. **公开 id 白名单**：键名形如 `id` / `*_id` / `*_ids` 的值只能是
   `q_`（题目）/ `tp_`（考点）/ `tb_`（教材）开头的公开 id；数据库行号、纯数字主键
   一律按 `CONTEXT_INVALID` 拒绝——**严禁把底层数据库 id 透传过去**；
4. **类型与边界**：整数不认布尔、数字必须有限、字符串计长（含 `maxLength`）、
   数组计项（含 `maxItems`）、枚举精确匹配；不符合返回 `CONTEXT_INVALID`；
5. **体积**：`context` 序列化后 ≤ 16384 字符（与宿主 `COMMAND_CONTEXT_MAX` 同口径）。

**3）风险等级（只从清单推导，不靠模型自报）。**

| 等级 | 判定 | 例子 |
| --- | --- | --- |
| 高 | `requires_user: true`；或官方 `output.*` | `clean_latex`、`save_question`、`export_paper` |
| 中 | 官方 `input.*` / `process.*`（未标 `requires_user`） | `open_question`、`generate_paper`、`render_handout` |
| 低 | 官方 `data.*` 只读 | `bank_stats`、`bank_search` |

第三方命令未标 `requires_user` 时按「中」保守处理。

**4）高副作用：确认卡 + 一次性令牌。**

`requires_user` 的命令**绝不直接执行**。`command_execute` 返回：

```json
{
  "ok": true, "pending": true, "executed": false,
  "risk": {"level": "high", "label": "高", "reason": "会改动数据或外部状态"},
  "confirmation": {"token": "<16 hex>", "expires_in": 300, "data_volume": "…"},
  "ui_cards": [{
    "type": "confirm_card",
    "title": "确认执行「…」",
    "description": "调用插件：…（…）\n功能：…\n涉及数据：…\n风险等级：高（…）",
    "actions": [
      {"label": "确认执行", "command": "确认执行命令（确认码 <token>）", "silent": true},
      {"label": "取消", "command": "取消执行命令（确认码 <token>）", "silent": true}
    ]
  }]
}
```

- 卡片必须写明**调用插件、功能、涉及数据量、风险等级**四项；对话插件以 `silent`
  方式发回确认码，不把内部令牌印进对话；
- 令牌**一次性**、5 分钟过期、取消即作废；确认后先重查字典与 schema（插件可能已
  卸载/改写声明），再执行；
- 用户不点确认、点取消、令牌过期、命令退场——一律 `executed: false`，不产生副作用；
- 宿主侧 §2.14 的 `requires_user` 当场确认**仍然保留**：卡片是 AI 侧的拦截与知情，
  宿主确认是最终安全闸，两道门都过才会真正落到目标插件。

**5）执行分流与返回。**

- **无界面引擎**（`headless: true`，如纯数据引擎插件）：底座在本进程直接
  执行 `bank_stats` / `bank_search`，结果按 §2.15 的出参裁剪后返回
  `executed: true` + `data`；不经过 iframe，也不给 AI 任何 SQL 入口；
- **有界面插件**：底座返回 `pending: true` + `command_request`（命令 id、已校验的
  `context`、标题、插件、风险），由对话插件经宿主 `command.execute` 转发——目标页签
  自动打开、按目标串行、64 KB 结果上限、pending 通知全部沿用 §2.14；
- 失败一定 `executed: false`，错误码：`BAD_ARGUMENTS` / `COMMAND_NOT_FOUND` /
  `CONTEXT_INVALID` / `COMMAND_CONFIRM_EXPIRED` / `COMMAND_UNSUPPORTED` /
  `COMMAND_FAILED` / `COMMAND_DENIED`（宿主拒绝确认）。

**6）AI 的硬约束。**

1. 不得声称「已执行」高副作用命令——结果里 `executed: false` 就必须如实说「等你确认」；
2. 不得自行拼接确认码、伪造用户点击、跳过确认卡；
3. 不得把 `command_list` 没返回的命令名、参数或返回值编出来；
4. 不得把命令当数据库游标：批量取数仍走 Host API 分页，不靠命令回全量。


## 3. 多工作区（Workspace）隔离

### 3.1 架构设计
一套前端挂载多个 SQLite 库，每个工作区拥有独立的：
- 数据库文件（`data/workspaces/<id>/banks/<provider>.db`；`default` 区沿用历史布局，业务数据住根 `data/`）
- 上传资源目录（`data/workspaces/<id>/uploads/`）
- 插件代码目录与状态（`data/workspaces/<id>/plugins/`、`plugin_state.json`）
- 配置快照（`startup.json`、`bank_provider.json`、`update_state.json`、`.env`）

活跃区由 `data/current_workspace` 指针决定，路径每次调用按当前区求值；`default` 缺省时回退根 `data/`。

### 3.2 切换机制
切换入口在「设置与控制台 → 工作区管理」（军令 #13 起左栏不再放题库下拉）。
**切库 = 重启底座**（军令 #18 第四步）：每个区的插件装配、Provider 挂载、令牌与状态都是启动期一次性求值的，
热切换会让旧区的插件继续跑在新区的数据上，因此一律走进程重启：

1. 前端弹红字确认（逐字，与 `static/settings.html` 的 `#wsSwitchModalText` 一致）：
   「切换工作区需要重启底座以加载该区的插件与配置，未保存的草稿会留在原工作区、切回时自动恢复，是否继续？」
   ——军令 #18-终 阶段一之前这里写的是「且将丢弃未保存的草稿」，草稿改为按区分箱保管后，承诺必须跟着改口。
2. 用户确认后前端先读一次 `GET /healthz` 记下旧 `boot_id`，再发切换请求；
3. 后端写指针、重建库连接，然后调度一次性重启脚本（旧进程退出 → 新进程起在同端口），回包带 `restarting` 与旧 `boot_id`；
4. 前端铺全屏遮罩「正在重启底座，请稍候…」，按自我续期的一次性定时器轮询 `/healthz`，
   **只有看到新的 `boot_id` 才算恢复**（旧进程临死前的 200 不作数；拿不到旧 id 时要求「先见到一次连不上，再见到应答」），
   随后 `location.reload()` 彻底重载；两分钟等不到就如实报超时并交出「手动刷新」按钮——严禁假死装像。
5. 草稿**不随重启丢失**：宿主代持的 `draft.*` 槽位按「工作区 + 插件 id」两级分箱（军令 #18-终 阶段一），
   切库后新工作区只看自己那箱，切回来时原草稿仍在——红字警告因此写「留在原工作区、切回时自动恢复」，
   不再承诺「丢弃」。宿主问不到当前工作区 id 时宁可拒绝存取，也绝不把草稿挂到别的区上。
   每箱最多 60 个槽位、两周未取即随写清理。刷新令牌随新进程重建，天然不跨库。

测试环境用 `JZO_RESTART_DISABLED=1` 关掉重启调度（`prepare_restart` 返回 `None`，回包 `restarting=false`），
端点逻辑仍可被进程内直调验证。

### 3.3 数据隔离验证
测试用例必须验证：
- 工作区 A 的题目不出现在工作区 B 的列表中
- 删除工作区 A 不影响工作区 B 的数据
- 上传文件路径不跨工作区泄漏
- **插件也按区分箱**（军令 #18-终 阶段三真机取证）：A 区装的插件在 B 区既不进 `GET /api/plugins`
  清单、也不出现在控制台卡片列表与工作台左栏；`GET /plugin-assets/<id>/…` 只能吐当前区的代码，
  跨区取同 id 资产一律 404。两区清单的 `signature` 必然不同，恢复同 id 插件到本区后签名才跟着变。
- **备份与恢复只碰当前区**（军令 #18-终 阶段二~三）：快照里的覆盖层统一挂 `ws/` 前缀、落回
  `data/workspaces/<id>/`；恢复一个区，邻区的插件代码、状态文件与库必须逐字节不动，
  连 `.pre-restore.bak` 也只准出现在被恢复的那个区。
- **彻底卸载（`keep_data=False`）只删当前工作区内属于该插件的物理库**（含 WAL/SHM/journal 边车），
  其他工作区的同名库与数据必须原样保留（军令 #18 第四步任务一）；
  `uploads/` 是工作区级扁平命名空间、文件不带插件标记，无法可靠归属，因此卸载一律不删
  （底座没有资产表与引用计数，「图片彻底无引用」判不出来，孤儿清理不做）；
  同区**其他插件**的库——尤其是活跃 provider 的真题库——同样不得连坐；
  题目行里的 `extensions.<反向域名>` 属老师的题库本体，卸载不得改写。
- **题库引擎有免死金牌**（军令 #18-结 任务三）：清单声明 `capabilities: ["bank.provider"]` 的插件，
  它的 `banks/<id>.db` 就是老师真题的本体，后端**无视** `keep_data` 传 `true` 还是 `false`，
  一律只删 `plugins/<id>/` 代码目录、物理库原地保留，回包如实带 `provider_guarded=true`；
  判据只认清单里的明文能力（清单缺失/损坏/字段写歪一律按非 provider 处理，不把销毁权误升为保留）。
  设置页据此把「不保留数据」置灰并提示「题库引擎已被保护，数据将原地保留」——
  置灰靠 `GET /api/plugins` 回包的 `capabilities` 字段，不靠硬编码插件 id。

---

## 4. 插件生命周期

| 阶段 | 宿主行为 | 插件义务 |
| --- | --- | --- |
| 发现 | 每次 `GET /api/plugins` 扫描 `plugins/`、读取并校验 `plugin.toml`（不合格进 `rejected[]`，不影响其他插件） | 清单合法，目录名与 `id` 一致 |
| 加载 | 在沙箱 iframe 中打开 `entry.frontend`（经 `/plugin-assets/<id>/dist/...` 分发） | 页面能独立加载，不依赖宿主全局变量 |
| 激活 | 发出 `plugin.activate` 请求（接管画布时带 `payload.slot = "stage.center"`，30 秒超时） | 初始化内部状态并回响应（`ready: true`） |
| 运行 | 按用户操作发出 `question.render` 等请求；右栏参数变化以 `ui.params.changed` 通知广播 | 处理消息并回 `result`，错误回 `error`；通知按幂等处理 |
| 休眠 | 画布同时存活的重型 iframe 超过 3 个时，按 LRU 发一条 `plugin.deactivate` **通知**（不等回复）后摘除 iframe，页签标「休眠」（§2.4、§2.13） | 状态别只存内存；被摘后要能在重新激活时恢复 |
| 浅休眠 | `stage.weight = "light"` 的页签切后台时不摘文档，只发 `plugin.suspend` 通知；回前台补发 `plugin.resume`（§2.13） | 收到 `suspend` 就把定时器/轮询/动画收掉，收到 `resume` 再恢复；两条都要幂等 |
| 停用 | 发出 `plugin.deactivate` 请求 | 清理定时器、事件监听 |
| 卸载 | 移除 iframe；用户删除目录即完成卸载 | 不要在自己目录之外写任何文件 |

发现是「请求时扫描」，改清单或换插件目录无需重启服务；正在运行的 iframe 要刷新页面才会加载新代码。装错的插件会被隔离在 `rejected[]` 里，底座与其他插件照常工作。

---

## 5. 错误处理

### 5.1 超时控制
宿主对插件请求设置 30 秒超时，超时后：
- 记录错误日志
- 向用户显示「插件响应超时」
- 不阻断主流程（降级为默认行为）

### 5.2 异常隔离
插件抛出的未捕获异常不得导致宿主崩溃。处理请求时自己兜住异常，回一条结构化错误，而不是让消息石沉大海：

```javascript
try {
  handleRequest(msg);
} catch (err) {
  console.error("[Plugin " + PLUGIN_ID + "] 处理失败：", err);
  fail(event.source, msg.id, "INTERNAL_ERROR", "插件内部错误，请重试。");
}
```

宿主侧同样兜底：超时、连续报错或 iframe 崩溃时回落到默认展示，并记录隔离日志，不拖垮底板。

---

## 6. 版本兼容

- 宿主当前只认 `api_version` 主版本 **1**（写作 `"1.x"`），主版本不符直接拒装；次版本用于向后兼容的新增能力。
- `version` 是插件自己的语义化版本，只用于展示与人工判断；底座不据此强制升级，也不会远程禁用旧版（对齐 §1.1）。
- 协议标识固定为 `jzo-plugin/1`，出现在消息封包与 `/api/plugins` 响应的 `protocol` 字段；它**不是** `plugin.toml` 的字段，别写进清单。

---

## 7. 附录：测试要求

每个插件类型必须提供：
1. **契约测试**：验证接口签名符合规范
2. **隔离测试**：验证沙箱无法逃逸
3. **性能测试**：单次操作耗时 < 500ms（P95）
4. **回归测试**：宿主更新后插件仍能正常工作

---

## 8. 如何用 AI 写插件

本章并入自原《README_协作指南》（该文件已退役）。第三方老师不必手写代码，让大模型代写也能不踩架构红线：
把下面 §8.1 整段提示词连同自己的需求一起发给任何大模型（DeepSeek / 千问 / GPT / Claude 均可），
再按 §8.2 改模板、按 §8.3 跑装后三查。提示词里每条约束的完整定义都在本文相应小节，冲突时以本文为准。

### 8.1 给 AI 的提示词（整段复制）

```text
你要为「九章算子」本地数学题库底座开发一个浏览器插件。九章算子是纯本地、离线运行的
FastAPI + 原生前端底座，插件以 zip 包安装，运行在沙箱 iframe（sandbox="allow-scripts"，
不透明源）里。请严格遵守以下【AI 开发铁律】，违反任何一条的代码一律视为错误：

1. 严禁点对点耦合：插件之间不直接调用、不共享全局状态、不互相找 iframe；所有插件间通信必须
   且只能经过底座中转（事件总线，或能力路由字典 command.list / command.execute）。要把自己的
   能力开放给别的插件，在 plugin.toml 的 contributes.commands 登记命令 id；想调别人的能力，
   先查表再请宿主转发（§2.14）。
2. 数据读写：严禁插件直接访问底座数据库、文件系统、环境变量或密钥；题库数据必须调用
   标准宿主 API——向宿主 postMessage 一条 kind:"request" 消息，方法名只能取自白名单
   （bank.get / bank.update / bank.engine_create / bank.engine_meta / bank.engine_knowledge /
   bank.list / bank.stats / basket.list / basket.remove / basket.clear 等，以宿主中继白名单为准），
   宿主查完回同 id 的 response。三类通道别混：bank.get / bank.update / bank.engine_create /
   bank.engine_meta / bank.engine_knowledge 读的是「公共真题库」（当前活跃 provider，底座自带数据）；
   bank.list / bank.stats 按插件自己的 plugin.id 读「插件自带的库」，要用就得随包
   放 bank/schema.sql；basket.* 是工作区题篮，与具体哪个库无关。请求 id 必须匹配 ^[A-Za-z0-9_-]{1,80}$。
3. 状态同步：改状态必须通过事件总线广播（向宿主发 kind:"notification" 消息，事件名必须在
   plugin.toml 的 bus.publish 白名单里，如 region.dock）；严禁直接调用其他插件的函数，
   严禁伪造 ui.params.* 或 layout.* 事件。
4. UI 隔离：所有视图封闭在自己专属的 iframe 沙箱内；严禁越权操作父窗口 DOM——与宿主唯一
   的通道是 window.parent.postMessage，拿不到宿主页面、Cookie 和 localStorage
   （草稿只能经宿主 RPC 代持）。
5. 环境依赖：严禁引入 React / Vue / jQuery / Tailwind 等重型前端框架，严禁通过 CDN 加载
   任何远程资源（入口页 CSP 的 connect-src 'none' 会全部拦截）；必须使用原生 HTML + CSS +
   JavaScript（ES2017 以内，禁止正则后行断言），公式文本按 Markdown + LaTeX 约定处理。

插件包结构（zip 顶层目录名 = 插件 id）：
  <id>/plugin.toml      # schema_version:"1.0"、id(反向域名)、name、version(语义化)、
                        # api_version:"1.0"、kind(renderer/importer/exporter/tool)、
                        # description、license:"AGPL-3.0-only"、entry.frontend:"dist/index.html"、
                        # slots、capabilities、permissions；可选 stage / bus / ui /
                        # contributes(commands) / show_in_sidebar / min_host_version /
                        # engine.host_version。
                        # 可选 [backend] 后端声明（见 §2.2.1）。根目录必须有
                        # LICENSE（AGPL-3.0 全文）。
  <id>/backend/         # 可选后端插件代码；清单声明 [backend] 才装载
    __init__.py         # create(ctx) 工厂，只 import jzo_plugin_sdk / 标准库 / 三方库
  <id>/dist/index.html  # 入口页
  <id>/dist/plugin.js   # 逻辑脚本
消息封包（三个字段缺一不可）：
  请求   {protocol:"jzo-plugin/1", id:"唯一请求id", kind:"request", method:"…", payload:{…}}
  响应   {protocol:"jzo-plugin/1", id:"原样带回", kind:"response", ok:true, result:{…}}
  通知   {protocol:"jzo-plugin/1", kind:"notification", event:"…", payload:{…}}
请求 id 必须匹配 ^[A-Za-z0-9_-]{1,80}$（不要带点号，也别拿插件 id 当 id 前缀——宿主对不上这个
形状的请求会当场拒发并回 ok:false + code:"BAD_REQUEST_ID"，同时在底栏输出日志区记账），
并给每个请求设超时兜底，宿主不回包时给出可读提示。
必须处理宿主的 plugin.activate（30 秒内回 ready:true）与 plugin.deactivate；
通知一律幂等（宿主会重发）；未实现的方法回 UNSUPPORTED_METHOD，不许静默吞掉。

能力路由（可选）：要向别的插件公开能力，清单写
  "contributes": {"commands": [{"id": "com.你的域名.分类.动作", "title": "≤32字",
                                "requires_user": true}]}
id 是小写反向域名、至少三段（段内可用下划线）、≤96 字符，最多 32 条；org.jiuzhang.* 只能由
官方插件声明，第三方一律用自己的反向域名（如 com.zhang.bank.tidy_tags）。
requires_user 只给高副作用命令（导出、覆盖、批量删改）用：宿主在转发前弹一次用户确认，
拒绝即回 COMMAND_DENIED，你的 iframe 根本收不到请求；command.list 的每条都带这个标记。
处理宿主转发来的 method:"command.execute" 时，payload 为 {command_id, context, from, trace}：
只处理自己声明过的 id，其余回 ok:false + code:"UNKNOWN_COMMAND"；context 是线索不是授权，
动数据仍走对应宿主 API 的权限校验。调用别人的能力用 command.list 查表（回
{commands:[{id,title,plugin_id,plugin_name,requires_user}]}），再用 command.execute 发
{command_id, context}（context 序列化后 ≤16384 字符），回包是 {command_id, plugin_id, result}。
result 序列化后必须 ≤65536 字节（超了回 COMMAND_RESULT_TOO_LARGE），批量数据请让调用方分页取；
同一目标的命令由宿主串行排队，排队或执行超过 1 秒会先收到 command.pending 通知（不是失败，
继续等原请求的 response），同一目标挂起超过 8 条回 COMMAND_BUSY。
目标没开页签时宿主自动开页并等就绪（累计最多 5 个，超过回 COMMAND_LIMIT），你不需要也不许
自己去找对方的 iframe。
插件不得要求注册/登录/卡密/联网回连/远程禁用（白嫖条款），能力不可用时显式降级并给
可读提示。

现在请以这份结构为基线，实现以下需求：<在这里写你的插件功能>
```

### 8.2 模板改三处就能变成自己的插件

模板源码在 [`examples/template-plugin/`](../examples/template-plugin/)，同一内容的成品包是
[`examples/template-plugin.zip`](../examples/template-plugin.zip)（重打：`.venv/Scripts/python.exe examples/build_template_plugin.py`）。

1. `plugin.toml` 的 `id` / `name` / `version`——**解压出来的目录名必须与 `id` 一字不差**，否则拒装。
2. `dist/plugin.js` 顶部的 `var PLUGIN_ID = "org.example.template";` 改成自己的 `id`。
3. `dist/index.html` 的标题与界面（样式请另存 `dist/plugin.css` 外挂，入口页内联 `<style>` 会被 CSP 拦）。

模板里已写好两条最常用链路的注释示例：`callHost()`（宿主 API 请求-响应）与
`notifyHost()`（经 `bus.publish` 白名单向底栏广播）。改完把目录丢进底座的 `plugins/`，
或在「设置与控制 → 插件」里拖那个 zip 安装。

### 8.3 装上去先跑三查

1. 打开 `http://127.0.0.1:65496/api/plugins`，看 `rejected[]` 里有没有自己的插件与中文拒收原因。
2. 全文搜索 `fetch(`、`parent.document`、`localStorage`——出现任何一处都说明 AI 违反了铁律，退回重造。
3. 全文搜索 `kind: "request"` 附近那行，看请求 id 是不是带点号的写法（如 `插件id_1`）——
   宿主会当场拒发并回 `BAD_REQUEST_ID`，底栏「输出日志区」同时记一笔 `plugin.error`；
   请改成 `p1_xxxxx` 这类形状（模板用的就是 `"p" + 自增序号 + "_" + Date.now().toString(36)`）。

### 8.4 协作须知（工程口径，别按自己习惯来）

- **验证口径**：本项目**不引入 pytest**。跑测试用
  `.venv\Scripts\python.exe -m unittest tests.<模块名>`，全量逐模块跑
  `for /f %f in ('dir /b tests\test_*.py') do .venv\Scripts\python.exe -m unittest tests.%~nf`；
  `python -m unittest discover` 因 `tests/` 无 `__init__.py` 会直接报错，别用；
  **必须用 `.venv` 里的解释器**，系统 Python 缺依赖会把所有模块打成假报错。
- **前端改动必须真机验证**，不许只靠静态检查。取证脚本口径见 `tools/template_plugin_probe.py`
  （Playwright + 隔离 `JZO_DATA_DIR` / `JZO_PLUGINS_DIR`，不污染开发者本机数据）。
- **干净房间铁律**：插件与底座代码一律从零手写，禁止从任何历史项目搬运源码、样式、数据或注释。
- **白嫖条款不可撤销**：见 §1.1、§1.2 与出网三条口子（§1.3–§1.5）；任何一次出网都必须由用户当场点击发起。
- **数据红线**：`.env`、`data/`、真题库 `*.db` 永不出本机、永不进 git、永不进发行包；
  插件私有数据只能写进题目结构的 `extensions`，键用反向域名前缀。
- **契约优先**：实现与本文冲突时以本文为准并修正实现；改契约必须升 `schema_version`、
  补示例、说明迁移方式并同步补测试。
- 提交信息用中文，说明「为什么」而不只是「改了什么」。
