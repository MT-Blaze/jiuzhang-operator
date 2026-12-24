# AGENTS.md — 九章算子开发与 AI 代理铁律

本文件是九章算子仓库面向开发者与 AI 代理的唯一开发规范来源。任何代码、文档、资源或配置变更都必须先满足本文件；与本文冲突的局部约定一律无效。

项目身份：**九章算子 (Jiuzhang Operator)**，为独立教师打造的模块化数学题库底座。
许可：**GNU AGPL-3.0-only**（GNU Affero General Public License v3，全文见 `LICENSE`，不得替换或删改）。

## 1. 铁律一：干净房间开发（Clean Room，2026-12-24 起允许参考项目例外）

**默认仍须从零手写，严禁从原项目复制粘贴；唯一例外是已获用户书面授权的参考项目复用。**

- 禁止从 `E:\math-question-bank-main`、`E:\math-question-bank` 或其他未授权历史目录复制源码、样式、脚本、注释、测试、文档、图片、字体、数据或目录结构。
- 禁止通过“改名、换变量、删注释、拆函数”等方式变相搬运旧实现。
- 可以阅读公开标准（JSON Schema、HTTP、Apache 2.0、Markdown、LaTeX 等）、通用算法描述与公开语言文档；落笔必须是原创表达。
- **授权例外（2026-12-24 主公裁决）**：允许复用参考项目 `JudgePeach/math-question-bank`（同为 AGPL-3.0-only）的代码、样式与逻辑，但必须同时满足：① 复用的文件在文件头注明「源自 JudgePeach/math-question-bank，AGPL-3.0-only，已修改」；② 在仓库 `NOTICE` 与相关 `docs/` 记录来源、许可与改动范围；③ 必须改编适配到本项目的沙箱/插件/底座架构，不得原样整段搬运无法运行的代码；④ 不得复制该项目的字体、`.sty` 模板、数据库、图片或真题数据。除此之外仍按“默认不引入”执行。
- 依赖许可白名单：Apache-2.0、MIT、BSD、ISC（均可被 AGPL-3.0 吸收）；AGPL-3.0 同许可直接可用；GPL-3.0 仅在与本项目合并后整件按 AGPL-3.0 发布时可用，须逐项评审；**禁止 GPL-2.0 等与 AGPL-3.0 不兼容的 copyleft 许可**；LGPL 及其他弱 copyleft 依赖必须逐项评审后才能引入。
- 提交前自查：本次 diff 中是否存在任何来自未授权项目的逐字内容？存在即停止提交；授权例外文件须能在 `NOTICE` 与文件头逐一定位。

## 2. 铁律二：插件化架构（Harness 模式）

**本项目采用微前端与插件化设计。主底座仅负责鉴权、导航和数据总线。**

- 底座（`app/` 与 `static/` 中的宿主壳）只承担：身份与权限、全局导航、题目/资产/设置的数据总线、插件发现与生命周期、统一安全边界与错误隔离。
- 业务能力一律插件化：题目渲染、录入、导入、组卷、讲义、导出、AI 辅助、统计等，均以插件形式提供。新增需求先问“能否作为插件实现”，只有底座级能力才允许进入 `app/`。
- 插件不得直接访问数据库、文件系统、环境变量或模型密钥；只能通过 Host API 读写被授权范围内的数据。
- 插件之间不得直接调用或共享全局状态；跨插件协作必须经数据总线，且以题目标准结构为载荷。
- 前端插件必须运行在沙箱 iframe 中；宿主负责 HTML 净化、资源解析、公式渲染与降级。插件不得假设自己与宿主同源。
- 底座必须做到“插件坏了，底座还能用”：加载失败、渲染超时、连续报错都要有兜底渲染与隔离记录，不得让单个插件拖垮整个界面。
- 插件契约的唯一事实来源是 [PLUGIN_SPEC.md](PLUGIN_SPEC.md)；实现与契约不一致时，以契约为准并修正实现。
- **白嫖不可撤销**：个人版永久开源免费，底座与所有插件一律免注册、免卡密、无签名/摘要校验、无联网回连校验、无远程禁用（PLUGIN_SPEC §1.1）。插件格式统一为主流**纯 zip，解压即用**，禁止 `.jzo` 之类专属后缀（PLUGIN_SPEC §1.2）。底座也不得新增授权校验类 Host API。**出网铁律（2026-10-23 主公裁决，逐字生效）：底座严禁后台静默自动拉取。但允许用户手动点击【一键更新全部】按钮后，触发单次批量下载。** 换言之：任何一次出网都必须由界面上的当场点击发起，绝不做定时器轮询、绝不在启动时顺手拉、绝不跨条目批量抓取（「一键」只覆盖用户勾选/清单上明示有更新的条目）。允许的出网口子只有三个，且都必须由用户当场点击发起：①「插件索引」页（`static/plugins.html`）的索引拉取——输入框默认填入官方索引地址（唯一源为 `static/js/plugins.js` 的 `DEFAULT_INDEX_URL` 常量，由 JS 注入、HTML 不写死），用户可改成任意 TOML/JSON 索引地址；底座只访问输入框里的那一个地址（不自动换源），点【拉取清单】才发只读 GET，不解压、不执行（PLUGIN_SPEC §1.3）；② 用户点某条目【在线安装】时，按该条目 `zip_url`（失败时按该条目 `mirrors`）只下载那一个 zip，走与本机拖装完全同款的校验落地，失败零残留（PLUGIN_SPEC §1.4）；③ 更新双轨（PLUGIN_SPEC §1.5）——用户点【检查更新】才拉清单比对版本号，用户点【更新】/【一键更新全部插件】才下载对应 zip；插件更新只解压覆盖 `plugins/<id>/` 代码目录，**严禁触碰 `data/` 目录**（工作区的物理题库是老师的财产），底座自更新走 `update.bat` 临时脚本（结束自身 → 覆盖文件并保护 `data/`、`.venv/`、`.git/` → 重启），重启后若仍有待更新插件则接着自动补齐（此续更只消费本机状态文件里用户上一轮亲手点选的清单，不再新增出网口子以外的下载源）。

## 3. 数据契约

- `app/core/question_contract.py` 的 Question dataclass 是题目在底座、插件、导入导出之间流转的**唯一标准结构**；字段定义与校验同住一处，不另存 Schema 文件。
- 文本字段统一为 Markdown + LaTeX：行内公式 `$...$`，独立公式 `$$...$$`。不得另造公式方言。
- 题目全局身份只有 `id`（`q_` 前缀的稳定字符串）。原卷题号只属于来源关系（`source.question_no`），不得当作全局身份。
- 变更题目契约（`question_contract.py` dataclass）必须：升 `app/core/contract.py` 的 `CONTRACT_VERSION`（题目文档 `schema_version` 字段随之归一）、同步更新示例、说明迁移方式、补充校验测试。破坏性变更升主版本。
- 插件私有数据只能写入 `extensions`，键使用反向域名前缀（如 `org.example.handwriting`），底座不得解释或改写这些数据。
- 不得把展示态内容（渲染后的 HTML、缓存、UI 状态）写回题目结构。

## 4. 技术栈与目录

- 后端：Python 3.10+、FastAPI、Uvicorn。
- 前端：原生 HTML + CSS + JavaScript，无打包器、无 Node 运行时依赖；资源必须本地化，可完全离线运行。
- 数据库：SQLite（`app/core/db.py`，标准库 `sqlite3`，WAL 优先）；结构版本写入 `PRAGMA user_version`，升级必须版本化、可回滚、备份优先；题目写入按 Question dataclass 契约校验。
- 路径唯一来源：`app/core/config.py`。禁止依赖当前工作目录拼路径。
- 目录约定：
  - `app/api/`：底座级 HTTP 路由（健康检查、鉴权、导航、总线）。
  - `app/core/`：配置、路径、安全、日志等基础能力。
  - `app/core/question_contract.py`：题目跨边界数据契约（dataclass）。
  - 插件源码：不在本仓库，统一放在兄弟仓库 `jiuzhang-plugins/src/<id>/`；开发与发行布局
    都按 `JZO_PLUGIN_SOURCE_DIR` 或同级 `../jiuzhang-plugins/src` 解析（`app/core/config.py`
    的 `plugin_source_root()`）。发行包是纯净运行树，不再携带 `plugins/`；`install.bat`
    把底座放成 `jiuzhang-operator/`、插件仓库整体放成平级 `jiuzhang-plugins/`。
  - `static/`：宿主壳静态资源。
  - **分层铁律（2026-11-17 主公裁）**：每一层用**同一个标准**——问「这一层里的东西，还能按什么差异分开」。
    流程是一个差异维度，类型、实现、输入格式也都是，不属于不同的规则。
    继续往下开的条件：按某个维度能分出 ≥2 组、且每组 ≥2 个；
    **切出来会出现「一格只有一个文件」就不切，平铺。**
    一个模块只能归一个流程；**禁止设「公共」垃圾桶目录**；
    真正跨流程的基础能力（配置、路径、安全、日志、契约）留在 `app/core/`。
    新增模块必须先回答「它属于哪条流程」，答不出来就不许加进 `app/core/` 平铺。
    先例：`app/api/`、`app/bank_engine/`、`app/legacy/`。
    **深度封顶（2026-11-18 主公裁）**：
    ① 深度封顶 3 层：从 `app/`、插件 `src/<id>/`、`docs/` 起算，目录最多 3 级；
    第 3 层一律平铺，不许开第 4 层（`__pycache__` 等生成物不算结构）。
    ② 文件夹只按流程/功能分类开，不按文件数量开、不按流程步骤开；
    体积超线拆分（>1000 行必拆）＝同目录兄弟文件（靠文件名区分），不加层；体积口径沿用 §9 门禁与根 `AGENTS.md` 500 行红线
    （500 行左右为宜／551–1000 行记一笔／>1000 行必拆），不另立规则。
    ③ 真是两类独立功能就开两个文件夹（封顶内）；同一子组里长出两类 →
    回第 2 层升格为兄弟流程文件夹，不在第 3 层下套第 4 层。
    ④ 既有生命周期例外明文承认（不新增例外）：`app/core/pending/batch/`、`app/core/bank/engine/`、
    `app/core/plugins/lifecycle/` 三处「字面够格 2×2 但判平铺」属已裁生命周期例外，照归档判例保留；
    出处：`docs/archive/migration-blueprint/CORE_TARGET_TREE.md` §4。
    **证据目录豁免（2026-11-20 主公裁）**：`.system_generated/` 下的探针与证据产物不受层数限制
    （按产物自身结构组织即可）；`app/`、`static/`、`plugins/`、`docs/`、`tests/`、`scripts/`、`tools/`
    等代码与文档目录仍守 ≤3 层。
- 禁止在根目录堆放业务模块。

## 5. 安全规范

- 所有不可信输入（题目文本、答案、标签、来源、OCR/AI 输出、插件返回值、图片属性）在进入 DOM 前必须净化。
- 插件返回的 HTML 禁止 `<script>`、内联事件属性、`javascript:` URL、远程样式与 `@import`；宿主必须使用白名单净化。
- 图片只允许底座托管路径或 `asset://` 逻辑地址；禁止远程 URL、`data:`、`file:`。
- 修改类接口必须鉴权；写操作不得只靠前端隐藏按钮来保护。
- 密钥只从环境变量或本地 `.env` 读取，永不入库、永不写日志、永不进入插件上下文。
- 文件访问必须校验路径边界，拒绝 `..`、符号链接逃逸与任意扩展名。

## 6. 前端与可访问性

- 所有交互控件必须可用键盘操作，焦点可见；弹窗具备焦点陷阱、`Esc` 关闭与关闭后焦点恢复。
- 触控目标不小于 44px；在 375px 宽度下不得横向溢出。
- 状态不得只靠颜色传达；加载中的按钮必须同步 `disabled` / `aria-busy`。
- 尊重 `prefers-reduced-motion`；动画只用于反馈，不阻塞操作。
- 禁止使用正则后行断言（`(?<!...)`、`(?<=...)`），避免旧浏览器直接语法失败。

## 7. 验证与提交

- 修改后端后至少运行：`tests/test_question_contract.py`（涉及题目契约时）、启动服务并请求 `/healthz`。
- 有测试后必须运行 `unittest`（**不许引入 pytest**，见 `STACK.md` §6）：单模块用
  `.venv\Scripts\python.exe -m unittest tests.test_plugin_install_url`。
  **默认只跑改动沾到的测试模块（逐个 unittest）＋快门禁；全量 `tools/run_all_tests.py` 仅在大面积/契约级改动、发版收口、或主公点名时跑。不绿不 commit 不变（绿＝定向＋门禁绿）。2026-11-18 主公拍板。**
  全量回归逐模块跑 `for /f %f in ('dir /b tests\test_*.py') do .venv\Scripts\python.exe -m unittest tests.%~nf`，
  或 `.venv\Scripts\python.exe tools\run_all_tests.py`。
  `python -m unittest discover` 会因 `tests/` 无 `__init__.py` 收集到零个用例——2026-11-02 实跑是
  `Ran 0 tests in 0.000s / NO TESTS RAN`，**绿色假通过，比直接报错更危险**，别用。
  必须用 `.venv` 里的解释器——系统 Python 缺依赖，会把全部模块打成假报错。
- 新增契约必须带测试。
- 修改前端后必须在浏览器中实际打开页面验证，不得只依赖静态检查。
- 提交信息使用中文，说明“为什么”而不只是“改了什么”；需要时附时间戳。
- **AI 代理不得执行 `git push`、创建远端、改写历史或发布 Release，除非用户明确要求。**
- 不得修改 `LICENSE`；不得删除本文件中的铁律一与铁律二。

## 7.1 机械证据回传单（军令 #12，2026-10-23 起长期铁律）

主线工作流固定为三段闭环：**军令任务卡（下行）→ 机械证据回传单（上行）→ 云端复审**。
每次交付必须按 `docs/RECEIPT_TEMPLATE.md` 的单子逐项给证据，**严禁只写「全绿」「已完成」**。
五项缺一不可：

1. **【改动清单】**：新增/修改/删除了哪些文件（逐个点名，修改带行号或函数名）；
   并自查有没有动到禁改区——`LICENSE`、本文件铁律一与铁律二、`app/core/question_contract.py` 契约破坏性变更、用户 `data/` 目录。
2. **【包结构自检】**（涉及插件才填）：顶层目录名 == `plugin.toml` 的 `id`；
   声明 `[backend]` 时 `backend/` 目录真实存在且不 `import app`，未声明时不得有 `backend/`；
   附 AGPL-3.0 `LICENSE` 全文；`min_host_version` / `engine.host_version` 与当前底座版本的关系如实写明。
3. **【三查结果】**：`fetch(`、`parent.document`、`localStorage` 三项 grep 命中数（插件侧必须为 0）；
   请求 id 全部符合 `^[A-Za-z0-9_-]{1,80}$` 且不含点号（含点号必被宿主 `BAD_REQUEST_ID` 拒发）。
4. **【测试与探针】**：跑了哪些单测模块、各自 N/N 绿（解释器必须是 `.venv/Scripts/python.exe`）；
   真机探针跑没跑、判据 passed/total、截图与 `probe.toml` 的落盘路径；前端改动是否在浏览器里真人路径走过。
5. **【未决问题与偏离】**：欠账、与契约的偏离及处理理由、军令用词歧义时采的解释性口径、
   因环境限制**未验证**的部分——一律如实汇报，不用推测代替证据。

配套执行铁律：每完成一个大阶段立即 `git commit`（提交信息标注阶段），**测试不绿绝不许 commit**；
多阶段军令严禁一口气写完再提交，全部阶段干完后按授权统一 `git push`。回传单里的数字必须来自当次实测输出，
沿用旧证据要注明轮次。

## 8. AI 代理工作方式

1. 开工前先读本文件与 `PLUGIN_SPEC.md` §1 红线；其余章节按本次改动面查 `PLUGIN_SPEC.md` 顶部章节导航按需读；题目契约以 `app/core/question_contract.py` dataclass 为准（无独立 Schema 文件）。
2. 先确认范围，再动手；不擅自扩大改动面。
3. 严格遵守干净房间原则，不参考旧项目实现细节。
4. 如实报告验证结果；没有验证就明确说“未验证”，不得用推测代替证据。
5. 发现规范与实现冲突时，先停下来说明，不得静默绕过。
6. 变更影响契约、架构或验证方式时，同步更新文档。

---

## 9. 工程红线、门禁与常用命令

> 六工序多智能体工作流已于 2026-11-05 退役：角色卡、process skill、R05 与 skill-bank 均已删除，新工作流待定。
> 本节保留与具体流程无关的工程红线、门禁命令、常用命令与环境坑。

### 9.1 L0 红线（能脚本化的都挂在门禁里）

1. 铁律一干净房间：diff 中不得有任何来自旧项目的逐字内容。
2. 铁律二插件化：插件侧 `fetch(` / `parent.document` / `localStorage` 命中必须为 0；插件不得直连数据库、文件系统、环境变量；插件间不得直接调用。后端插件（`[backend]`）只准 import `jzo_plugin_sdk` / 标准库 / 三方库，`import app` 一律拒装。
3. 出网铁律：任何出网必须由界面当场点击发起，禁止定时器轮询与启动时顺手拉。
4. 底座不随包发布插件索引：仓库与发行包都不得含 `plugins.toml`。官方索引地址只许作为输入框默认值出现在 `static/js/plugins.js` 的 `DEFAULT_INDEX_URL` 一处（2026-12-01 主公裁决），不得内置镜像或插件 zip 地址；插件清单只由插件仓库发布，底座只访问输入框里的那一个地址。
5. 版本单一事实源 `app/__init__.py`；`plugin.toml` 顶层 `id` == 目录名、`[backend]` 与 `backend/` 目录成对出现、必带 AGPL-3.0 `LICENSE`。
6. `data/` 是用户财产，底座可写范围仅 `data/update_state.toml` 与 `data/workspaces/<id>/*.toml`。
7. 测试只能用 `.venv` 解释器逐模块跑；禁止 pytest、禁止 `unittest discover`（零用例假通过）。
8. `.bat` 必须纯 ASCII + CRLF；禁止正则后行断言；写接口必须鉴权。
9. `LICENSE` 与本文件铁律一、铁律二不得删改。
10. 单文件体积（2026-12-06 主公裁决＝铁律四现行口径）：≤550 行正常，451–550 行只记录；**551–1000 行「注意」——记一笔并输出，不强制拆；>1000 行必须拆**。机械判据在 `tests/test_file_size_contract.py`，`LEGACY_OVER_CEILING` 冻结台账只记录、不拦，但台账内 >1000 行的文件每次门禁必须输出一行 `[待拆] 文件名=N 行（存量超 1000，需拆）`，台账只减不增、拆完划掉；经用户裁决保留不拆的条目（`KEEP_OVER_1000`）改输出 `[保留] 文件名=N 行（裁决理由）`，不判红、不再催拆；快门禁只透出预警，不据此拦。

### 9.2 门禁命令

| 档 | 命令 | 时机 |
|---|---|---|
| 快门禁（秒级，只读） | `bash scripts/check-quick-gate.sh` | 每个阶段收尾；**不绿 = 未完成，不绿不 commit** |
| 收尾门禁（分钟级） | `bash scripts/check-release-gate.sh` | 发版前 |

### 9.3 常用命令与环境坑

| 命令 | 用途 / 坑 |
|---|---|
| `start.bat` | 唯一官方启动器：自隐藏；先探 65496–65505 单实例锁（同目录复用、异目录按 PID 清场），再按端口身份校验清理、固定 65496 起服并写 `data/.current_port`，健康后自动开 `/e`；`start.bat --stop` 全局停服 |
| `.venv\Scripts\python.exe -m unittest tests.<模块>` | 单模块测试；**系统 Python 会把全部模块打成假报错** |
| `.venv\Scripts\python.exe tools\run_all_tests.py` | 全模块回归，失败模块 → rc=1 |
| `bash scripts/check-quick-gate.sh` / `check-release-gate.sh` | 两档门禁 |
| `.venv\Scripts\python.exe tools\audit_code.py` | 静态红线（基线 ERROR 0 / WARN 34 / INFO 3） |
| `.venv\Scripts\python.exe tools\<名>_probe.py` | 真机探针，产物 `.system_generated/<探针名>/<tag>/probe.toml` + 截图 |
| `.venv\Scripts\python.exe tools\build_plugin.py --all` | 打插件 zip（写 `dist/`） |
| `build_release.bat` | 打底座纯净包（写 `dist/`，同时产出稳定名 `jiuzhang-operator.zip`；不含 `plugins/`、`plugins.toml`、`data/`、`tests`/`tools`/`.qoder`） |
| `.venv\Scripts\python.exe tools\clean_for_release.py --dry-run` | 发版前大扫除预演；**不带 `--dry-run` 会真删并跑 `git gc`，须主公当场授权** |

环境坑（每条都有过返工）：① `unittest discover` 零用例假通过；② `.bat` 非 ASCII 或非 CRLF 会哑弹；③ Git Bash 的 `find.exe` 抢占 PATH 会中断批处理；④ 无控制台时 `timeout`/`echo` 不可靠；⑤ `tools/verify_bank_empty.py` 曾写死 `E:\jiuzhang-operator` 盘符（已改为按 `__file__` 推导）；⑥ 探针需 playwright + chromium；`playwright` 已于 2026-11-18 主公拍板补入 `requirements.txt`（不钉版，首次安装时钉版）；⑦ 4 支探针手依 8765/8777（console_panel/fold/split/tab_group，2026-11-18 实测）、2 支写死 `dev-token-2026`，而底座令牌是一次性轮换——新探针禁止写死端口与令牌；⑧ 禁止 `taskkill /F /IM python.exe`；⑨ `JZO_LOCAL_TOKEN` 非空即令整套轮换失效；⑩ 工作树里他人的在途改动不得 stage/恢复。

### 9.4 交付证据口径

**唯一对外交付证据仍是 §7.1 机械证据回传单**（五项缺一不可）。门禁与验证的结构化结论作为回传单第 4 项的证据来源抄录，数字必须来自当次实测输出。

---

九章算术，算子至简。以此为碑，铭记今日。
