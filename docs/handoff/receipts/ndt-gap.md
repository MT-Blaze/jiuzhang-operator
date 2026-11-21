# 回单 · #NDT-GAP 记号标准 22 条缺口 triage＋安全项实现

【回执编号】 #NDT-GAP
【回执时间】 2026-11-21 13:38:32+08:00
【实际耗时】 跨会话续跑，未连续计时（不编造总时长）
【执行结果】 成功（本卡范围内；一笔本地提交，未 push）

## 1 改动清单

### 1.1 新增

- `app/core/content/answer_forms.py` ×1（317 行）：答案四形态与收口句提取的纯函数层；不读文件、不出网、不猜。
- `tests/test_answer_forms.py` ×1（15 例）：速查表／紧凑行／摘要行／略／乱码／收口句／矛盾／前题尾巴。
- `tests/test_page_skip.py` ×1（5 例）：封面／目录／答题卡／空白四类，外加纯图页不判空、短卷不判、正文页不误判。
- `tests/test_pending_approve_guard.py` ×1（4 例）：题干／解析／选项占位在两条入库路径都被拦，干净题仍放行。

### 1.2 修改

- `app/core/content/scan_text.py:311` `_split_answer`：接 `answer_forms`，返回第四项待核原因；`parse_scan_text` 输出 `answer_review`（:342）。
- `app/core/ingest/intake/text.py:213`：选项答案里有 2 个以上字母即判多选，不再依赖题干自报「（多选）」。
- `app/core/ingest/recognize/local.py:37`：待核原因写进 `extensions["org.jiuzhang.editor"]["answer_pending"]`，随待审题保存。
- `app/core/ingest/render/furniture.py:84` `skipped_pages`：按文字层证据判封面／目录／答题卡／空白；无文字层页与全卷不足 100 字不判。
- `app/core/ingest/render/pdf.py:142`、`:159`：命中整页跳过时不再自动切题，页图照留，并写「第 N 页按…跳过自动切题（页图保留）」。
- `app/core/ingest/service.py:267`、`:296`、`:300`、`:311`、`:377`：页图跳过说明进批次流水；初始化 `page_notes`，页图渲染抛错也不带崩整份作业。
- `app/core/pending/service.py:538` `_refuse_placeholders`：复用池子 `_placeholder_hits` 单源，在 `approve` 两条路径（:577、:581）入库前拦占位符。
- `app/core/pending/assets.py:171` `drop_assets` 返回删不掉的清单；`:191` `remove_batch_files` 统一清切图／页图／原文件副本并逐份记失败。
- `app/core/pending/batch/bank_batches.py:275` 整批删除回报 `files_failed`；`:425` 一键剔除复用同一清理口；`:473` 批次收口把删不掉的件挂 `cleanup_failed`。
- `tests/test_scan_text.py` ＋4 例；`tests/test_ingest_scan.py` ＋2 例；`tests/test_pending_batch_delete.py` ＋2 例。

### 1.3 删除

无。

### 1.4 禁改区自查

- `app/core/question_contract.py`：**未触碰**（`git status` 无该文件）。
- `app/core/content/latex_style_dict.py`：**未触碰**（506 行冻结面）。
- `data/`：**零写**；探针 `JZO_DATA_DIR` 指向 `.system_generated/ndt-gap-fix/data`，`test_papers/` 只读。
- 插件仓：**零改动**；本卡所有插件落点只登记，不改源码。
- 出网：零；未调用任何模型或外部服务。

### 1.5 22 条去向表（已实现 5 / 登记不做 7 / 暂缓 10）

| 编号 | 裁决 | 理由 | 落点 | 测试 |
|---|---|---|---|---|
| 6 | 登记不做（须主公拍板契约变更） | `IMAGE_ROLES` 只收 stem/option/solution，加 answer 属契约破坏性变更；本卡零触，登记待拍板 | `app/core/question_contract.py:30` | —（未改代码） |
| 8 | 登记不做（既定裁决） | 2026-11 已定 TikZ 不接；录题台不生成 tikz 代码，专用插件不立 | `app/api/tikz.py:24` | — |
| 14 | 已实现 | 入库前复用池子占位判定，命中即拒并报占位标记；不另抄一份识别规则 | `app/core/pending/service.py:538`；`pool/service.py:715` | `test_pending_approve_guard` 4/4 |
| 15 | 暂缓（待 UI 卡，需目验） | 按 role 自动落位是插件侧插图动作；现只有光标手工插入，本卡不动插件仓 | `plugins/org.jiuzhang.editor/dist/ui_illustration.js` | — |
| 16 | 暂缓（待 UI 卡，需目验） | `%` 到行尾注释需改渲染器词法；本卡不动插件仓 | `plugins/org.jiuzhang.editor/dist/core_rich.js:45` | — |
| 19 | 暂缓（待 UI 卡，需目验） | `% AI生成` 标记常量与屏幕浅灰／打印隐藏分支均未落；本卡不动插件仓 | `plugins/org.jiuzhang.editor/dist/ui_ai_copilot.js:104` | — |
| 20 | 暂缓（实测欠账） | 思考档位要按供应商能力矩阵发 low/medium，高不开；本卡无出网，不能实测各链路是否支持，硬加参数会静默失败或报错 | `app/core/ai/platform/client.py:63`（无档位参数） | — |
| 21 | 暂缓（待 UI 卡，需目验） | Ctrl+Z 快照栈属插件编辑器能力；现只用 `uiRevisions` 传参，无程序写入快照栈 | `plugins/org.jiuzhang.editor/dist/ui_format.js:130` | — |
| 22 | 已实现 | 速查表／紧凑行／摘要行／略四形态按原题号取答案；认不出或矛盾留空并给待核原因，绝不猜 | `app/core/content/answer_forms.py:209`；`scan_text.py:311` | `test_answer_forms` 15/15；`test_scan_text` 18/18 |
| 23 | 暂缓（待 UI 卡，需目验） | 收样按钮与插件私有样例抽屉均未建；收样命令与存储面需插件卡设计 | `plugins/org.jiuzhang.editor/dist/ui_pool_panel.js`（无样例库） | — |
| 24 | 已实现 | 四类页按文字层证据判定并逐页写页号＋原因；无文字层页、纯图卷、短卷不跳，页图保留可手框 | `furniture.py:84`；`pdf.py:142`；`service.py:311` | `test_page_skip` 5/5；`test_page_render` 64/64；`test_ingest_scan` 16/16 |
| 27 | 暂缓 | 后端启动偏好 `resolve()` 只选插件启动页，不查未审批次；插件 `openBatch` 仅内部函数，无对外动作。补后端查询没有消费者，需与插件卡同批做 | `app/core/workspace/startup/startup_prefs.py:129`；`plugins/.../ui_batches.js:537` | — |
| 29 | 已实现（收口） | 入库收尾原本已自动触发 `_settle_batch`；本次补齐删失败逐份列名，并保留 live=0、扫描批页图不删、未审不归零不清理的守卫 | `bank_batches.py:439`；`batch/finish.py:17` | `test_pending_batch_delete` 9/9 |
| 31 | 已实现 | 答案空、解析非空时只从末段「故答案为／故选／综上／因此」摘；无收口或互相矛盾留空 | `answer_forms.py:283`；`scan_text.py:311` | `test_answer_forms`；`test_scan_text` |
| 32 | 登记不做（既定裁决） | 模型配置面已定 7 链路单道、单源继承；不另立解题槽选择器，避免配置面分裂 | `app/core/ai/platform/center.py:35`；`ingest/model_prefs.py` | — |
| 33 | 登记不做（既定裁决） | 同上：三槽拆分与 7 链路单道冲突，维持单源继承 | `app/core/ai/platform/center.py:35` | — |
| 34 | 登记不做（既定裁决） | 考向树已下线，自动打考向没有可落的树；强行做会复活已砍能力 | 标准表 34 行；`ui_topics.js` 不在线 | — |
| 35 | 登记不做（既定裁决） | 考向树已下线（`ui_topics.js:5`），逐级下钻无依据 | `plugins/org.jiuzhang.editor/dist/ui_topics.js:5` | — |
| 37 | 暂缓（实测欠账） | 思考档位默认值要按题型分桶实测准确率／耗时；本卡无出网，登记实测欠账，与 #20 同批 | `app/core/ai/platform/client.py:63` | — |
| 38 | 登记不做 | 标准表 38 行已自标「范围外登记」；成品库不在本次录题链路范围 | `docs/question-cutting-pipeline.md` 标准表 38 行；`org.jiuzhang.paper-gen` | — |
| 40 | 暂缓（待 UI 卡，需目验） | 收样按钮与私有抽屉未见实现；需插件卡定入口与存储 | `plugins/org.jiuzhang.editor/dist/ui_approve.js`（无收样动作） | — |
| 46 | 暂缓（待 UI 卡，需目验） | 底部仍有【存为待审】三钮，撤钮属插件 UI；本卡不动插件仓 | `plugins/org.jiuzhang.editor/dist/ui_approve.js:255` | — |

## 2 包结构自检

本次不涉及插件：未改 `plugins/org.jiuzhang.*` 任何文件，无 plugin.toml、LICENSE、host_version 变更。

## 3 三查结果

本卡零插件源码改动，三查不适用于插件；对新增／改动的底座文件实测：

```
grep -E "fetch\(|parent\.document|localStorage" \
  app/core/content/answer_forms.py app/core/ingest/render/furniture.py \
  app/core/pending/service.py | wc -l
0
```

未新增 API 路由与请求 id，不涉及 BAD_REQUEST_ID 口径。

## 4 测试与探针

### 4.1 单测（解释器 `.venv/Scripts/python.exe -m unittest tests.<模块>`）

- 新增：`test_answer_forms` 15/15；`test_page_skip` 5/5；`test_pending_approve_guard` 4/4。
- 军令点名：`test_scan_text` 18/18；`test_ingest_scan` 16/16；`test_page_render` 64/64（skipped=4 既有）；`test_pending_meta` 26/26。
- 改动落点既有：`test_pending_batch_delete` 9/9；`test_pending_purge` 17/17；`test_pending_pool` 44/44；`test_pending_api` 35/35（skipped=5）。
- 合计 253 例：`Ran 253 tests in 30.956s` → `OK (skipped=9)`。

### 4.2 真卷探针（#22／#24／#31）

命令：

```
JZO_DATA_DIR="$PWD/.system_generated/ndt-gap-fix/data" \
  .venv/Scripts/python.exe .system_generated/ndt-gap-fix/probe.py after
```

基线代码由 `git archive HEAD` 解到 `.system_generated/ndt-gap-fix/base`，同一探针以
`JZO_PROBE_CODE` 指向基线跑 `before`。证据：

- `.system_generated/ndt-gap-fix/before.txt`（115 行，`code=...base`）
- `.system_generated/ndt-gap-fix/after.txt`（115 行）
- `.system_generated/ndt-gap-fix/probe.py`、`base/`、`data/`（`.gitignore:18` 已忽略，不入库）

五卷：A2（12 页）、A3（4 页）、I1（12 页）、E3（2 页两栏）、D2（2 页纯图）。
`skips=0` 卷卷如此；E3／D2 纯图页未被当空白丢弃。

`before` / `after` 除表头 tag 行外，只有三处答案补读：

- A2 第 4 题 `answer='A'`（原文「故选：A」）
- A2 第 8 题 `answer='B'`（原文「故选：B」）
- I1 第 12 题 `answer='1'`（答案页首行「12. 1」，题号被剥后从原文补找）

其余各行逐字一致。真实五卷没有速查表／紧凑行样本，故 #22 的四形态由合成单测钉住；#31 在 A2 有真卷活证；#24 在五卷零误跳，四类页由合成单测钉住。

### 4.3 快门禁

```
bash scripts/check-quick-gate.sh
check-quick-gate: PASS（6 项全过）
```

体积预警 22 份（存量看板），其中本卡涉及 `app/core/pending/batch/bank_batches.py=482` 行，处于 451–550 警告带，见 §5。

## 5 未决问题与偏离

- **#27 阻塞面已查清**：`startup_prefs.resolve()` 只解析插件启动页；不查中转站未审批次。插件 `openBatch` 只在 `ui_batches.js` 内部被调用，未导出为宿主动作。只补后端查询没有消费者，故暂缓；落点与理由已写进去向表。
- **#20／#37 实测欠账**：思考档位要真实供应商能力矩阵与同批低／中两跑；本卡无出网，不硬写默认值，登记为实测欠账。
- **#22 展示面**：待核原因已随待审题存进 `extensions["org.jiuzhang.editor"]["answer_pending"]`，底座可读；卡面如何显示（琥珀／行内提示）属插件 UI，待与 #15／#19／#21 同批目验。
- **探针期修掉的误报**：初版速查表／紧凑行在真卷误认 A2 第 13 题的小数表与 I1 第 12 题的「教学提示」小标题。已改为整行速查表、小数表拒绝、题干行与小标题过滤，并按原卷原文补找被剥掉题号的答案；最终 diff 只剩上述三处真答案。
- **文件行数披露**：`bank_batches.py` 482 行（451–550 警告带）；`app/core/pending/service.py` 657 行，本卡前已超限，本卡仅 ＋13 行（未拆存量）；`pdf.py` 445、`furniture.py` 329、`answer_forms.py` 317、`scan_text.py` 387，均在 450 内。
- **提交口径**：一笔本地提交，瞬态身份 `git -c user.name=MT-Blaze -c user.email=tianxiulaoshi@163.com commit`；未写 git config，未 amend，未 push；`tools/onnx_probe.py` 保持未暂存。
