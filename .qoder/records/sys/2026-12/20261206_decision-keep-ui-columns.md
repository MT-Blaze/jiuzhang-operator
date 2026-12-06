# 用户裁决：ui_columns.js（1034 行）保留不拆，门禁改打 [保留]

- 日期: 2026-12-06
- 类型: decision
- 执行者: 子 Agent（line-rule）／裁决：用户（经主对话转达）
- 等级: L1

## 裁决

`plugins/org.jiuzhang.editor/dist/ui_columns.js`（实测 **1034 行**，冻结台账键 800）**不拆，保持现状**。
它是台账里唯一越过 1000 行强制拆分线的存量文件；2026-12-06 上一轮引入的 `[待拆]` 提示会每次门禁
催一次，用户判定属于骚扰，故改为登记「保留」。

## 机制（改动最小的做法）

- `tests/test_file_size_contract.py` 新增显式名单：

  ```python
  KEEP_OVER_1000 = {
      "plugins/org.jiuzhang.editor/dist/ui_columns.js": "2026-12-06 用户裁决暂不拆",
  }
  ```

  台账值仍是 int（冻结行数），不动既有结构；只按 rel 查这张表。
- `verdict()` 台账分支：越过 1000 行时先查 `KEEP_OVER_1000`——
  命中打 `[保留] <rel>=N 行（裁决理由）`，未命中仍打 `[待拆] <rel>=N 行（存量超 1000，需拆）`。
  两支都只记录、不判红。
- 门禁输出从
  `[待拆] plugins/org.jiuzhang.editor/dist/ui_columns.js=1034 行（存量超 1000，需拆）`
  改为
  `[保留] plugins/org.jiuzhang.editor/dist/ui_columns.js=1034 行（2026-12-06 用户裁决暂不拆）`。
- 汇总行增加「经用户裁决保留 N 份」（当前 1 份）。
- 名单纪律：只收台账里已有的键，且必须有本条裁决记录可查；新增条目要用户明说，不许自己塞。

## 不变的部分（明确边界）

- **新文件（不在 `LEGACY_OVER_CEILING` 里）>1000 行照样判红**，这条没动。
- 551–1000 行仍是「记一笔」（[WARN]，不判红）；451–550 行仍只记录。
- 台账仍只减不增；`[待拆]` 通道照旧留给将来其它越线存量。
- 不拆、不改 `ui_columns.js` 一行代码。

## 涉及文件

- 修改：`tests/test_file_size_contract.py`（新增 `KEEP_OVER_1000`、`verdict()` 保留分支、
  汇总行保留计数、新增 `test_09_user_kept_legacy_file_prints_keep_line`、相关 docstring）
- 修改：`AGENTS.md`（铁律四补「经用户裁决保留不拆的条目改打 [保留]，不判红、也不再催拆」）
- 修改：`docs/AGENTS.md`（§9.1 第 10 条同步 `KEEP_OVER_1000` / `[保留]` 口径）
- 新增：本记录
- 未改：`plugins/org.jiuzhang.editor/dist/ui_columns.js`（保留现状，一行未动）

## 验证结果

- `.venv\Scripts\python.exe -m unittest tests.test_file_size_contract`：**Ran 17 tests, OK**，rc=0。
- `bash scripts/check-quick-gate.sh`：**PASS（5 项全过）**，rc=0；体积段原文见回单当次输出。
- 命名偏离：无（`20261206_decision-keep-ui-columns.md` 符合 R00 的 `{YYYYMMDD}_{类型}_{主题}.md`）。
