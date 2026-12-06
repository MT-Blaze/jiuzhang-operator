# 规则变更：单文件拆行阈值二次收敛为「550 降为预警，1000 才强制拆」

- 日期: 2026-12-06
- 类型: rule
- 执行者: 子 Agent（line-rule）／授权：主对话
- 等级: L1

## 变更内容

### 一、口径改写

根 `AGENTS.md` 铁律 4（【500行红线】）由 2026-12-02 的二档口径改为四档口径：

- 旧：≤550 行正常（451–550 只记录行数，不强制排队拆）；>550 行硬拦并拆分。
- 新：单文件以 500 行左右为宜；≤550 行正常（451–550 行只记录行数，不强制拆）；
  **551–1000 行「注意」——记一笔并输出，不强制拆；>1000 行必须拆**。
- 550 从「硬拦」降级为「预警」，1000 成为唯一的强制拆分线。

### 二、冻结台账口径（本次一并拍板）

- 新文件（不在 `LEGACY_OVER_CEILING` 里）>1000 行：**立即判红**。
- 台账存量 >1000 行：**不立即判红**，但每次门禁必须输出一行
  `[待拆] 文件名=N 行（存量超 1000，需拆）`；台账**只减不增**，拆完一个划掉一个。
  理由：现在就判红会让仓库卡在「不绿不能提交」的死锁里，反而逼人往台账塞豁免；
  先用可见的待拆清单推进。
- 当前台账内 >1000 行的只有 `plugins/org.jiuzhang.editor/dist/ui_columns.js`＝**1034 行**（登记待拆）。

### 三、边界事实（2026-12-06 实测）

- 全仓 >550 行的文件共 **21 份，全部在冻结台账里**；其中 20 份落在 551–1000，1 份 1034 行（上述 ui_columns.js）。
  台账外（新文件侧）当前**没有任何 >550 行的文件**。
- 451–550 行区间 **40 份**，仍按「仅记录」处理，口径与 2026-12-02 一致。
- 台账键有 9 条指向已迁走的旧 app 路径（`app/core/pending/*`、`app/core/bank/engine/*`、`app/api/bank.py`），
  test_04 每次打印为「老文件缺失」，只提示不判红；本次不动台账数据。
- `tests/test_ingest_triage.py` 自带的那条体积断言同步到 1000（原 550）， ingest 组当前最大
  `route.py=542`，故该断言不触发。

## 涉及文件

- 修改：`AGENTS.md`（铁律 4 一行改写，含 [待拆] 口径）
- 修改：`docs/AGENTS.md`（§4 分层铁律② 体积口径、§9.1 新增 L0 红线第 10 条）
- 修改：`tests/test_file_size_contract.py`（`SOFT_CEILING=550`／`SPLIT_CEILING=1000` 分流、`verdict` 四档化、
  `print_size_warnings` 双档输出＋待拆计数、`CeilingGateProofTest` 5 例扩到 8 例）
- 修改：`tests/test_ingest_triage.py`（`test_04` 硬断言 550→1000 与说明段）
- 修改：`scripts/check-quick-gate.sh`（体积预警标题与注释，行为不变）
- 未改：`tools/audit_code.py`（经核无任何行数判据，无需改动）
- 未改：`jiuzhang-plugins` 仓（`tests/test_dict_console*.py`、`test_bank_engine_v2.py` 等自带 550 断言，属兄弟仓范围）
- 未拆任何文件：本轮只改规则与门禁
- 体系资产变更清单：新增记录 1 份（本文件），无资产改名/删除

## 验证结果

- `.venv\Scripts\python.exe -m unittest tests.test_file_size_contract`：**Ran 16 tests, OK**，rc=0。
- `.venv\Scripts\python.exe -m unittest tests.test_ingest_triage`：**Ran 22 tests, OK**，rc=0。
- `bash scripts/check-quick-gate.sh`：**PASS（5 项全过）**，rc=0；体积段输出
  `[待拆] plugins/org.jiuzhang.editor/dist/ui_columns.js=1034 行（存量超 1000，需拆）`。
- `.venv\Scripts\python.exe tools/audit_code.py`：**ERROR 0 · WARN 15 · INFO 3**。
- 命名偏离：无（`20261206_rule-split-threshold-1000.md` 符合 R00 的 `{YYYYMMDD}_{类型}_{主题}.md`，存于 `sys/2026-12/`）。
