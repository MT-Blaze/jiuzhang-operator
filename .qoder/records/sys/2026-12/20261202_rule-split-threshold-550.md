# 规则变更：单文件拆行阈值收敛为「只有超过 550 行才拆」

- 日期: 2026-12-02
- 类型: rule
- 执行者: 主对话
- 等级: L1

## 变更内容

### 一、口径改写

根 `AGENTS.md` 铁律 4（【500行红线】）由三档口径：

- 旧：≤450 正常；451–550 拉警报并排队拆；>550 硬拦。
- 新：≤550 正常（451–550 只记录行数，不强制排队拆）；>550 硬拦并拆分。
- 冻结台账里的老文件仍只记录、不拦。

### 二、边界事实

- `app/core/question_contract.py` 当前实测 **454 行**，按新口径不拆，仅保留体积提示。
- 451–550 区间的提示继续由 `tests/test_file_size_contract.py` 打印，但不再附带「须排队拆」的强制语义。
- 硬拦判定不变：>550 行仍由同一契约测试判红。

## 涉及文件

- 修改：`AGENTS.md`（铁律 4 一行改写）
- 修改：`tests/test_file_size_contract.py`（模块说明、`verdict` 提示文案、汇总输出与两处断言期望值，共 6 处）
- 修改：`scripts/check-quick-gate.sh`（体积预警注释与标题，行为不变）
- 删除：`.qoder/records/archive/`（空目录壳，git 不追踪；2026-11-18 归档改迁后遗留）
- 未改：`app/core/question_contract.py`（454 行，保持现状）
- 体系资产变更清单：无资产新增 / 改名；空目录壳删除 1 个。

## 验证结果

- `python -m unittest tests.test_file_size_contract`：**Ran 13 tests, OK**。
- `bash scripts/check-quick-gate.sh`：**PASS 5/5**（体积预警 25 份 451–550 行文件，均只记录）。
- `bash scripts/check-naming.sh`：**PASS**（R00 命名合规）。
- `wc -l app/core/question_contract.py`：**454**，处于提示区间，不触发拆分。
- 命名偏离：无（`20261202_rule-split-threshold-550.md` 符合 R00 的 `{日期}_{类型}_{主题}.md`）。
