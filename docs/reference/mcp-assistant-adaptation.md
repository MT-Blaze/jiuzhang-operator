# MCP 助手录入链（org.jiuzhang.editor）参考复用说明

- 日期：2026-12-30
- 参考项目：`JudgePeach/math-question-bank`（上游 main，AGPL-3.0-only）
- 授权：按 `docs/AGENTS.md` §1 的 2026-12-24 授权例外复用；每个改编文件头保留
  「源自 JudgePeach/math-question-bank，AGPL-3.0-only，已修改」声明。
- 复用范围：参考项目 `mathbank/mcp_*.py`、`scripts/mathbank_mcp.py` 与其测试体现的
  stdio JSON-RPC / 待审工作区 / 预检码 / 客户端配置思路。未复制参考项目的数据库、真题数据、
  图片、字体或 `.sty` 模板。

## 一、接入方式

stdout 只用于 JSON-RPC 2.0，日志/诊断走 stderr；进程内不依赖运行中的宿主即可响应
`--help` / `--list-tools` / `tools/list` / `prompts/list` 与只读检索（直读只读 SQLite 快照）。

```powershell
# 直接查看帮助与工具清单（无需启动宿主）
E:\jiuzhang\jiuzhang-operator\.venv\Scripts\python.exe -IBu E:\jiuzhang\jiuzhang-operator\scripts\jiuzhang_mcp.py --help
E:\jiuzhang\jiuzhang-operator\.venv\Scripts\python.exe -IBu E:\jiuzhang\jiuzhang-operator\scripts\jiuzhang_mcp.py --list-tools

# Claude Code / Codex 客户端里注册的 stdio 命令就是上面这一条（不带 --help）
```

- 读工具：`get_capabilities` / `search_knowledge_points` / `search_questions` /
  `get_questions` / `get_question_images` / `get_statistics` / `sample_questions` 等直读
  `<工作区>/banks/org.jiuzhang.bank-engine.v2.db` 只读事务（`?mode=ro` + `PRAGMA query_only`），
  不建库、不迁移、不写库。
- 写链路：`submit_questions` / `preview_import` / `commit_import` / `export_paper` 走本机
  宿主 HTTP（`127.0.0.1` + 当前端口），每次写请求前重新读取 `data/.local_token` 放入
  `X-JZO-Token`（一次性、用后即焚，绝不缓存/打印/写日志）。
- 宿主路由（plugin `org.jiuzhang.editor` 后端，位于 `backend/assistant_mcp/routes.py`）：
  - `POST /api/assistant/mcp/submit`（写令牌）提交题卡到助手待审工作区；
  - `POST /api/assistant/mcp/preview`（写令牌）格式/契约/查重预检并签发预检码；
  - `POST /api/assistant/mcp/import`（写令牌）凭预检码入库，逐题回执幂等；
  - `GET /api/assistant/mcp/batches/{batch_id}` / `GET /api/assistant/mcp/workspace` 只读状态；
  - `GET/POST /api/assistant/mcp/setup` 客户端配置查询/写入/移除（POST 需写令牌且仅本机回环）。
- 代理解析：MCP 进程定位插件包顺序为 `JZO_MCP_PACKAGE_DIR` → `JZO_PLUGIN_SOURCE_DIR` →
  `JZO_PLUGINS_DIR` → `operator/plugins` → 同级 `../jiuzhang-plugins/src`。
- 路径口径：数据根 `JZO_DATA_DIR`（默认 `jiuzhang-operator/data`），工作区由
  `data/current_workspace` 决定；端口取 `JZO_PORT` → `data/.current_port` → 65496。

## 二、客户端配置片段

### HTTP 配置入口（推荐）

```powershell
# 只读查询状态与可复制片段（不需要令牌）
curl http://127.0.0.1:65496/api/assistant/mcp/setup?client=claude_code

# 写入 / 移除（需要紧贴请求前读取 data/.local_token 的一次性令牌）
curl -X POST http://127.0.0.1:65496/api/assistant/mcp/setup ^
  -H "X-JZO-Token: <data/.local_token 当前值>" -H "Content-Type: application/json" ^
  -d "{\"client\":\"codex\",\"action\":\"configure\"}"
```

支持的客户端：`claude_code`、`codex`、`claude_desktop`、`workbuddy`、`antigravity`；
`doubao` / `other` 只读返回手动配置片段。写入只改 `jiuzhang` 这一个条目（Codex 使用
`# Jiuzhang MCP begin/end` 标记块，JSON 客户端保留 BOM/CRLF/无关字段），重复写入幂等，移除还原。

### Claude Code（`~/.claude.json`）

```json
{
  "mcpServers": {
    "jiuzhang": {
      "type": "stdio",
      "command": "E:\\jiuzhang\\jiuzhang-operator\\.venv\\Scripts\\python.exe",
      "args": ["-IBu", "E:\\jiuzhang\\jiuzhang-operator\\scripts\\jiuzhang_mcp.py"]
    }
  }
}
```

### Codex（`~/.codex/config.toml`）

```toml
# Jiuzhang MCP begin
[mcp_servers.jiuzhang]
command = "E:\\jiuzhang\\jiuzhang-operator\\.venv\\Scripts\\python.exe"
args = ["-IBu", "E:\\jiuzhang\\jiuzhang-operator\\scripts\\jiuzhang_mcp.py"]
# Jiuzhang MCP end
```

其余 JSON 客户端使用 `{"mcpServers": {"jiuzhang": {"command": ..., "args": [...]}}}`；
`workbuddy` / `claude_code` 额外带 `"type": "stdio"`。配置不入 `data/`，不接收浏览器传来的路径。

## 三、工具清单与九章映射

| 工具 | 九章落地 | 说明 / 差异 |
| --- | --- | --- |
| `get_capabilities` | 只读库字典 + 工作区说明 | 返回题型/难度/模块/学科/知识点可得性、提交上限与能力边界 |
| `search_knowledge_points` | `dim_knowledge_points` | 返回 code/name/路径；`compulsory/chapter/knowledge` 仅按 `chapter_knowledge_map` 尽力匹配 |
| `search_questions` | v2 关系表只读查询 | 题号 `q_` id，`seq_num` 为按入库时间倒序的列表序号；无主/辅考点与变式组 |
| `get_questions` | stems/options/answers/solutions/images/knowledge/source | teaching / evidence / student 三层次；`image_roles` 内联图片预算 8 幅/4 MiB |
| `get_question_images` | `question_images.path` + `uploads/` | 只解析 `/static/uploads/<安全文件名>`，拒绝链接/越界/超限 |
| `get_related_questions` | 无对应字段 | 明确报错：九章没有变式组，不做相似题推断 |
| `get_statistics` | 聚合计数 | group_by: type/difficulty/source/compulsory/chapter/knowledge |
| `sample_questions` | 全量命中 id 的确定性随机抽样 | 同 seed 可复现 |
| `submit_questions` | 助手待审工作区 SQLite（`mcp_workspace.db`） | 不写主库；字段契约走 `jzo_plugin_sdk.questions`；重复提交同内容返回同批次 |
| `get_submission_status` | 工作区 + 主库回执核对 | 返回 saved/remaining/format_issues/receipts（含 deleted/seq_num） |
| `preview_import` | 格式 + 契约 + 主库/批内查重 | 复用 editor 待审池 `similarity_report` 与 `jzo_plugin_sdk.dedupe` 指纹；通过项生成 64 位预检码 |
| `commit_import` | `bank.provider.create_question` | 预检码签名校验；确定性 `q_` 目标 ID + 逐题回执，重试/断点回执幂等；跳过 blocked |
| `get_import_catalog` | `dim_textbooks` / `dim_textbook_chapters` / `dim_modules` | 九章无强制教材版本/册章节分类，作为目录参考 |
| `read_import_material` | 无对应上传通道 | 明确报错：九章 MCP 暂不支持材料编号/按页取材 |
| `search_papers` | paper-gen `paper_gen_record_*.toml` | 读现有正式组卷记录（`pr_...`），不写记录 |
| `get_paper` | paper-gen 记录 + 只读题库摘要 | `draft_id` 暂存选题明确报错 |
| `plan_paper` | 只读筛选 + 最大基数配额匹配 | 沿用参考匹配算法；`avoid_related` 仅为兼容，不排除相似题 |
| `stage_paper` | 无对应 UI 入口 | 明确报错：组卷插件暂无「助手选题」暂存入口 |
| `export_paper` | 调用 `/api/paper-gen/export` | 学生/解析/答案原位 PDF、Word、TeX、全套归档；产物落 `<工作区>/mcp_exports/<id>/`；不保存试卷 |
| `get_shared_cart` | 无共享选题篮编号机制 | 明确报错，不伪造复核能力 |
| `propose_corrections` / `get_correction_status` | 无校订建议队列 | 明确报错，不直接改库 |
| `prompts/list` / `prompts/get` | 5 个九章口径示例模板 | 不再承诺暂存试卷、共享选题篮与校订队列 |

## 四、未移植 / 降级项与取舍

1. **不写主题库**：`submit_questions` 落在独立待审工作区（SQLite + TOML 文本列），
   没有直接写 editor 待审池 `pending.db`；这样保留参考项目的「预检码 + 逐题回执 + 幂等重试」，
   同时复用 editor 的契约校验与查重引擎。教师确认入库走后仍生成正式 `q_` 题。
2. **题号口径**：参考项目用整数 ID 与网页 `seq_num`；九章用稳定 `q_` ID，`seq_num` 仅作
   按入库时间倒序的列表序号（会随增删变化），所有工具输出同时保留两者。
3. **主/辅考点**：九章 `question_knowledge_map` 任一关联即算，`knowledge_point_role`
   保留 `main/auxiliary/all` 入参但按 `all` 处理；`knowledge_point_status=suggested` 按无结果处理。
4. **材料与配图**：未移植 `mcp_materials.py`（PDF/Word 上传、按页预览、裁图、`[[图N]]` 回填）。
   `read_import_material` 会明确报错；`submit_questions` 拒绝 `material_id` 与非空 `figures`；
   正文里的 `[[图N]]` 成为阻塞项。配图请先在九章网页端补齐。
5. **选题篮共享 / 校订建议**：九章无对应宿主能力，相关工具明确报错；项目不伪造成功回包。
6. **组卷映射**：`search_papers` / `get_paper` 读 paper-gen TOML 记录；`plan_paper` 只读选题；
   `stage_paper` 明确不可用；`export_paper` 转调纸面导出，其中 `both` 或两份 Word 会落为
   paper-gen 的 `bundle` 归档 ZIP，TeX 包固定同时含学生版与解析版源码。PDF/Word 导出依赖
   本机 XeLaTeX / Pandoc（缺失时 paper-gen 返回可读错误）。
7. **参考项目未搬运项**：`mcp_workspace_api.py` 的材料/评审网页交接、`mcp_review_api.py` 的
   校订事务、`mcp_cart.py` 的选题篮存储、SQLAlchemy 模型与 `document_import_receipts` 表均未搬运，
   对应语义由上述九章工作区/回执表或明确报错替代。
8. **查重口径**：preview 复用 editor 待审池的 `similarity_report`（同题/高度相似即 blocked），
   block 理由给出 `existing_ids`、`existing_seq_nums`、`same_batch_numbers`，不提供绕过开关。

## 五、安全口径

- 工具入参绝不接受数据库路径、上传目录、宿主 URL、令牌或文件路径；ID 严格匹配
  `^q_[A-Za-z0-9_-]{8,64}$`，批次号 32 位十六进制，预检码 64 位十六进制。
- 写接口一律 `X-JZO-Token`（`require_write_token`，令牌用后即焚并轮换），且只接受本机回环来源；
  MCP 客户端每次写请求前重读 `data/.local_token`，不向错误端口发送令牌（先验 `/healthz` 服务名）。
- 错误文案只给可读中文原因，不包含令牌、绝对路径、SQL 或堆栈；`tools/call` 未预期异常统一
  回复「操作未确认，请先核对批次状态，避免重复提交」。
- 图片读取只认数据库里的 `/static/uploads/<名>`，文件名白名单、非符号链接、目录边界校验、
  8 MiB 读取上限与 4 MiB 传输预算；远端 URL / `data:` / 绝对路径一律拒绝。
- 入库幂等：批次 ID 与每张题卡目标 `q_` ID 由规范化内容哈希确定性派生；提交回执落工作区
  `mcp_receipts`，重试复用原回执；若目标题已存在则恢复回执而不重复创建。
- `data/` 写入范围：宿主端口令轮换、当前工作区 `mcp_workspace.db`、`mcp_exports/`；
  不触碰生产 `pending.db` / `banks/*.db`（由现有 bank provider 正常写入路径负责）。

## 六、文件与测试

- 插件后端：`jiuzhang-plugins/src/org.jiuzhang.editor/backend/assistant_mcp/`
  （`server.py`、`tools.py`、`schemas.py`、`client.py`、`reader*.py`、`media.py`、
  `papers.py`、`export.py`、`format.py`、`workspace.py`、`service.py`、`routes.py`、
  `config.py`、`prompts.py`、`paths.py`）。
- stdio 入口：`jiuzhang-operator/scripts/jiuzhang_mcp.py`；宿主路由汇总挂载点：
  `org.jiuzhang.editor/backend/api/__init__.py`。
- 测试：`jiuzhang-plugins/tests/test_mcp_assistant.py`（临时目录、临时插件副本、临时题库库、
  临时 HOME，不联网、不碰生产库）：JSON-RPC 握手与错误、读工具与临时题库检索统计、
  submit→preview→commit 幂等与重复拒绝、写令牌鉴权与轮换、配置写入幂等可逆与 setup HTTP 入口。

```powershell
cd E:\jiuzhang\jiuzhang-plugins
..\jiuzhang-operator\.venv\Scripts\python.exe -m unittest tests.test_mcp_assistant
```
