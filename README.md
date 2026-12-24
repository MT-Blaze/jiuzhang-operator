# 九章算子 (Jiuzhang Operator) —— 为独立教师打造的模块化数学题库底座

九章算子是一个**纯本地、免注册、插件化**的数学题库底座。一间空文件夹、一个 `install.bat` 就能装好，断网也能用：
不要邮箱、不要手机号、不要激活码，代码里根本没有授权校验那一类分支。
底座只负责四件事——鉴权、导航、数据总线、插件生命周期；题目渲染、录题、导入、组卷、讲义、
导出、AI 辅助一律由插件提供，插件坏了底座照样能用。

- **协议**：GNU Affero General Public License v3.0（AGPL-3.0-only），可自由使用、修改与分发；分发修改版本或通过网络提供服务时，须按 AGPL-3.0 开放对应源码。
- **出身**：干净房间（Clean Room）开发，全部代码从零手写，不复用任何历史项目代码。
- **插件**：官方插件与索引都在独立的 [jiuzhang-plugins](https://github.com/MT-Blaze/jiuzhang-plugins) 仓库，
  安装方式见下文「只读入口」与「自己写一个插件」。
- **数据**：题目以 [Question dataclass 契约](app/core/question_contract.py)为唯一交换格式，数学内容用 Markdown + LaTeX；
  题库是本机 `data/` 里的明文 SQLite，随时整目录拷走，卸载不销毁、不加密、不留水印。
- **运行**：Python **3.10 及以上**（3.10/3.11/3.12/3.13/3.14 都在支持范围，开发机实测 3.14.6）/ FastAPI；
  前端是原生 HTML、CSS、JavaScript，无构建链、无 Node 依赖、资源全本地。
- **AI**：只连你自己填在 `.env` 里的模型网关；不填密钥就显式降级为 Mock，其余功能照常。
  **绝不后台静默出网**——任何一次联网都必须由界面上的当场点击发起（[PLUGIN_SPEC.md](docs/PLUGIN_SPEC.md) §1.1–§1.5）。

## 为什么做这个

教师必须永远是工具的主人——这是九章算子每一条架构选择的出发点：

- **纯本地，防跑路**：题库是本机 `data/` 里的明文 SQLite，题目结构是公开的 dataclass 契约（`app/core/question_contract.py`，字段定义与校验同住一处）；断网能用，整目录拷走就能带着全部家当换机器，哪天项目没了，题一道不少。
- **万物皆插件**：底座只做鉴权、导航、数据总线与插件生命周期；录题、题库、组卷、讲义、AI 都是插件，不顺手就换掉那一支，不用改底座。
- **出网由你点头**：没有后台轮询、没有内置市场；每一次联网下载都必须由你在界面上当场点击发起，不点，一个字节也不发。
- **免费不可撤销**：免注册、免卡密、无回传、无远程禁用，是写进规范（PLUGIN_SPEC §1.1）与代码的硬约束，不是口号。

给开发者的三件必读：[PLUGIN_SPEC.md](docs/PLUGIN_SPEC.md)（契约唯一事实源）、其 §8「如何用 AI 写插件」、[`examples/template-plugin/`](examples/template-plugin/)（改三处即成自己的插件）。

## 快速开始

**方式一：一键安装（推荐给不使用命令行的老师）**

1. 新建一个**空文件夹**（路径含中文与空格都没关系，但别放进只读盘）。
2. 把 `install.bat` 放进这个空文件夹，双击运行。它会：
   - 从 Releases 下载最新纯净发行包 `jiuzhang-operator.zip`（不含 tests/tools
     等开发文件）；插件仓库 `jiuzhang-plugins` 仍下载 main 分支源码包；
   - 主镜像超时或失败自动切换备用镜像，不直连 GitHub 裸域；
   - 在当前文件夹生成两个平级目录：`jiuzhang-operator/`（底座）与
     `jiuzhang-plugins/`（插件源码），保留插件仓库完整结构；
   - 在根目录生成「如何迁移旧数据.txt」，然后把临时压缩包清理干净；
   - 自动调用 `jiuzhang-operator/start.bat` 启动服务并打开浏览器。
3. 迁移旧数据：把旧版本根目录下的 `data/` 整个复制到 `jiuzhang-operator/data/`
   （同名合并即可），题库、图片、配置与备份都会原样继承；具体步骤见生成的说明文件。
4. 想要 AI 能力就在 `jiuzhang-operator/` 下建一个 `.env`（该文件已被 `.gitignore`
   拦住，绝不会进版本库）：

   ```ini
   JZO_AI_BASE_URL=https://你的网关地址/compatible-mode/v1
   JZO_AI_API_KEY=你的密钥
   JZO_AI_MODEL=模型名
   JZO_LOCAL_TOKEN=自定义一个本地写令牌        # 可选；不填则首启生成 data/.local_token
   ```

   不建 `.env` 也能用，只是 AI 那一步降级为 Mock。密钥永不入库、永不写日志、永不进插件上下文。
5. 日常启动仍双击 `jiuzhang-operator/start.bat`（唯一官方启动器）：黑框一闪即隐。它先探测
   `65496`～`65505`（含 `data/.current_port` 记录的上次端口）找已运行的九章算子——**同一个目录**
   就直接打开浏览器并退出（点多少次都只有一个实例）；**换了安装目录**就按端口找到 PID 清掉旧实例
   再重启。身份校验看 `/healthz` 是否回 `jiuzhang-operator`，或命令行是否含 `app.main:app`，
   陌生程序绝不误杀。随后在后台静默拉起 65496 端口服务，等 `/healthz` 真正应答后自动打开浏览器，
   并把实际端口写入 `data/.current_port`。它同时负责自愈 pip（缺 pip 先 `ensurepip`，修不好再重建
   `.venv`）与装依赖；全部过程写入 `data/launcher.log`，排查故障就看这个文件。
   停止后台服务：在 `jiuzhang-operator/` 下执行 `start.bat --stop`（清掉扫到的所有九章算子实例，
   不碰其他程序）。
6. 浏览器落在智能工作台 `http://127.0.0.1:65496/e`；设置与控制页在 `/settings`（左栏底部齿轮）。
   端口固定为 `65496`，不再顺延换口；若该端口被**别的程序**占用，启动器会报出占用者的 PID 和进程名
   并停止，不会误杀它。

**改插件源码即时生效（无需重装）**：插件代码全机只有一份，放在与底座平级的
`jiuzhang-plugins/src/`（底座按 `../jiuzhang-plugins/src` 自动发现；开发工作树同样如此）。
修改其中的前端或后端源码后，直接刷新浏览器里的 `/e` 即可看到新效果，不用重新安装、
不用设置环境变量、不用重启底座。

工作台顶部的模型徽标会写明当前用的是谁：绿色「真实模型 · <模型名> · <接口主机>」即已接通，
红色「Mock 降级」表示没有密钥。多厂商切换与密钥边界见 [PLUGIN_SPEC.md](docs/PLUGIN_SPEC.md) §2.1、[STACK.md](docs/STACK.md) §1.6。

**方式二：命令行启动**

```bash
cd E:\jiuzhang\jiuzhang-operator
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 65496
```

**Python 版本与备份压缩**：备份打包优先用 zstd——**Python 3.14** 自带标准库 `compression.zstd`；
**3.10~3.13** 想保持同一档压缩，`pip install zstandard` 即可。两者都没有时底座不会崩，
自动降级到标准库 gzip 继续备份（读侧按文件头魔数分辨格式，所以老包照样能恢复，
只是解 zstd 包需要那台机器有上面两种能力之一）。版本低于 3.10 一律不支持：全仓 197 个 `.py`（`app`/`tests`/`tools`/`examples`）已用
`ast.parse(..., feature_version=(3, 10))` 机械复核过语法，零不兼容；`start.bat` 的提示也写 3.10+。
（曾经的两个坑：`app/core/plugin_update.py` 的 f-string 里嵌套同类引号、备份层写死
`from compression import zstd`——都只在 3.12/3.14 才成立，现已改到 3.10 可用。）

写入类接口需要本地令牌（`JZO_LOCAL_TOKEN`，或首启生成的 `data/.local_token`，权限 0600）：

```bash
curl -X GET http://127.0.0.1:65496/healthz
```

```json
{ "status": "ok", "service": "jiuzhang-operator", "version": "1.3.0", "time": "2026-10-21T12:00:00+00:00" }
```

题目字段（`options` 是 `{key, content}` 数组、答案形态由 `answer.kind` 声明）一律以
[app/core/question_contract.py](app/core/question_contract.py) 为准，写法不符会被写入侧拒绝并给出可读原因。

## 只读入口

| 路径 | 内容 |
| --- | --- |
| `/` 或 `/workspace` | 智能工作台（四区：入口与插件 / 画布 Tabs / 上下文 / 输出） |
| `/settings` | 设置与控制（插件管理、更新、在线索引、手动装 zip、启动行为） |
| `/plugins` | 插件索引页（自己填 TOML/JSON 索引地址；拉清单只读，装包逐条点击） |
| `/about` | 底座介绍页 |
| `/healthz` | 健康检查 JSON（含 `boot_id`，是「新进程真起来了」的唯一凭据） |
| `/api/plugins` | 已加载插件清单（`rejected[]` 列出未通过校验的插件与中文原因） |
| `/spec/question`、`/spec/plugin`、`/api/openapi.json` | 题目契约、插件规范、机器可读接口描述 |

## 自己写一个插件

插件就是**一个标准 zip 包**：不需要注册、不需要编译、不用改底座，解压即用。
官方插件与索引见 [jiuzhang-plugins](https://github.com/MT-Blaze/jiuzhang-plugins) 仓库。最短路径三步：

1. 复制 [`examples/template-plugin/`](examples/template-plugin/)（成品包
   [`template-plugin.zip`](examples/template-plugin.zip)），改三处——清单里的 `id`/`name`（**目录名与 `id` 一字不差**）、
   `dist/plugin.js` 顶部的 `PLUGIN_ID`、入口页界面；
2. 照最小清单填 `plugin.toml`（字段表见 [PLUGIN_SPEC.md §2.3.2](docs/PLUGIN_SPEC.md)）：`entry.frontend` 必须在 `dist/` 下，
   根目录带 AGPL-3.0 的 `LICENSE`；纯前端插件不写 `backend`，需要进程内后端能力就加
   `[backend]` 并把代码放进 `backend/`（只能 import `jzo_plugin_sdk` / 标准库 / 三方库，§2.2.1）；
   要接管中央画布就加 `"slots": ["stage.center"]` 与 `stage` / `bus` 声明（§2.4）；
3. 把 zip 拖进工作台任意位置，或在「设置与控制 → 插件」里装，然后打开 `/api/plugins` 看自己的 id 有没有出现。

消息封包、`bank.*` 白名单、事件总线、能力路由 `command.list` / `command.execute` 与安全边界，
契约唯一事实来源是 [PLUGIN_SPEC.md](docs/PLUGIN_SPEC.md)；接口速查见 [API_REFERENCE.md](docs/API_REFERENCE.md)。
**让 AI 代写插件**的整段提示词、模板用法与装后三查，见 [PLUGIN_SPEC.md §8「如何用 AI 写插件」](docs/PLUGIN_SPEC.md)。

## 开发这个仓库

- 铁律与验证口径：[AGENTS.md](docs/AGENTS.md)（干净房间、插件化、安全、可访问性、提交与回传单）；
  技术语法规约：[STACK.md](docs/STACK.md)。
- 测试**不引入 pytest**，必须用 `.venv` 里的解释器逐模块跑：
  `.venv\Scripts\python.exe -m unittest tests.test_editor_contract`。
- 目录骨架：`app/`（底座路由与核心）、`static/`（宿主壳）、`schemas/`（跨边界契约）、
  `examples/`（模板与示例）、`tests/`（契约测试）、`tools/`（打包与真机取证脚本）。
- 插件源码不在本仓库：开发时按 `JZO_PLUGIN_SOURCE_DIR` 读取，缺省探测同级
  `../jiuzhang-plugins/src`；`install.bat` 把插件仓库整体放成与底座平级的
  `jiuzhang-plugins/`，发行包本身不再携带 `plugins/`。

## 许可与社区

本项目以 [GNU Affero General Public License v3.0](LICENSE)（AGPL-3.0-only）发布，可自由使用、修改、分发（含商业用途）；分发修改版本或通过网络提供服务时，须按 AGPL-3.0 提供完整对应源码并保留许可证与版权声明。
个人版的免费与开源承诺已写成对插件作者的硬约束（PLUGIN_SPEC §1.1），不是 README 上的一句口号。

欢迎提需求、报 bug、换题库、做插件：QQ 群 `1105273716`，扫码 <https://qm.qq.com/q/WMqM5l8YQc>。

![九章算子官方交流群](static/assets/qq-group.png)

## 文档导航

根目录只留项目门面，核心文档统一收在 [`docs/`](docs/)：

| 文件 | 作用 |
| --- | --- |
| [docs/AGENTS.md](docs/AGENTS.md) | 开发与 AI 代理铁律：干净房间、插件化架构、数据契约、安全、验证与提交 |
| [docs/PLUGIN_SPEC.md](docs/PLUGIN_SPEC.md) | 插件契约唯一事实来源（含 §8「如何用 AI 写插件」） |
| [docs/API_REFERENCE.md](docs/API_REFERENCE.md) | 插件接口速查与宿主 Agent Prompt 契约 |
| [docs/PROJECT_MEMORY.md](docs/PROJECT_MEMORY.md) | 架构决策记录（ADR）与欠账账本 |
| [docs/STACK.md](docs/STACK.md) | 技术栈、语法规约与红线条款 |
| [docs/内测安装与使用指南.md](docs/内测安装与使用指南.md) | 面向零技术基础老师的完整安装与使用步骤 |
| [docs/handoff/README.md](docs/handoff/README.md) | 军令与机械证据回传单（脚本生成、可复算） |
| [docs/archive/v0.6.3-bank-audit.md](docs/archive/v0.6.3-bank-audit.md) | v0.6.3 灌库校验与题型纠偏的历史基线 |

---

九章算术，算子至简。以此为碑，铭记今日。

详细更新日志见 Releases 页面；架构决策与开发进度见 docs/ 目录。
