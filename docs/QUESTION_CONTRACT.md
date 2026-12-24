# 题目交换契约（Question / Stem dataclass）

题目在底座、插件、导入导出之间流转的标准结构，唯一事实来源是
`app/core/question_contract.py`（题干层 `app/core/question_contract_stem.py`、
题源与元信息 `app/core/question_contract_source.py`；对外仍从
`app.core.question_contract` 导入，见 `app/core/question_contract.py:3-5`）。
字段定义与校验规则同住一处，不存在独立的 Schema 文件，也不允许再生成 `.json`
契约文件（`tests/test_question_contract.py:100-101`）。
本文档与代码冲突时，一律以代码为准并回来改本文档。

- 结构版本：`3.2`（`CONTRACT_VERSION`，`app/core/contract.py:15`）；`as_document()`
  恒写 `3.2`。旧 `3.0` / `3.1` 文档收下并归一为 `3.2`；3.2 在保留单值
  `solution` 的前提下新增可选 `solutions`（一题多解，见「一题多解（solutions）」）。
- 版本号与难度编码只有一份常量表 `app/core/contract.py`，SDK 门面
  `jzo_plugin_sdk/contract.py:9-17` 原样转出。
- 文本字段：Markdown + LaTeX，行内 `$...$`，独立公式 `$$...$$`
  （`app/core/question_contract.py:7`）。
- 全局身份只有 `id`（`q_` 前缀稳定字符串，`^q_[A-Za-z0-9_-]{8,64}$`，
  `app/core/question_contract.py:50`）；原卷题号属于 `source.question_no`。
- 契约里没有 `score`：根上出现即按未知字段拒收（`app/core/question_contract.py:130-133`；
  `tests/test_question_contract.py:138-142`）。
- 插件私有数据只能写进 `extensions`，键用反向域名前缀。
- 展示态内容（渲染后 HTML、缓存、UI 状态）不得写回题目结构。

运行中的底座直接提供本文档：`GET /spec/question`（`app/main.py:302-307`）。

## 3.0 的两层：题干（Stem）与问法（Question）

3.0 把「题干」与「问法」拆成两种各自校验的文档（`app/core/question_contract.py:3-5`、
`app/core/question_contract_stem.py:3-5`）：

| 层 | 文档 | 入口 | 装什么 |
| --- | --- | --- | --- |
| 题干 | Stem | `validate_stem(document) -> Stem`（`app/core/question_contract_stem.py:201-207`） | 题干正文、题型格式、模块/卷引用、选项、题源 |
| 问法 | Question | `validate(document) -> Question`（`app/core/question_contract.py:274-280`） | `prompt`、`ordinal`、难度、答案、解析、审计 |

- 一份 3.0 题目（Question）自带 `stem` 正文与可选 `options` / `source`，可独立写库。
- Stem 文档是同一题干供多个问法复用的独立交换面
  （`app/core/question_contract_stem.py:129`）：一层一个题干，多个问法共用一个 `stem_key`。
- 问法文档的 `stem` 是**字符串**正文（1–50000 字符，
  `app/core/question_contract.py:110`、`app/core/question_contract.py:147-148`），不是 Stem
  对象；两层关联靠 `stem_key`（`^s_[A-Za-z0-9_-]{8,64}$`，
  `app/core/question_contract_stem.py:30`）。
- 选项语义上只挂题干层（`app/core/question_contract_stem.py:137`）；问法文档根上保留
  `options` 兼容字段，但只允许选择题/多选题带
  （`app/core/question_contract.py:167-179`）。

## 入口

| 用途 | 函数 |
| --- | --- |
| 校验并得到 dataclass | `question_contract.validate(document) -> Question`（`app/core/question_contract.py:274`） |
| 题干文档校验 | `question_contract.validate_stem(document) -> Stem`（`app/core/question_contract_stem.py:201`） |
| 旧版文档转 3.0 文档 | `question_contract.normalize_document(document) -> dict`（`app/core/question_contract.py:283-289`） |
| dataclass 转交换文档 | `Question.as_document()`（`app/core/question_contract.py:247-271`）、`Stem.as_document()`（`app/core/question_contract_stem.py:183-198`） |
| 插件侧写入前校验 | `jzo_plugin_sdk.questions.validate_question(document)`（`jzo_plugin_sdk/questions.py:42-46`） |
| 插件侧旧版归一 | `jzo_plugin_sdk.documents.normalize_question(document)`（`jzo_plugin_sdk/documents.py:144-149`） |
| 新题补齐版本/ID/时间戳 | `jzo_plugin_sdk.questions.prepare_new_question(payload)`（`jzo_plugin_sdk/questions.py:53-77`） |

校验失败抛 `ContractError`（`app/core/contract_fields.py:11-16`），`errors` 是带字段路径的
逐条可读原因（如 `(root).source.year: 不得小于 1900`），最多 20 条
（`MAX_ERRORS`，`app/core/contract_fields.py:8`；截断在
`app/core/question_contract.py:238-239`）。SDK 再包成 `QuestionValidationError`
（`jzo_plugin_sdk/questions.py:32-35`、`jzo_plugin_sdk/questions.py:42-46`）。

校验是一次性全量判定的：只要有一条错误就整体拒收，不会「部分接受」
（`app/core/question_contract.py:278-280`）。

## Question 顶层字段

白名单见 `app/core/question_contract.py:130-133`；未知字段在每一层都会被拒
（`app/core/contract_fields.py:64-71`），根上写 `score`、`render_cache` 之类的多余键即报
「不允许的字段」。

| 字段 | 必填 | 取值 / 上限 | 依据 |
| --- | --- | --- | --- |
| `schema_version` | 是 | 新文档写 `3.2`；旧值 `1.0` / `2.0` / `2.1` / `3.0` / `3.1` 收下并归一为 `3.2`；其余值报「必须是 3.2」 | `app/core/question_contract.py`、`app/core/contract.py:16` |
| `id` | 是 | `^q_[A-Za-z0-9_-]{8,64}$` | `app/core/question_contract.py:50`、`app/core/question_contract.py:145` |
| `type` | 是 | `single_choice` / `multiple_choice` / `fill_blank` / `solution` / `proof`（**没有 `unknown`**） | `app/core/question_contract_stem.py:26`、`app/core/question_contract.py:146` |
| `stem` | 是 | 字符串，1–50000 字符 | `app/core/question_contract.py:147-148` |
| `stem_key` | 3.0 必填 | `^s_[A-Za-z0-9_-]{8,64}$`；旧文档缺省按 `id` 派生 | `app/core/question_contract.py:143`、`app/core/question_contract.py:157-158`、`app/core/question_contract.py:96-102` |
| `prompt` | 3.0 必填（可空串） | 0–5000 字符 | `app/core/question_contract.py:143`、`app/core/question_contract.py:159-160` |
| `ordinal` | 否 | 整数 1–99，缺省 `1` | `app/core/question_contract.py:161-162` |
| `options` | 选择题必填 | 2–12 项；非选择题带选项即拒（旧文档不追溯） | `app/core/question_contract.py:167-179` |
| `answer` | 否 | 见「题型与答案」 | `app/core/question_contract.py:181-198` |
| `solution` | 否 | 1–50000 字符；有 `solutions` 时恒等于主解内容 | `app/core/question_contract.py`、`app/core/question_contract_solution.py` |
| `solutions` | 否 | 1–8 条解析数组；每条 `content` 1–50000 字符，可选 `title` ≤80 字符、`is_primary` 布尔；最多一条主解，缺省第一条为主解 | `app/core/question_contract_solution.py` |
| `grade` | 否 | ≤20 字符 | `app/core/question_contract.py:163` |
| `difficulty` / `level` | 二选一必填 | `L1`–`L5`；两者同时出现必须相同 | `app/core/question_contract.py:149-156` |
| `tags` | 否 | ≤32 项，每项 1–32 字符，不得重复 | `app/core/question_contract.py:200-207` |
| `taxonomy` | 否 | 见「分类（taxonomy）」 | `app/core/question_contract.py:209-210` |
| `source` | 否 | 见「题源（source）」 | `app/core/question_contract.py:211-212` |
| `images` | 否 | ≤32 项 | `app/core/question_contract.py:213-218` |
| `extensions` | 否 | 对象，≤32 个键，键 `^[a-z0-9]+(\.[a-z0-9-]+)+$` | `app/core/question_contract.py:51`、`app/core/question_contract.py:220-233` |
| `meta` | 是 | 见「元信息（meta）」 | `app/core/question_contract.py:134`、`app/core/question_contract.py:235-236` |

`as_document()` 的固定输出键（`app/core/question_contract.py:247-271`）：`schema_version`、
`id`、`type`、`stem_key`、`prompt`、`ordinal`、`stem`、`difficulty`、`meta` 必出；
`options`、`answer`、`solution`、`solutions`、`grade`、`tags`、`taxonomy`、`source`、
`images`、`extensions` 非空才出。`level` 只是入口别名，不会写进输出文档。
`solution` 始终是主解正文；旧文档不传 `solutions` 时输出不出现该键，与 3.1 逐字一致。

## 一题多解（solutions）

3.2 新增可选数组 `solutions`，一条 = 一种解法；数组顺序即展示顺序（落库为
`question_solutions.sort_order`），每条可带标题（如「解法一」）与主解标记：

```json
"solutions": [
  {"title": "解法一", "content": "配方法……", "is_primary": true},
  {"title": "解法二", "content": "导数法……", "is_primary": false}
]
```

归一规则（`app/core/question_contract_solution.py`）：

- `solutions` 缺省：只认 `solution`，输出文档不新增键（旧客户端完全兼容）。
- 给了 `solutions`：最多 8 条，每条正文 1–50000 字符且非空白，标题 ≤80 字符
  （空串归一为无标题）；`is_primary=true` 最多一条，都没标时若 `solution`
  恰好等于某一条正文则那条为主解，否则第一条为主解。
- `solution` 恒等于主解正文；两者同时出现且不一致直接报错。
- `solutions: []` 表示清空解析（此时不能再带非空 `solution`）。
- 空数组、缺 `solutions` 的旧文档归一后都不会凭空长出 `solutions`。
- 题库落库：每条解析写 `question_solutions` 一行（`title` / `content` / `is_primary` /
  `sort_order`）；`title` 列由 schema v27 迁移新增（备份优先，旧单解行保持 `NULL`）。
  读回时单解题仍只输出 `solution`，多解题（或带标题的单解）才带 `solutions`。

## 难度

- 契约只认五个编码：`("L1", "L2", "L3", "L4", "L5")`（`DIFFICULTY_LEVELS`，
  `app/core/contract.py:24`），元组顺序即由浅到深。
- 代码里没有难度中文名：中文展示名归字典表 `dict_difficulties`，契约层只存编码
  （`app/core/contract.py:7-8`、`jzo_plugin_sdk/contract.py:3-4`）。编辑器契约测试把
  `L1 概念理解` … `L5 探究创新` 逐个断言为**不许出现在插件本地**的反例
  （`tests/test_editor_contract.py:745-751`）——中文字面量属于字典表，不属于契约，
  本文档因此不写死中文名，避免成为第二份措辞。
- 旧口径在写入前归一：`basic`→`L1`、`medium`→`L2`、`hard`→`L3`、`novel`→`L4`
  （`LEGACY_DIFFICULTY`，`app/core/contract.py:18-23`；`normalize_difficulty`，
  `app/core/contract.py:29-33`）。归一不看文档版本：3.0 文档写 `difficulty = "basic"`
  也会被吃成 `L1`（`app/core/question_contract.py:155-156`）。
- `L5` 只由新口径写入：归一只产出 `L1`–`L4`（`app/core/contract.py:17`）。
- `level` 是 `difficulty` 的别名（设计稿里字段名叫 `difficulty`）：只给 `level` 合法；
  两个都给且不相等直接拒「`(root).level: 与 difficulty 不一致`」
  （`app/core/question_contract.py:149-154`）。
- 两个都不给只报一条「`(root).difficulty: 必填字段缺失`」
  （`app/core/question_contract.py:150-151`）。

## 题型与答案

`answer.kind` 枚举：`choice` / `text` / `expression` / `proof` / `unknown`
（`ANSWER_KINDS`，`app/core/question_contract.py:48`；枚举校验
`app/core/question_contract.py:64`）。

| `type` | `answer.kind` 只准 | 额外要求 |
| --- | --- | --- |
| `single_choice` | `choice` | `choice_keys` 恰好 1 项 |
| `multiple_choice` | `choice` | `choice_keys` 2–8 项 |
| `fill_blank` | `text` / `expression` | — |
| `solution` / `proof` | `text` / `expression` / `proof` | — |

以上组合规则见 `app/core/question_contract.py:184-198`。

`answer` 结构（`app/core/question_contract.py:54-93`）：

- `kind` 必填（`app/core/question_contract.py:63-64`）。
- `choice_keys`：1–8 项，每项 `A`–`H`，不得重复
  （`app/core/question_contract.py:66-73`）。
- `content`：≤20000 字符（`app/core/question_contract.py:76`）；`final`：≤2000 字符
  （`app/core/question_contract.py:79`）。
- `kind=choice` 必须给 `choice_keys`（`app/core/question_contract.py:80-81`）；
  `kind` 为 text/expression/proof 必须给 `content`
  （`app/core/question_contract.py:82-83`）。

## 选项

- `key`：`A`–`H`（`^[A-H]$`，`app/core/question_contract_stem.py:32`、
  `app/core/question_contract_stem.py:109`）。
- `content`：≤5000 字符（`app/core/question_contract_stem.py:110`）。
- 可选 `image_ids`：≤4 项，每项 `^img_[A-Za-z0-9_-]{1,63}$`，不得重复
  （`app/core/question_contract_stem.py:111-118`、`app/core/question_contract_stem.py:31`）。
- 选项数组整体 2–12 项（`app/core/question_contract.py:169-170`、
  `app/core/question_contract_stem.py:162-163`）。

## 分类（taxonomy）

白名单 `app/core/question_contract_source.py:43-46`：

- `textbook` / `chapter` / `section` / `topic`：各 1–64 字符
  （`app/core/question_contract_source.py:48`）。
- `exam_point_ids`：≤8 项，每项 1–64 字符，不得重复
  （`app/core/question_contract_source.py:61-67`）。旧字段 `topic_ids`、
  `exam_direction_ids` 仍按考点读入（`app/core/question_contract_source.py:43-45`、
  `app/core/question_contract_source.py:91`），写出一律用 `exam_point_ids`
  （`app/core/question_contract_source.py:97-111`）。
- `knowledge_point_ids`：≤8 项，每项 1–64 字符
  （`app/core/question_contract_source.py:61-67`、
  `app/core/question_contract_source.py:92`）。
- `exam_point_names` / `knowledge_names`：编码→中文名的对象，编码 ≤64、名称 ≤120
  （`app/core/question_contract_source.py:69-88`、
  `app/core/question_contract_source.py:93-94`）。只作前端回显，写库时按编码重新解析，
  名称不入关系表（`app/core/question_contract_source.py:37-39`）。

## 题源（source）

白名单 `app/core/question_contract_source.py:135-137`：

| 字段 | 取值 / 上限 | 依据 |
| --- | --- | --- |
| `year` | 整数 1900–2100 | `app/core/question_contract_source.py:143` |
| `month` | 整数 1–12 | `app/core/question_contract_source.py:144-147` |
| `mock_round` | 整数 1–10 | `app/core/question_contract_source.py:148-151` |
| `semester` | `上学期` / `下学期` | `app/core/question_contract_source.py:152-155` |
| `region` / `body` / `school` / `scene_type` / `exam_type` | 各 ≤64 字符 | `app/core/question_contract_source.py:157-162` |
| `exam_org_name` / `paper_title` | 各 ≤120 字符 | `app/core/question_contract_source.py:157-162` |
| `question_no` | ≤32 字符 | `app/core/question_contract_source.py:157-162` |
| `school_id` | `^sch_[A-Za-z0-9_-]{4,40}$` | `app/core/question_contract_source.py:26`、`app/core/question_contract_source.py:163-164` |
| `school_ids` | ≤24 项，每项同 `school_id` 正则，不得重复 | `app/core/question_contract_source.py:166-172` |

- 题源类型字段（原 `kind`）自 3.1 起移除：考试类型统一看 `exam_type`（字典口径），不再另设题源分类。
- 学校名照旧可写（`school`，≤64 字符），另配 `school_id` / `school_ids` 存稳定身份
  （`app/core/question_contract_source.py:156-172`、
  `app/core/question_contract_source.py:176-186`）。
- 未知键拒（`app/core/question_contract_source.py:135-138`）。

## 配图（images）

结构见 `app/core/question_contract_stem.py:53-97`：

- 必填 `id`（`^img_[A-Za-z0-9_-]{1,63}$`，`app/core/question_contract_stem.py:31`）、
  `role`（`stem` / `option` / `solution`，`app/core/question_contract_stem.py:28`）、
  `uri`（`^(asset://img_[A-Za-z0-9_-]+|/static/uploads/[^\s]+)$`，
  `app/core/question_contract_stem.py:33`）（`app/core/question_contract_stem.py:65-70`）。
- 可选 `option_key`（`A`–`H`）；`role=option` 时必须给
  （`app/core/question_contract_stem.py:71-76`）。
- `alt` ≤200 字符（`app/core/question_contract_stem.py:79`）；`sha256` 为 64 位小写十六进制
  `^[a-f0-9]{64}$`（`app/core/question_contract_stem.py:82`、`app/core/question_contract_stem.py:34`）。
- `layout` 是对象：`align` ∈ `inline` / `left` / `center` / `right`（缺省 `center`）、
  `size` ∈ `auto` / `small` / `medium` / `large`（缺省 `auto`）
  （`app/core/question_contract_stem.py:37-48`）。
- `tikz_code` ≤20000 字符（`app/core/question_contract_stem.py:86-87`）。

## 元信息（meta）

结构见 `app/core/question_contract_source.py:186-216`：

| 字段 | 必填 | 取值 | 依据 |
| --- | --- | --- | --- |
| `created_at` / `updated_at` | 是 | 字符串；只校验类型，无长度与格式约束 | `app/core/question_contract_source.py:197-198` |
| `revision` | 是 | 整数 ≥1 | `app/core/question_contract_source.py:199` |
| `status` | 是 | `draft` / `published` / `archived`（`STATUSES`） | `app/core/question_contract_source.py:25`、`app/core/question_contract_source.py:200` |
| `author` | 否 | ≤64 字符 | `app/core/question_contract_source.py:201` |

## 扩展（extensions）

- 必须是对象；最多 32 个键（`app/core/question_contract.py:223-229`）。
- 键必须是小写反向域名：`^[a-z0-9]+(\.[a-z0-9-]+)+$`
  （`app/core/question_contract.py:51`、`app/core/question_contract.py:230-232`）；
  `handwriting`、`Org.Example.X` 这类写法直接拒。
- 值不解释、不改写，底座只保证原样存取（`app/core/question_contract.py:233`、
  `docs/AGENTS.md:38`）。

## Stem 文档（题干层）

白名单 `app/core/question_contract_stem.py:143-144`：

| 字段 | 必填 | 取值 | 依据 |
| --- | --- | --- | --- |
| `stem_key` | 是 | `^s_[A-Za-z0-9_-]{8,64}$` | `app/core/question_contract_stem.py:146-149`、`app/core/question_contract_stem.py:30` |
| `content` | 是 | 1–50000 字符 | `app/core/question_contract_stem.py:150-151` |
| `format` | 是 | 同题型五值枚举 | `app/core/question_contract_stem.py:152`、`app/core/question_contract_stem.py:26` |
| `module_code` | 是 | 1–64 字符 | `app/core/question_contract_stem.py:153-154` |
| `exam_key` | 否 | ≤120 字符 | `app/core/question_contract_stem.py:155-156` |
| `volume_code` | 否 | ≤64 字符 | `app/core/question_contract_stem.py:157-158` |
| `options` | 选择题必填 | 2–12 项，结构同「选项」 | `app/core/question_contract_stem.py:160-173` |
| `source` | 否 | 同 Question 的 `source` | `app/core/question_contract_stem.py:175-176` |

- `format` 是选择题时必须有选项；非选择题带选项即拒
  （`app/core/question_contract_stem.py:169-173`）。
- 题干层不收难度、答案、解析：根上出现 `difficulty` 等问法字段按未知字段拒收
  （`app/core/question_contract_stem.py:143-145`）。
- `as_document()` 的输出键：`stem_key`、`content`、`format`、`module_code` 必出，
  `exam_key`、`volume_code`、`options`、`source` 非空才出
  （`app/core/question_contract_stem.py:183-198`）。

## 旧版兼容与归一

`normalize_document`（`app/core/question_contract.py:283-289`）把旧文档转成 3.0 标准文档：

| 旧写法 | 3.0 处理 | 依据 |
| --- | --- | --- |
| `schema_version` 为 `1.0` / `2.0` / `2.1` / `3.0` / `3.1` | 收下并升为 `3.2` | `app/core/contract.py:16`、`app/core/question_contract.py` |
| 缺 `stem_key` | 按 `id` 派生：`s_` + `id` 去掉 `q_` 前缀后只留 `[A-Za-z0-9_-]`，不足 8 位补 `0`，截到 64 位 | `app/core/question_contract.py:96-102`、`app/core/question_contract.py:157-158` |
| 缺 `prompt` / `ordinal` | 补空串 / `1` | `app/core/question_contract.py:159-162` |
| `difficulty` 写 `basic` / `medium` / `hard` / `novel` | 归一为 `L1` / `L2` / `L3` / `L4` | `app/core/contract.py:18-23` |
| 只给 `level` | 当作 `difficulty` 读入，输出只写 `difficulty` | `app/core/question_contract.py:149-156`、`app/core/question_contract.py:256` |
| `taxonomy.topic_ids` / `exam_direction_ids` | 按 `exam_point_ids` 读入 | `app/core/question_contract_source.py:43-45`、`app/core/question_contract_source.py:91` |
| 旧文档在非选择题上挂 `options` | 不追溯（仅旧版本文档放行） | `app/core/question_contract.py:176-179` |
| `type` 写 `unknown` | 不再合法：题型枚举已删 `unknown` | `app/core/question_contract_stem.py:26` |

## 示例（3.2 标准文档）

以下片段可直接作为插件 `seed/questions.toml` 的 `[[questions]]` 项，与
`tests/test_question_contract.py:17-38` 的基准文档同构，逐字通过 `validate`：

```toml
[[questions]]
schema_version = "3.2"
id = "q_01J9Z3K4M5N6P7Q8R9S0T1V2W3"
type = "single_choice"
stem_key = "s_01J9Z3K4M5N6P7Q8R9S0T1V2W3"
prompt = ""
ordinal = 1
stem = "已知 $x=1$，求 $x+1$。"
difficulty = "L1"
tags = ["代数"]

[questions.answer]
kind = "choice"
choice_keys = ["B"]
final = "B"

[questions.meta]
created_at = "2026-10-21T20:00:00+08:00"
updated_at = "2026-10-21T20:00:00+08:00"
revision = 1
status = "published"

[[questions.options]]
key = "A"
content = "$1$"

[[questions.options]]
key = "B"
content = "$2$"
```

仓库自带的 `examples/demo_plugin/seed/questions.toml`（2026-12-06 核对）仍是 5 题 `2.1` 遗留文档，靠归一读入
（实测 `q_demo_bank_0001` → `stem_key = "s_demo_bank_0001"`、`prompt = ""`、`ordinal = 1`）；
该文件被 `tests/test_question_contract.py:60-66` 与
`examples/build_demo_plugin.py:47-55` 逐题校验。新题请直接按上面的 3.0 写。

## 变更规矩

改契约必须同时改 `app/core/question_contract*.py` 的 dataclass 与校验、补测试、更新本文档；
破坏性变更升 `CONTRACT_VERSION` 主版本并说明迁移方式（`docs/AGENTS.md:37`）。
定向回归至少跑 `.venv\Scripts\python.exe -m unittest tests.test_question_contract`。
