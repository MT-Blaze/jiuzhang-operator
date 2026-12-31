# API_REFERENCE.md — 九章算子插件开发接口参考（喂 AI 专用）

> 本文是**插件开发者与 AI 代写插件**的接口速查手册，覆盖三层通道：
> ① 插件 ↔ 宿主的消息协议（postMessage）；② 宿主代转的数据通道（`bank.*` / `basket.*` / `draft.*`）；
> ③ 事件总线（EventBus / JzoBus）与后端 HTTP 端点。
> 另附 §6「Agent Prompt 契约」（对话 / 拆题 / 审题三个宿主 Agent，并入自原 `PROMPT_SPEC.md`，插件不经该通道）。
> 契约的唯一事实来源是 [PLUGIN_SPEC.md](PLUGIN_SPEC.md)；本文与它冲突时以 PLUGIN_SPEC 为准。
> 对应底座版本：v1.2.0（军令 #11 起新增 `bank.dashboard_stats` / `bank.dashboard_heatmap` 两个数据看板通道；
> 军令 #19 新增能力路由字典 `command.list` / `command.execute`，见 §2.18；
> 终极军令把底座 `app/` 与 `static/js` 按功能拆到单文件 ≤800 行，接口与消息协议不变，仅升次版本号）。

> **2026-12-15 精简变更（第一批）**：以下官方插件零调用的 Host API 方法已从宿主中继与白名单移除：
> `bank.random` / `bank.create` / `bank.delete` / `bank.review` / `bank.topic_notes` / `bank.sources` / `bank.topics` / `bank.engine_exam_points` /
> `basket.add` / `basket.active_add` / `meta.scenes` / `meta.tags` / `meta.tag_remember` / `pending.reidentify` / `pending.reidentify_spans` /
> `agent.refine` / `plugins.list` / `workspace.state` / `plugin.install_url` / `stage.open_editor` / `norm.*`。
> 同时退役的后端路由：`/api/questions`、`/api/tikz/*`、`/api/pending/reidentify*`、`/api/pending/pool/collect`、`/api/bank/provider/candidates`、`POST /api/bank/provider`、`/api/bank/engine/questions/{id}`、`/api/bank/engine/focus-trees/*`、`/api/bank/engine/linkage/chapter-tree` 与考点/考向挂接兼容路由。
>
> **2026-12-15 精简变更（第二批）**：无前端入口的旧题库/题篮兼容面一并退役，宿主中继已移除对应 `bank.*`/`basket.*` 方法与 HTTP 路由：
> `GET /api/bank/plugins/{plugin_id}/topics`、`.../topics/{topic_id}/notes`、`.../review`、`.../random`、`.../questions/{question_id}/sources`、
> `POST /api/bank/plugins/{plugin_id}/questions`、`DELETE /api/bank/plugins/{plugin_id}/questions/{question_id}`、`POST /api/basket`、
> `GET /api/bank/engine/dict/{table}/{row_id}` 与 `.../references`。
> 引擎内部 provider 能力 `create_question` / `delete_question` / `update_question`（含 `sources`）/ `question_sources` 仍保留：
> 查重池合并追加来源依赖 `question_sources` 与 `update_question(sources=...)`。
>
> **2026-12-24 组卷排版 v2.0.0 变更**：① 恢复 `basket.add` 中继与 `POST /api/basket`（组卷左栏入篮）；
> ② `bank.list` / `/api/bank/plugins/{id}/questions` 的 `textbook` / `chapter` / `topic` 重新接通
> `dim_textbooks` → `dim_textbook_chapters` → `chapter_knowledge_map` → `question_knowledge_map`，
> 知识点即考点（任一关联命中即算，无主/辅角色），新增 `rules` 多条关键词条件（最多 8 条）与空格多词 AND、`#题号`；
> ③ 新增 `bank.paper_catalog`（`GET /api/bank/paper/catalog`）供筛选级联；
> ④ 组卷排版自有后端 `/api/paper-gen/*` 与宿主中继 `paper.config_*` / `paper.records_*` / `paper.preview` / `paper.export` /
> `paper.pandoc_status`（模板/记录按工作区写 TOML，预览与导出由 XeLaTeX 编译）；旧 `/api/paper-templates` 与
> `paper.templates_load/save`、`paper_gen_templates.toml` 退役；
> ⑤ 新增最小通用 AI 调用 `POST /api/ai/complete` 与中继 `ai.complete`（仅 `ai:invoke`，复用 AI 配置中心）。

---

## 0. 三十秒上手（给 AI 的硬约束）

1. 插件跑在 `sandbox="allow-scripts"` 的 iframe 里：**没有** fetch / XHR / localStorage / 父窗口 DOM。
   一切数据都要经 `window.parent.postMessage` 向宿主申请（协议 `jzo-plugin/1`）。
2. 请求封包的 `id` 必须匹配 `^[A-Za-z0-9_-]{1,80}$`——**不要拿带点号的插件 id 拼请求 id**
   （会被宿主当场拒发 `BAD_REQUEST_ID`）。官方写法：`"p" + 自增序号 + "_" + Date.now().toString(36)`。
3. 写操作（`bank.update` / `bank.engine_create` / `pending.*` 写 / `basket.*` 写等）需要清单里声明
   `permissions: ["questions:write"]`；写令牌由宿主代取代填，插件永远看不到令牌。
4. 只用原生 JS/CSS；公式一律 Markdown + LaTeX（`$...$` / `$$...$$`）；不引 CDN（CSP 会拦死）。
5. 通知（notification）必须幂等；请求（request）必须回响应，不认识的方法回 `UNSUPPORTED_METHOD`。

---

## 1. 消息协议（jzo-plugin/1）

三种封包，字段 `protocol` 恒为 `"jzo-plugin/1"`。

### 1.1 请求（插件 → 宿主，申请数据）

```json
{
  "protocol": "jzo-plugin/1",
  "id": "p1_lz4x8a",
  "kind": "request",
  "method": "bank.list",
  "payload": { "grade": "高一", "page": 1, "page_size": 12 }
}
```

### 1.2 响应（宿主 → 插件，原样带回 id）

成功：

```json
{ "protocol": "jzo-plugin/1", "id": "p1_lz4x8a", "kind": "response", "ok": true,
  "result": { "items": [ ... ], "total": 0, "page": 1, "page_size": 12, "total_pages": 0 } }
```


失败（`code` 常见值见 §1.4）：

```json
{ "protocol": "jzo-plugin/1", "id": "p1_lz4x8a", "kind": "response", "ok": false,
  "error": { "code": "BAD_REQUEST", "message": "缺少待写入的 question 对象", "retryable": false } }
```

### 1.3 通知（双向，单向不等回复，必须幂等）

宿主发给插件的方法/事件：

| method / event | kind | 载荷与义务 |
| --- | --- | --- |
| `plugin.activate` | request | 初始化并回 `{"ready": true}`；`payload.slot === "stage.center"` 表示接管中央画布。**30 秒内必须回** |
| `plugin.deactivate` | request / notification | 请求态回 `{"ready": false}`；通知态（`payload.reason === "lru"`）是休眠前尽力告知，不等回复 |
| `question.render` | request | 按 `payload.slot` 渲染 `payload.question`，回 `{"html": "...", "height": 数字}`；返回的 HTML 会被宿主白名单净化 |
| `ui.params.changed` | notification | `{pluginId, key, values, revisions, by}`；挂载时会补发一次当前值 |
| `theme.changed` / `locale.changed` / `question.updated` | request | 回 `{"accepted": true}` 即可 |
| `system.question_updated` | notification | 有题被创建/修改/删除/合并后宿主广播（`action` 为 `create`/`update`/`delete`/`merge`）；订阅端建议做 260–300ms 去重 |
| `basket.changed` | notification | `{action: "add"/"remove"/"clear", total, pluginId}` |
| `system.open_editor` | notification | 只发给录题插件：`{question_id, from}`，要求全量回填表单 |
| `plugin.updated` | notification | 插件被热更新后宿主广播 `{id, from, to}`；正占画布的插件会被重载 iframe |

插件可以发给宿主的通知（白名单外一律丢弃并在底栏记账）：

| event | 载荷 | 用途 |
| --- | --- | --- |
| `region.dock` | `{text, level?, tone?, detail?}`（`text` ≤200 字，纯文本） | 往底部「输出日志区」写一行；`level`/`tone` 为 `warn`/`error` 时连同 `detail` 自动归档进【报错诊断】 |
| `region.left` / `region.right` | 任意 | 预留：宿主接受但不解释 |
| `stage.selection` | `{question_id, ...}` | 告知宿主当前选中题（AI 副驾感知用） |
| `system.open_editor` | `{question_id, from?}` | 请宿主开录题工作台并注入题号（三端分离的唯一改题入口） |
| `system.return_from_editor` | `{plugin_id}` | 保存后回到来源页签 |
| `system.editor_close` | `{plugin_id}` | 保存成功 1 秒后自动收起编辑页 |

清单里的声明位置：`"bus": {"subscribe": [...], "publish": [...]}`（各 ≤8 条；
`layout.*` 与 `ui.params.*` 永远发不出去）。

### 1.4 常见错误码

| code | 含义 |
| --- | --- |
| `UNSUPPORTED_METHOD` | 方法不在宿主白名单（§2 之外一律拒） |
| `BAD_REQUEST_ID` | 请求 `id` 不匹配 `^[A-Za-z0-9_-]{1,80}$`，本次未转发 |
| `BAD_REQUEST` | 载荷缺字段或形状不对（人话在 `message` 里） |
| `FORBIDDEN` | 写方法未声明 `questions:write` 权限 |
| `RATE_LIMITED` | 每页签 10 秒最多 80 次转发，稍后再试 |
| `HOST_4xx` / `HOST_5xx` | 后端接口拒绝；`retryable` 为真可重试 |
| `INVALID_PAYLOAD` | 插件自己回的载荷错误（插件 → 宿主方向） |
| `COMMAND_NOT_FOUND` / `COMMAND_TARGET_MISSING` / `COMMAND_NOT_READY` / `COMMAND_LOOP` / `COMMAND_FAILED` / `COMMAND_DENIED` / `COMMAND_RESULT_TOO_LARGE` / `COMMAND_RESULT_INVALID` / `COMMAND_BUSY` / `COMMAND_LIMIT` | 能力路由字典的调度失败，逐条含义见 §2.18 |

限流与超时：单页签 80 次 / 10 秒；单次转发 20 秒超时；宿主对插件请求 30 秒超时。

---

## 2. 数据通道（宿主代转的 `bank.*` / `basket.*` / `draft.*`）

插件发 `kind:"request"`，宿主按方法查后端再回 `result`。
**插件在 payload 里自报 `plugin_id` 一律被忽略**——身份只来自页签。

两类题库要分清：

- **插件自带 / 页签路由**：`bank.list` / `bank.stats` 按页签自己的 id 路由；
- **活跃公共题库**（provider，默认 `org.jiuzhang.bank-engine`）：`bank.get` / `bank.update` / `bank.engine_meta` / `bank.engine_knowledge` / `bank.engine_create` / `bank.dashboard_stats` / `bank.dashboard_heatmap` / `bank.dedupe_groups` / `bank.dedupe_merge`，跨页签共享。

### 2.1 题目标准结构（出参逐字符合 Question dataclass 契约 3.1，见 `/spec/question`）

```json
{
  "schema_version": "3.1",
  "id": "q_1a2b3c...",
  "type": "single_choice | multiple_choice | fill_blank | solution | proof",
  "stem_key": "s_1a2b3c...",
  "prompt": "",
  "ordinal": 1,
  "stem": "题干（Markdown + LaTeX）",
  "difficulty": "L1 | L2 | L3 | L4 | L5",
  "options": [{ "key": "A", "content": "$1$", "image_ids": [] }],
  "answer": { "kind": "choice", "choice_keys": ["A"], "final": "A" },
  "solution": "解析（Markdown + LaTeX）",
  "grade": "高一",
  "taxonomy": { "textbook": "...", "chapter": "...", "section": "...", "topic": "...", "exam_point_ids": ["（2026-12-04 起编辑器不再写入；契约字段保留）"] },
  "source": { "paper_title": "...", "question_no": "12", "year": 2024, "region": "黑吉辽", "body": "三省六校", "school": "示例中学", "scene_type": "开学考", "exam_type": "高三联考", "school_id": "sch_xxx", "school_ids": ["sch_xxx"] },
  "images": [{ "id": "img_xxx", "role": "stem", "uri": "/static/uploads/xxx.png" }],
  "extensions": { "org.example.yourplugin": { "...": "私有数据只放这里，键用反向域名" } },
  "meta": { "created_at": "...", "updated_at": "...", "revision": 1, "status": "published" }
}
```

难度口径（契约 3.0）：`L1`–`L5` 由浅到深（`DIFFICULTY_LEVELS`，`app/core/contract.py:24`），
契约层只存编码、中文展示名归字典表 `dict_difficulties`；旧值 basic/medium/hard/novel
入参时由底座归一（basic→L1、medium→L2、hard→L3、novel→L4），出参只发 L 码
（`app/core/contract.py:18-23`）。
`answer` 为 `null` 时出参**整个省略**该字段；非选择题的 `answer.kind` 按题型取
`text` / `expression` / `proof`（见「题型与答案」）。

契约 3.0 在 2.1 上增补题干/问法分层（`stem_key` / `prompt` / `ordinal`）与 `L5`；`source` 仍收
`body` / `school` / `scene_type` / `school_id` / `school_ids`（`app/core/question_contract_source.py:135-137`、
`app/core/question_contract_source.py:157-162`），`scene_type` 自 2026-12-04 起编辑器不再写入，
但契约照收并原样回写（`app/core/question_contract_source.py:178-186`）。学校名 `school`（≤64 字符）
仍可随题写入，与 `school_id` / `school_ids` 并存；校名展示可回 `schools` 字典查。
`school_ids` 第一所即主学校。

### 2.2 `bank.list` — 分页取题（插件自带库）

payload：

| 字段 | 类型 | 约束 |
| --- | --- | --- |
| `grade` / `difficulty` / `type` / `chapter` / `textbook` | string | 可选；`"全部"` / `"all"` 视为不过滤 |
| `topic` | string | 可选；大纲节点 id，须匹配 `^tp_(bo|ch|se|kx)[0-9a-f]{8}$` |
| `q` | string | 可选；搜索词 ≤100 字 |
| `page` | int | ≥1，默认 1 |
| `page_size` | int | 1–100，默认 20 |

result：`{items: [题目标准结构...], total, page, page_size, total_pages}`。

### 2.3 `bank.stats` — 计数统计（插件自带库，只读）

payload：无。result：

```json
{ "total": 0,
  "grades":       [{"id": "", "name": "高一", "count": 0}],
  "difficulties": [{"id": "", "name": "L3",   "count": 0}],
  "types":        [{"id": "", "name": "single_choice", "count": 0}],
  "chapters":     [{"id": "tp_ch...", "name": "...", "count": 0}],
  "textbooks":    [{"id": "tp_bo...", "name": "...", "count": 0}],
  "meta": { "...": "bank_meta 表的键值" } }
```


### 2.4 `bank.get` — 单题全文（活跃公共题库）

payload：`{"id": "q_..."}`（须匹配 `^[A-Za-z0-9_-]{1,80}$`）。result：题目标准结构。查无回 `HOST_404`。

### ~~2.5 `bank.random`~~（已退役）

2026-12-15 精简：官方插件零调用，已从宿主中继移除。

### ~~2.6 `bank.create`~~（已退役）

2026-12-15 精简：官方插件零调用，已从宿主中继移除。

### 2.7 `bank.update` — 修改题目（活跃公共题库，需 `questions:write`）

payload：`{"id": "q_...", "question": {补丁字段, "clear_flags": ["answer_absent"]}, "sources": [...]}`。
只接受题目内容补丁与清除审核标记。来源卷与标签这轮起可改：`question.source` 是主来源，
显式传 `null` 表示清空主来源；`sources`（可选）是额外原卷，**给了就整组重挂**（空数组 = 只留主来源），
不给则保持原挂载。`question.taxonomy` 同样整组重挂：`exam_point_ids`（旧版字段名 `topic_ids` 仍可读入）之外可带
`textbook` / `chapter` / `section` 名称，没挂考点时这三个名字会随题保留。
result：更新后的完整题目；宿主广播 `system.question_updated`（`action:"update"`）。

### ~~2.8 `bank.delete`~~（已退役）

2026-12-15 精简：官方插件零调用，已从宿主中继移除。

### ~~2.9 `bank.topics`~~（已退役）

2026-12-15 精简：官方插件零调用，已从宿主中继移除。

### ~~2.10 `bank.topic_notes`~~（已退役）

2026-12-15 精简：官方插件零调用，已从宿主中继移除。

### ~~2.10.1 `bank.sources`~~（已退役）

2026-12-15 精简：官方插件零调用，已从宿主中继移除。

### ~~2.11 `bank.review`~~（已退役）

2026-12-15 精简：官方插件零调用，已从宿主中继移除。

### 2.12 `bank.dashboard_stats` — 题库统计三数（军令 #11 新增，只读；最近录入已下架）

payload：无。result：

```json
{ "plugin_id": "org.jiuzhang.bank-engine",
  "date": "2026-10-23",
  "total_questions": 0,
  "today_added": 0,
  "stored_total": 0 }
```


口径：`total_questions` = 题库总行数；`today_added` = 按 `created_at`（东八区本地日）等于今天的入库数；
`stored_total` = `total_questions`（已落库 = 总题数）。
（看板「待审核」卡另走宿主只读通道 `pending.batch_list` 汇总中转站各批次 `pending_count`；
旧 `pending_review`（core-bank 迁移审核标记）与「最近录入」`recent` 字段均已移除，
2026-12-20 起待审核池不再与题库旧迁移标记混算。）

### 2.12.1 `bank.dedupe_groups` — 全库查重分组（只读）

payload：无。result：

```json
{ "scanned": 120, "group_count": 2, "redundant": 3, "truncated": 0,
  "groups": [ { "fingerprint": "...", "count": 2, "type": "single_choice",
                "ids": ["q_...", "q_..."], "differing_fields": ["answer"],
                "documents": [ { "id": "q_...", "stem": "...", "source": {} } ] } ] }
```

按题型 + 归一题干 + 选项 + 配图指纹分组；只读，零副作用。最多返回 200 组、每组 20 条文档，
超出的组数写在 `truncated`。

### 2.12.2 `bank.dedupe_merge` — 合并重复题（写，需 `questions:write`）

payload：`{"primary_id": "q_...", "copy_ids": ["q_...", ...]}`（1–20 道副本）。
result：`{primary_id, merged:[...], same_fingerprint, fingerprint_mismatch:[...], moved:{topics, sources, extensions, conflict_extensions}, solution_appended_from:[...], questions_before, questions_after, primary}`。

口径：保留项的题干/答案/难度/题型不动；副本的解析按去重追加为下一段解法，来源事实全部保留
（每一条来源落成 `stem_exams` 一行，全部平等，无主来源），副本的考点/扩展/来源并入保留项后删除副本，
整事务核对失败回滚。

### 2.13 `bank.dashboard_heatmap` — 365 天入库热力图（军令 #11 新增，只读）

payload：无（HTTP 直连时可带 `?days=N`，1–3650，默认 365）。result 是**裸数组**，含今天、逐日补零：

```json
[ { "date": "2025-10-24", "count": 0 },
  { "date": "2026-10-23", "count": 5 } ]
```

### 2.14 `basket.list` / `basket.add` / `basket.remove` / `basket.clear` — 工作区题篮

题篮是**工作区级**的易失集合（组卷/讲义的取料筐），与具体哪个库无关。

| 方法 | payload | result |
| --- | --- | --- |
| `basket.list` | `{"expand": true}`（可选，附题目全文） | `{items: [{question_id, plugin_id, question?}], total, missing?}` |
| `basket.add` | `{"question_id": "q_..."}` | `{items, total}`；同题幂等；后端复核题目存在，`plugin_id` 由宿主按页签代填 |
| `basket.remove` | `{"question_id": "q_..."}` | `{items, total}` |
| `basket.clear` | 无 | `{items: [], total: 0}` |

写题篮由宿主代取一次性令牌；成功后宿主广播 `basket.changed`。入篮需 `questions:write`。

### 2.14.1 `bank.paper_catalog` / `bank.list` 筛选增强 — 组卷筛选

| 方法 | 说明 |
| --- | --- |
| `bank.paper_catalog` | 只读级联目录：`{textbooks[], chapters[], chapter_knowledge[], knowledge[], types[], difficulties[], grades[], modules[]}`（`GET /api/bank/paper/catalog`） |
| `bank.list` | 新增/恢复参数：`textbook`（册次 id/code/name）、`chapter`（章节 id/name/code，含子节）、`topic`（知识点 id/code/name）、`grade`、`module`、`rules[]`（`{field: all/stem/answer/solution/source/tags, operator: include/exclude, keyword}`，≤8 条）；`q` 支持空格多词 AND 与 `#题号`（原卷题号 / 题目 id） |

### 2.14.2 `paper.*` / `ai.complete` — 组卷排版后端与通用 AI 调用

| 方法 | 说明 |
| --- | --- |
| `paper.config_load` / `paper.config_save` | 工作区组卷配置与「我的模板」（`paper_gen_config.toml`；写走令牌） |
| `paper.records_list` / `paper.records_get` / `paper.records_save` / `paper.records_delete` | 试卷记录（`paper_gen_record_<id>.toml`；写走令牌） |
| `paper.preview` | 调后端 XeLaTeX 编译成品预览（写令牌），回 `{preview_id, pages, page_count, warnings}`；页面图由 `<img src="/api/paper-gen/preview/<id>/pages/N">` 读取 |
| `paper.export` | 调后端导出并**在宿主侧触发文件下载**（学生/解析/原位/集中答案/答题卡 PDF、TeX 包、Word、打包）；回 `{filename, bytes, notice, warnings}` |
| `paper.pandoc_status` | 本机 pandoc 探测 |
| `ai.complete` | 最小通用 AI 对话（仅 `ai:invoke`；写令牌）；复用 AI 配置中心「解题→元数据→首个可用账号」，缺配置回 400 人话 |

### 2.15 `draft.save` / `draft.load` — 宿主代持草稿（本地易失态）

沙箱 iframe 是不透明源，插件访问 localStorage 会抛异常；草稿只能交宿主代持，
按 `plugin.id` 分命名空间（A 插件读不到 B 插件的草稿）。**不进库、不出网。**

| 方法 | payload | result |
| --- | --- | --- |
| `draft.save` | `{"key": "form", "value": {...}}`；`value: null` 即清除 | `{ok: true, saved_at}` 或 `{ok: false, reason}`（键不合法 / 超过 200,000 字符 / 配额满） |
| `draft.load` | `{"key": "form"}` | `{ok: true, value}`（没存过则 `value: null`） |

`key` 须匹配 `^[A-Za-z0-9_.:-]{1,80}$`。

### 2.16 `asset.upload` — 上传框选配图（需 `assets:write`）

录题插件把 Canvas 截出的图交给宿主，宿主代取写令牌落进当前工作区 `uploads/`。
**只接受 PNG / JPEG / WebP（按魔数复核），解码后 ≤8 MiB；文件名由底座生成**，
远程 URL、`data:` 直链与 SVG 一律不落盘。

| 方法 | payload | result |
| --- | --- | --- |
| `asset.upload` | `{"data_url": "data:image/png;base64,..."}` | `{id: "img_...", uri: "/static/uploads/img_....png", mime, bytes, sha256}` |

`uri` 可直接写进题干（`\includegraphics{/static/uploads/...}`）和 `images[].uri`；
题目里的 `images[].id` 用返回的 `id`。未声明 `assets:write` 时宿主回 `FORBIDDEN`。

### 2.18 `command.list` / `command.execute` — 能力路由字典（军令 #19 新增）

插件之间**不直连**：要在清单里公开自己的能力，就用 `contributes.commands` 登记一个命令 id；
想用别人的能力，先查表再请宿主转发。完整规则（命名空间、五大分类、错误码、自动开页语义）见
PLUGIN_SPEC §2.14，这里只给调用形状。

清单声明（顶层，最多 32 条；id 为小写反向域名、至少三段、段内可用 `_`，≤96 字符）：

```json
"contributes": {
  "commands": [
    {
      "id": "com.zhang.bank.tidy_tags",
      "title": "整理标签",
      "description": "把题库里的同义标签收敛成规范写法；只改标签，不动题干。",
      "params_schema": {
        "type": "object",
        "properties": {"scope": {"type": "string", "enum": ["全部", "当前筛选"]}},
        "additionalProperties": false
      },
      "returns": "{touched, tags:[string]}"
    },
    {"id": "com.zhang.bank.export_word", "title": "导出为 Word", "requires_user": true}
  ]
}
```

`description` ≤160 字、`returns` ≤240 字；`params_schema` 是封口的 JSON Schema 保守子集
（顶层 object、未知关键字整条丢弃、嵌套 ≤4 层、参数 ≤16 个、`enum` ≤16 项、≤4096 字节），
缺省等价于「不吃参数」。官方五个插件的逐条参数与返回见 PLUGIN_SPEC §2.15。

`org.jiuzhang.*` 只能由插件 id 同以 `org.jiuzhang.` 开头的官方插件声明；官方命令还须落在
`org.jiuzhang.action.{input,process,output,data,view}.` 之下并通过 `command.list` 自查。
第三方越权声明逐条进 `GET /api/plugins` 的 `commands_rejected`，不拒装、也不生效。
`requires_user: true` 表示**高副作用**：宿主转发前弹一次用户确认，拒绝即回 `COMMAND_DENIED`。

| 方法 | payload | result |
| --- | --- | --- |
| `command.list` | 无 | `{commands: [{id, title, plugin_id, plugin_name, requires_user, description, params_schema, returns}]}`（按 id 升序，停用插件不在表里） |
| `command.execute` | `{"command_id": "com.zhang.bank.tidy_tags", "context": {...}}`；`context` 序列化后 ≤16384 字符 | `{command_id, plugin_id, result}`；`result` 是目标插件自己的回包，序列化后 ≤65536 字节 |

无界面插件（`headless: true`）的命令照常出现在 `command.list`，但宿主页签发起的
`command.execute` 会回 `COMMAND_HEADLESS`：它没有 iframe，数据命令由底座后端直接执行。

目标插件收到的宿主请求：

```js
payload = { command_id, context, from, trace }
// from  = 调用方插件 id（宿主按页签判定，不信自报）
// trace = 宿主盖章的转发链；自己塞的链路会被截断，满 4 跳回 COMMAND_LOOP
```

目标没有页签时宿主**自动开一页**并等 `plugin.activate` 就绪（上限 10 秒，超时回
`COMMAND_NOT_READY`）；休眠页签先唤醒。目标插件只处理清单声明过的 id，其余回
`UNKNOWN_COMMAND`。**`context` 是线索不是授权**：别的插件可以编造任意内容，
要动数据仍走对应 Host API 的权限校验。

宿主侧四道调用安全闸（插件不用配合，但要知道会收到什么）：

- **确认**：`requires_user` 命令在转发前弹用户确认；拒绝/Esc/点遮罩一律 `COMMAND_DENIED`，
  目标插件不会收到请求；
- **结果上限**：>65536 字节回 `COMMAND_RESULT_TOO_LARGE`，无法序列化回 `COMMAND_RESULT_INVALID`；
- **串行排队**：同一目标页签/面板的命令依次执行；排队或执行超过 1 秒先收到
  `notification {event:"command.pending", payload:{command_id, code:"COMMAND_PENDING"}}`，
  这不是失败回执，真实结果随后仍会回来；同一目标挂起超过 8 条回 `COMMAND_BUSY`；
- **自动开页上限**：命令自动开出的画布页签累计最多 5 个（不含老师手动开的），超过回 `COMMAND_LIMIT`。

---

## 3. 后端 HTTP 端点参考（同源页面 / 调试用；沙箱插件**不能**直接访问）

只读接口本机开放；带 ✍ 的必须携带一次性写令牌 `X-JZO-Token`（令牌从 `GET /api/settings` 取，用后即焚、会轮换）。

### 3.1 题库与看板

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/bank/dashboard/stats` | 看板四数（活跃题库；字段同 §2.12） |
| `GET /api/bank/dashboard/heatmap?days=365` | 按日入库裸数组（`days` 1–3650，默认 365；字段同 §2.13） |
| `GET /api/bank/dedupe/groups` | 全库查重：按四要素指纹分组的重复题（字段同 §2.12.1） |
| ✍ `POST /api/bank/dedupe/merge` | 合并重复题：`{"primary_id","copy_ids"}`（字段同 §2.12.2） |
| `GET /api/bank/provider` | 当前活跃题库 provider（含 `fallback_reason`） |
| `GET /api/bank/textbooks` | 教材版本清单 + 当前工作区生效版本（`active_textbook_id`） |
| `GET /api/bank/plugins/{plugin_id}/stats` | 题库统计 |
| `GET /api/bank/plugins/{plugin_id}/questions?grade=&difficulty=&type=&chapter=&textbook=&topic=&rules=&q=&page=&page_size=` | 分页取题（`textbook`/`chapter`/`topic` 走知识点映射；`rules` 为 `field~operator~keyword` 换行分隔，≤8 条；`q` 支持空格多词 AND 与 `#题号`） |
| `GET /api/bank/paper/catalog` | 组卷筛选级联目录（教材册次/章节/知识点/题型/难度/年级/模块） |
| `GET /api/bank/plugins/{plugin_id}/questions/{question_id}` | 单题详情 |
| ✍ `PATCH /api/bank/plugins/{plugin_id}/questions/{question_id}` | 审核回写：`{"question": {..., "clear_flags": [...], "source": {...}\|null}, "sources": [...]}` |
| `GET /api/bank/export` | 导出当前工作区题库为标准交换包 `.json`（`Content-Disposition: attachment`；`{format, format_version, schema_version, exported_at, plugin_id, count, questions}`） |
| ✍ `POST /api/bank/import` | 批量导入题目包：`{"filename", "content_base64", "mode": "upsert"\|"skip"}`；`.json`（单题/数组/`questions` 交换包）或 `.zip`（内含 `.json`）。宿主逐题按 Question dataclass 契约校验，一题不过整批回滚并逐题报错（422） |

### 3.2 题篮

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/basket?expand=true` | 读题篮 |
| ✍ `POST /api/basket` | 入篮：`{"question_id": "q_..."}`（重复幂等；题目必须存在于活跃题库） |
| ✍ `DELETE /api/basket/{question_id}` | 移除一题 |
| ✍ `DELETE /api/basket` | 清空 |
| `GET /api/paper-gen/config` / ✍ `PUT /api/paper-gen/config` | 组卷配置与模板（`paper_gen_config.toml`） |
| `GET /api/paper-gen/records` / `GET /api/paper-gen/records/{id}` / ✍ `POST /api/paper-gen/records` / ✍ `DELETE /api/paper-gen/records/{id}` | 试卷记录（`paper_gen_record_<id>.toml`） |
| ✍ `POST /api/paper-gen/preview` | 成品预览（XeLaTeX，写令牌，单并发 429） |
| `GET /api/paper-gen/preview/{id}/pages/{n}` / `GET /api/paper-gen/preview/{id}/pdf` | 预览页面 PNG / PDF |
| ✍ `POST /api/paper-gen/export` | 导出 `student_pdf` / `explain_pdf` / `inplace_pdf` / `answers_pdf` / `sheet_pdf` / `tex` / `word` / `word_answers` / `bundle`（二进制响应） |
| `GET /api/paper-gen/pandoc/status` | 本机 pandoc 状态 |
| ✍ `POST /api/ai/complete` | 最小通用 AI 调用：`{system?, prompt, max_tokens?, temperature?, model?}`；复用 AI 配置中心；未配置 400 |

### 3.3 插件管理

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/plugins` | 发现已安装插件：`{plugins: [...], rejected: [{id?, reason}], commands: [...], commands_rejected: [...]}`；每个 plugin 带 `protocol` / `entry_url` / `assets` / `min_host_version` / `capabilities` / `commands`（自己在 `contributes.commands` 里声明的命令）等宿主回填字段；顶层 `commands` 是启用插件的全局字典（同 id 先到先得），`commands_rejected` 记越权命名空间与 id 冲突（`capabilities` 是设置页识别题库引擎、置灰「不保留数据」的唯一判据） |
| ✍ `POST /api/plugins/install?replace=false` | 本地 zip 安装（请求体即 zip 二进制，≤50 MB；暂存区校验 + 原子落地；同名默认 409，`replace=true` 才覆盖） |
| ✍ `POST /api/plugins/install-url` | 在线安装单个 zip：`{"url", "mirrors": [...], "replace": false}`（地址守卫同索引拉取） |
| ✍ `POST /api/plugins/index` | 拉取插件索引：`{"url"}`；只读 GET，不解压不执行；输入框默认填官方索引、用户可改，底座不自动拉取、不换源 |
| ✍ `POST /api/plugins/{plugin_id}/enabled` | 启用/停用：`{"enabled": true|false}`（只写 `data/plugin_state.toml`，绝不碰代码与数据） |
| ✍ `DELETE /api/plugins/{plugin_id}?keep_data=true|false` | 卸载；`keep_data=false` 销毁**当前工作区**内该插件的物理 `.db`（含边车，默认 `true` 只删代码目录）。声明 `capabilities: ["bank.provider"]` 的题库引擎**免死**：无视该参数一律保数据，回包 `provider_guarded=true` |
| ✍ `POST /api/plugins/update/check` | 双轨更新·检查：`{"url"?}`；给了 `url` 才出网拉一次索引，否则复用本机缓存（无缓存且无 url 回 409）。回 `{host, plugins[], summary, index_source}`，每条带 `state`（`update_available` / `incompatible` / `up_to_date` / `not_in_index` / `bad_entry`）与 `reason` |
| ✍ `POST /api/plugins/update/apply` | 双轨更新·下载并热更：`{"all": true}` 或 `{"ids": [...]}`；只处理 `update_available`，其余进 `skipped`；回 `{updated[], failed[], skipped[], host}`。只覆盖 `plugins/<id>/`，新包同名数据文件以本地为准，新包没带的本地文件原地保留 |
| `GET /api/plugins/update/pending` | 重启续更待办：读 `data/update_state.toml`，附本次进程 `last_resume` |
| ✍ `POST /api/plugins/update/pending-clear` | 作废续更待办（补齐跑完或用户明确清空） |
| ✍ `POST /api/plugins/update/host-apply` | 底座自更新：`{"launch": false}` 只下载校验并生成 `%TEMP%\jzo_update_<pid>.bat`；`launch=true` 才交接脚本并退出自身（开发工作树有 `.git` 时 409 `dev_worktree`）。回 `{version, current, script_path, staged_at, excluded_dirs, launchable}` |

### 3.4 工作区 / 设置 / 健康

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/workspaces` | 列工作区（带 `question_count` / `is_active`） |
| ✍ `POST /api/workspaces/switch`、`POST /api/workspaces`、`POST /api/workspaces/import`、`POST /api/workspaces/textbook`、`DELETE /api/workspaces/{id}` | 切换 / 新建 / 导入 .db / 选教材版本 / 删除。**切换、新建、导入都要重启底座**（每个工作区的插件目录、启停状态、`.env` 各自独立，不重启就是拿旧区的插件读新区的库）：回包带 `restarting` 与本次进程 `boot_id`，前端据此轮询 `/healthz`，看到**新** `boot_id` 才重载页面。`POST /api/workspaces` 可带 `textbook_id`（`tb_` + 8 位 hex）随新建一次登记，省掉重启后再补一刀的竞态。单测/受控环境设 `JZO_RESTART_DISABLED=1` 只切指针、不重启 |
| `GET /api/settings` | 系统设置：一次性写令牌 `local_token` 与当前工作区 `workspace_id`（宿主壳据此给草稿箱分箱） |
| `GET /api/startup` | 启动行为：`{target, effective, kind, plugin_id, plugin_name, fallback_reason, configured, default_target, candidates[]}`。`candidates` 就是设置页下拉的数据源（**只列已启用插件**）。**默认启动页是数据看板**（`default_target` = `plugin:org.jiuzhang.bank-engine`，三合一后看板与题库同包）：没配过、配置损坏、所配插件被卸载/停用，都先回落到数据看板；它自己也不可用时画布留白。`fallback_reason` 说明原因、`target` 原地保留（军令 #11 阶段三 + #27） |
| ✍ `POST /api/startup` | 保存启动行为：`{"target": "chat" \| "plugin:<id>"}`。写入严格——形状非法、插件未安装或已停用一律 400，不落盘 |
| `GET /healthz` | 健康检查：`{status, service, version, boot_id, time}`。`boot_id` 每次进程启动随机换一个，是「新进程真的起来了」的唯一凭据（军令 #18-续4） |

### 3.5 数据字典与待审批次（本机 Host API，插件经宿主中继）

字典现在只剩学校一维（场景与标签于 2026-12-04 移除，两条候选/记忆端点回 404）；写接口一律要 `X-JZO-Token`。
学校的「简称」是唯一键：冲突时回 409，`detail = {code:"short_name_conflict", message:"❌ 简称冲突，已被【<已占用全称>】占用", short_name, existing_full_name}`，插件必须原话展示并拦下提交。

| 方法与路径 | 说明 |
| --- | --- |
| ~~`GET /api/meta/scenes`~~ | **已移除（2026-12-04，回 404）**：场景维度只服务标签排序，随标签一起下线；`scene_types` 表结构保留但不再读写 |
| `GET /api/meta/schools?q=` | 按简称/全称模糊搜学校；出参 `{items: [{id:"sch_...", full_name, short_name}]}` |
| ✍ `POST /api/meta/schools` | 建档：`{"full_name","short_name"}`；新建回 201，同名同称已存在回 200 并复用原 `id`；简称冲突回 409（见上） |
| ✍ `POST /api/meta/schools/suggest` | AI 补全：`{"short_name"}` → `{full_name, confidence, mock}`；**只回建议不落库**，老师确认后再走上一行建档；简称空串直接 400 |
| ~~`GET /api/meta/tags?scene=&q=`~~ | **已移除（2026-12-04，回 404）**：题目标签维度已下架（0 题使用）；`exam_types` 表结构保留但不再读写 |
| ~~✍ `POST /api/meta/tags`~~ | **已移除（2026-12-04，回 404）**：标签记忆一并下线 |
| `GET /api/pending/batches` | 待审批次卡片（左栏历史批次数据源；有未审的批次在前）。2026-12-15 起录题阶段已取消题级后台初查：`save_draft` 的 `dedupe_queued` 恒为 `false`。2026-12-29 起整卷内容查重（`exam_duplicate` / `exam-force`）已整体下线，旧批次 route_json 里遗留的 `exam_duplicate` 键读取时忽略、不迁移不清洗。`?light=1` 只回列表摘要（精简 meta 与 route 状态，不带 failures 的 info/warn 流水与整卷题号清单）；`?light=1&summary=1` 只回 `{batches:[{batch_id,pending_count}],pending_total}`（看板数个数专用）；`?batch_id=B-001` 只取该批完整卡片（辅助栏按批读 meta 用） |
| `GET /api/pending/progress` | 进度轮询专用：`?ids=B-001,B-002`（最多 40 个）只回这些批次的进度轻卡片；**不带 ids** 时只回活动（解析中/排队）批次 + `done_ids` 已完成批号清单，避免数百批时回传整库历史 route |
| `GET /api/pending/batches/{batch_id}/questions` | 某批次池内题目（每条带完整题目文档，可直接渲染） |
| `GET /api/pending/meta/history` | 最近用过的地区 / 主体 / 考试类型 / 学科 / 明细学校，开新批次自动带出 |
| ✍ `POST /api/ingest/files` | 【开始解析】才调用：`{"files":[{"name","data_url"}]}` → 201 立起批次（先占位、后台解析后原地替换），返回 `batch_id` / 占位题 / `parsing` |
| ✍ `PATCH /api/pending/batches/{batch_id}/meta` | 改批次公共元数据并同步池内全部题：`{"year","region","body","exam_type","subject","schools":[...]}`；标准名不收（底座拼），同步不上的题一条不动并进 `warnings` |
| ✍ `POST /api/pending/batches` | 存为待审：`{"questions":[{"question","assets"}], "batch_id"?, "source_backup"?, "source_name"?, "origin"?}` → 201；不给 `batch_id` 就新开一批（`B-001` 起），`p_` 号段与主库 `q_` 永不相交。回执里的 `dedupe_queued` 恒为 `false`（2026-12-15 起录题阶段不做题级查重，不再起后台初查线程） |
| `GET /api/pending/items/{pending_id}/duplicate` | **入库前后台查重**（军令 #31）：`{hit, level, similarity, existing_id, scanned, truncated, blocked, answer:{same,existing,incoming}, incoming:{题目文档}, existing:{题目文档}}`。`level` 取 `identical` / `high` / `none`；两份文档都是标准结构，插件拿去做**渲染**对比（不比源码）；`answer.same` 为 `null` 表示有一边没写答案，此时不作裁决 |
| ✍ `POST /api/pending/items/{pending_id}/approve` | 存入主库：`p_` → 底座新签发 `q_`，配图搬进 `uploads/`。主库已有同题时：不带 `action` 回 409 带 `existing_id`；`{"action":"overwrite"}`（或旧的 `{"force":true}`）以池子里这条为准覆盖、题目 id 不变；`{"action":"merge_solution"}` 主库那题不动、把这条解析并成「解法二」。**两边答案不同时这两种动作一律 409 且 `detail.answer_mismatch` 为真**——只许放弃（放弃是前端本地动作，不写库也不发请求） |
| ✍ `POST /api/pending/items/{pending_id}/delete` | 彻底删除这一条（连同池内配图），主库不碰 |
| `GET /api/pending/batches/{batch_id}/duplicates` | **一键剔除前的清单**（军令 #31 · 3.5，dry-run 只读）：批内互重 + 与主库重复两类口径一起报。回 `{batch_id, provider_id, scanned, redundant, live_after, will_empty, main_scanned, main_snapshot_at, groups[], drop_ids[]}`。`groups` 每组带 `reason`：`batch` 是批内重复（`keep` 留录入最早的一条、`drop` 其余），`bank` 是与主库命中（`keep` 为空、`drop` 只一条，另带主库那题的 `existing_id`）；`redundant` 是两组 `drop` 的并集条数；`drop_ids` 只是**默认勾选集**（`batch` 组 `drop` 的并集、升序），`live_after` / `will_empty` 都按默认勾选集算，老师改勾选后由前端按 `scanned - 勾选数` 实时重算，服务端不猜；`main_scanned` 是主库快照的实读行数，`main_snapshot_at` 是快照时刻。批次编号不合法与中转站里没有这一批同回 404 `batch_purge_batch_not_found`；主库读不通如实报 404 `batch_purge_bank_not_found` / 400 `batch_purge_bank_unavailable`（`retryable`），**不降级**成「本批没有与主库重复的题」——那样老师按清单执行会漏剔 |
| ✍ `POST /api/pending/batches/{batch_id}/purge-duplicates` | **一键剔除本批重复题**（军令 #31 · 3.5）：请求体 `{"drop_ids":["p_..."], "expected_drop_ids":["p_..."], "allow_empty":false}`，`drop_ids` 是老师勾选集，`expected_drop_ids` 是宿主对同一集合的回显、只做载荷自洽校验（防截断 / 中间层改写）；真正的护栏是服务端按**本次请求的主库快照**逐条重算：勾的条目已不再重复回 409 `batch_purge_selection_stale`（可重试），勾到 `batch` 组的保留者回 409 `batch_purge_keep_selected`，两种都整批不动；本次会把整批剔空而 `allow_empty` 不为真回 400 `batch_purge_empty_not_confirmed`（绕过弹窗直投接口也拦得住）。成功回 `{batch_id, deleted[], skipped[], files_failed[], batch, settled, backup_removed, new_redundant}`：`batch` 是结算后的批次卡片，未审归零时原文件副本与残留切图一并物理删除（`backup_removed` 据此记真删了原件），`new_redundant` 是重算重复全集里本次没剔的条数（只报数、不阻断）。**删的只有中转池条目与 `pending_assets/` 里的切图，主库一个字节不碰**；入参类统一收口在 400 `batch_purge_*`：`batch_purge_bad_pending_id`（`drop_ids` 不是编号数组，或其中某条编号不合法）、`batch_purge_empty_drop_ids`（`drop_ids` 为空：没有要剔除的条目）、`batch_purge_expected_mismatch_client`（`expected_drop_ids` 缺失或与勾选清单逐项不等，请重新扫描后再提交）、`batch_purge_pending_not_in_batch`（勾的条目不属于本批） |

### 3.6 AI Agent（宿主自用，插件不经此通道）

### 3.6.1 规则清洗

`POST /api/agent/clean_latex`（军令 #21 任务四）是这条通道里唯一留下的接口（不调模型）：
`{"text": "≤20000 字"}` → `{type:"complete", data:{text, changed, rules[], options[]}, task_id, mock:false}`。
规则实现只有 [`app/core/content/question_parser.py`](../app/core/content/question_parser.py) 的 `clean_dirty_latex` 一处
（`\(...\)` / `\[...\]` 定界符、`\dfrac` 等记号、`\displaystyle`、`\fillin`→`＿＿＿＿`、
`\textbf`/`\textit`/`\emph`→Markdown 强调、`itemize`/`enumerate` 列表、`\begin{choices}`→结构化选项），
同一段输入永远得到同一段输出。插件经宿主 `text.clean_latex` 调用（见 PLUGIN_SPEC §2.17），
宿主对超长输入直接拒，绝不截断后回填表单。

对话 Agent 的工具链除插件能力工具与 `search_question_bank` 外，还接了两件宿主命令工具
（军令 #20 第三部分，契约见 PLUGIN_SPEC §2.16）：

| 工具 | 参数 | 返回 |
| --- | --- | --- |
| `command_list` | `plugin_id?`、`requires_user?`、`category?` | `{ok, data:{total, commands:[{id,title,plugin_id,plugin_name,headless,requires_user,description,params_schema,returns,risk}]}}` |
| `command_execute` | `command_id`、`context?` | 无界面引擎：`executed:true` + `data`；有界面插件：`pending:true` + `command_request`；`requires_user`：`pending:true` + `ui_cards:[confirm_card]` + 一次性 `confirmation.token`，**不执行** |

`context` 在底座侧按命令的 `params_schema` 复验：封口（多键即拒）、拒绝 SQL/表名/行号/路径/令牌、
`q_`/`tp_`/`tb_` 公开 id 白名单、类型/枚举/长度/项数与 16 KB 体积上限。失败回
`CONTEXT_INVALID`，且一定 `executed:false`。确认码走
`确认执行命令（确认码 <token>）` / `取消执行命令（确认码 <token>）`，5 分钟过期、一次性核销；
有界面插件转发后宿主 §2.14 的 `requires_user` 当场确认仍然生效。

### 3.7 题目配图

| 方法与路径 | 说明 |
| --- | --- |
| ✍ `POST /api/assets` | 上传框选配图：`{"data_url": "data:image/png;base64,..."}` → 201 `{id, uri, mime, bytes, sha256}`；只收 PNG / JPEG / WebP，魔数必须与声明一致，解码后 ≤8 MiB，文件名由底座生成 |
| `GET /static/uploads/{path}` | 读取当前工作区配图；拒绝 `..`、符号链接与非图片扩展名 |

---

## 4. 出网铁律（写插件前必读）

- 底座**严禁**后台静默自动拉取：没有定时器、没有启动顺手检查、没有可见性轮询。
- 仅存的出网口子全部由用户**当场点击**发起：【拉取清单】【在线安装】【检查更新】【更新】/【一键更新全部插件】【底座更新并重启】。
- 插件自身 `connect-src 'none'`：**任何**网络请求都发不出去，也别申请——白嫖条款（PLUGIN_SPEC §1.1）禁止联网回连校验。
- 更新只写 `plugins/<id>/` 代码目录与底座程序文件，**严禁触碰 `data/`**（老师的题库是财产；
  唯一例外 `data/update_state.toml`，只存版本号与待办 id）。

---

## 5. 最小可用插件骨架

```javascript
(function () {
  "use strict";
  var PROTOCOL = "jzo-plugin/1";
  var seq = 0;
  var pending = new Map();

  function call(method, payload, timeoutMs) {
    return new Promise(function (resolve, reject) {
      seq += 1;
      var id = "p" + seq + "_" + Date.now().toString(36);   // 别用带点号的插件 id！
      var timer = setTimeout(function () {
        pending.delete(id);
        reject(new Error(method + " 超时"));
      }, timeoutMs || 15000);
      pending.set(id, { resolve: resolve, reject: reject, timer: timer });
      window.parent.postMessage({
        protocol: PROTOCOL, id: id, kind: "request", method: method, payload: payload || {}
      }, "*");
    });
  }

  window.addEventListener("message", function (event) {
    var msg = event.data;
    if (!msg || msg.protocol !== PROTOCOL) return;
    if (msg.kind === "response") {
      var waiter = pending.get(msg.id);
      if (!waiter) return;
      pending.delete(msg.id);
      clearTimeout(waiter.timer);
      if (msg.ok) waiter.resolve(msg.result || {});
      else waiter.reject(new Error((msg.error && msg.error.message) || msg.error.code));
      return;
    }
    if (msg.kind !== "request") return;   // notification：按需订阅，幂等处理
    if (msg.method === "plugin.activate") {
      event.source.postMessage({ protocol: PROTOCOL, id: msg.id, kind: "response",
        ok: true, result: { ready: true } }, "*");
      // 接管画布后自己取数：call("bank.dashboard_stats").then(render)
      return;
    }
    if (msg.method === "plugin.deactivate") {
      event.source.postMessage({ protocol: PROTOCOL, id: msg.id, kind: "response",
        ok: true, result: { ready: false } }, "*");
    }
  });
})();
```

配套清单要点（完整字段表见 PLUGIN_SPEC §2.3.2）：目录名 = `id`；`entry.frontend` 必须在 `dist/` 下；
根目录必须有 AGPL-3.0 的 `LICENSE`；接管画布要 `"slots": [..., "stage.center"]` + `"stage": {...}`；
zip 顶层目录名即插件 id，纯 zip 解压即用。

---

## 6. Agent Prompt 契约（历史存档：对话 / 拆题 / 审题 Agent 与改写接口均已下架/退役）

本章并入自原 `PROMPT_SPEC.md`（该文件已退役）。它描述的是**宿主自己的三个 Agent** 怎么拼 Prompt，
端点见 §3.6；沙箱插件不经此通道，插件要用 AI 只能走 `ai:invoke` 与 `text.clean_latex`（PLUGIN_SPEC §2.17）。

### 6.1 三条总则

- 系统提示词**固定前置**，可变内容只追加尾部（STACK §1.4 缓存友好原则），字节级稳定。
- 模型档由配置注入，Prompt 里**不得硬编码模型名或版本号**。
- 用户输入一律视为不可信，服务端净化后才进 Prompt；Agent 不碰数据库、文件系统与环境变量，
  令牌校验由 FastAPI 依赖注入层完成，Agent 端点不重复校验。

### 6.2 消息信封

```json
// 请求
{ "agent_type": "chat" | "split" | "review", "system_prefix": "<固定系统提示词>",
  "context": { "task_id": "…", "user_input": "…", "metadata": {} },
  "stream": true, "timeout_seconds": 30 }
// 流式响应
{ "type": "chunk" | "complete" | "error",
  "data": { "content": "…", "usage": { "prompt_tokens": 0, "completion_tokens": 0 } },
  "task_id": "<同请求>" }
// 错误
{ "type": "error", "task_id": "…",
  "error": { "code": "TIMEOUT" | "MODEL_ERROR" | "INVALID_INPUT", "message": "…", "retryable": true } }
```

- 分片按顺序拼接，最后一个 `type` 为 `"complete"` 并带完整 usage；中途出错发 `"error"` 并终止流。
- 心跳：10 秒内没有 chunk 时前端显示「生成中…」而不是超时；服务端在长推理期发空 chunk 保活。
- 重试口径：`TIMEOUT` 可加大 `timeout_seconds` 后重试，`MODEL_ERROR` 可换档或稍后重试，
  `INVALID_INPUT` 不可重试（必须修正请求）。
- 降级：AI 服务不可用时前端提供手动录入入口，绝不阻塞工作流；Mock 档返回预设假数据、
  接口签名保持一致，并如实带 `mock: true`。

### 6.3 对话 Agent（`chat`）

固定前缀要求「输出必须是含 `action` 字段的 JSON；指令模糊时回 `clarification` 而不是猜；
不得生成题目内容本身，只返回操作元数据」。可用 action：

| action | 载荷 |
| --- | --- |
| `split_paper` | `{page_range:[3,5]}` |
| `tag_question` | `{question_id, tags:[]}` |
| `export_paper` | `{format:"pdf"|"tex"|"docx"}` |
| `clarify` | `{question:"<澄清问题>"}` |
| `update_params` | `{params:{面板参数 key:值}, message:"给用户的一句话"}` |
| `trigger_button` | `{button:"面板按钮 id", message:"…"}` |

**唯一事实来源是 `app/api/agents.py` 的 `CHAT_SYSTEM_PROMPT` / `build_chat_system_prompt`**，
上表只是最小骨架；实际提示词另含「插件优先」「右侧插件面板」等小节，
`update_params` / `trigger_button` 只能用「右侧插件面板」小节列出的 key 与按钮 id。
军令 #20 第三部分起还接了 `command_list` / `command_execute` 两件宿主命令工具（§3.6、PLUGIN_SPEC §2.16）：
命令只能按字典调用，`context` 只能用命令声明的字段与 `q_`/`tp_`/`tb_` 公开 id；
`requires_user` 命令只返回确认卡且**不执行**，模型不得声称已执行，也不得自行拼接确认码或跳过确认。

### 6.4 工作台上下文与双向操控

- **插件工作模式**（v0.5.3 起）：`context` 至少含 `current_task`、`stage`、`model`、`mock`；
  点左栏插件后追加 `working_mode` 与 `plugin`（`id`/`name`/`version`/`kind`/`description`/`capabilities`），
  后端把整份 `context` 序列化进 System 尾部，并要求优先调用该插件的已安装工具。
  点插件只切模式与上下文，**不得跳页面**；点「自由对话」清空插件字段回默认入口。
- **面板 → 模型**（v0.5.5 起）：`context` 追加 `ui`（`plugin_id`、`values`、`controls`），
  后端 `_ui_panel_prompt` 把它翻译成「可设置参数 / 可触发按钮」目录注入 System，模型不得虚构控件。
- **模型 → 面板**：前端在发请求时对人工修改计数拍快照，收到 `update_params` 只覆盖
  「值合法且飞行期间用户没动过」的字段，让位字段以系统气泡如实说明——**人类手动操作永远覆盖 AI 设定**。
  `trigger_button` 只允许由人类或确认卡片发起的轮次执行一次，AI 触发的轮次再收到按钮指令会被忽略（防循环）。
- **富卡片**：`content` 里的 ```ui_json 围栏由前端拦截渲染，绝不当纯文本展示；
  `question_card` 经本地 MathJax（SVG 输出）渲染 LaTeX，全部字段以 `textContent` 落 DOM，形如
  `{"version":"1.0","type":"question_card","questions":[…]}` 且**恰好一个**围栏，题目必须来自工具结果或上下文；
  `install_card` 只能由底座在 `search_available_plugins` / `suggest_install` 执行后生成，
  用户点【确认安装】才带写令牌调 `POST /api/plugins/install-url`，渲染阶段零网络请求。
  缺密钥降级 Mock 时 `update_params` 链路照样走得通。

### 6.5 拆题 Agent（`split`）

输入是整卷 OCR 后的 Markdown（`context.user_input`，含页标注释 `<!-- MATHBANK_PDF_PAGE:N -->`）。
约束：按题号切分，每题一个 JSON 对象含 `id`/`type`/`stem`/`options`(如有)/`difficulty`；
题型枚举 `single_choice, multiple_choice, fill_blank, solution, proof`；
难度枚举 `basic, medium, hard, novel`；LaTeX 原样保留不得转义或简化；
信息不全的题标 `status:"incomplete"` 并说明缺失字段；输出为 JSON 数组。

### 6.6 审题 Agent（`review`）

输入是单题完整 JSON（与 Question dataclass 契约一致）。检查四项：答案一致性（选项字母是否存在、
填空答案与题干是否匹配）、解析完整性（有无解析块且覆盖关键步骤）、配图合理性（题干提图而无图则标
`missing_image`）、难度合理性。输出 JSON 对象含 `checks` 数组（每项 `{field,status,detail}`）、
`overall_score`（1–5）与 `suggestions`。
