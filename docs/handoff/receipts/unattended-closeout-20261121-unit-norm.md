# 单位归一无人值守收口（2026-11-21）

- 收口基线：`72c4e96`（本地 `main` 比 `origin/main` 领先 10 个提交，**未 push**）。
- 工作区：仅 `?? tools/onnx_probe.py`（他人未跟踪文件，未 stage／未改）。
- 结论：四张卡全部收口，9 模块 270 例全绿，快门禁 6/6 通过，真题 10 题／24 片段
  0 失败——满足关机门禁。

## 一、四张卡状态

| 卡 | 内容 | 状态 | 提交 |
| --- | --- | --- | --- |
| #UNIT-NORM-02 | 核心口径：数值＋单位归一、单字母维度证据、范围/公差/尺寸、10 题实测 | 收口 | `3cd474f`，文档 `12ff28d`、`9dbc3f9` |
| #UNIT-NORM-03 | 集成欠账：下游拆壳、转义美元、VLM pending、过程词 | 收口 | `79dc52b` |
| #UNIT-NORM-04 | 路径接线：公共组装点 `_document` 一次归一，六条识别路覆盖 | 收口 | `72c4e96` |
| #UNIT-NORM-05 | 总收口与关机门禁（本文件） | 收口 | 本次 docs 提交 |

## 二、最终核验数字

- 9 模块：**270 例 OK（skipped=5）**，12.711s。

| 模块 | 例数 |
| --- | --- |
| `test_unit_norm` | 61 |
| `test_unit_norm_paths` | 11 |
| `test_clean_latex` | 19 |
| `test_scan_text` | 18 |
| `test_vlm_notation` | 41 |
| `test_question_parser` | 49 |
| `test_build_documents_shapes` | 23 |
| `test_pending_api` | 35（skip 5） |
| `test_file_size_contract` | 13 |

- `bash scripts/check-quick-gate.sh`：**PASS（6 项全过）**，ERROR 0。
- 真题只读回归 `.system_generated/unit-norm-real-04/run_real_bank_combined.py`：
  **10 题／24 片段，失败 0**；`dollar_number` 二次改动 0、最终链路改动 0、pending 0。
- 冻结：`app/core/content/latex_style_dict.py` **506**、
  `app/core/question_contract.py` **450**，均零改。
- 禁改区零触碰：`data/`、`test_papers/`、`engines/`、插件仓、`LICENSE`、
  AGENTS 铁律、`tools/onnx_probe.py`。
- 推送状态：未 push（ahead 10）。

## 三、已知限制（按环境记录，不算红）

1. 云 OCR/VLM 与 MinerU 真服务未跑（无 token、卡内禁出网）；代码路径已接，
   fake 传输层测试全绿，验证到 `save_back` 前的最终题目 dict。
2. 单字母保守病例保持文本（如 `先将5g 的砝码放在`），宁可不包也不误包。
3. `unit_norm.py` 451 行（`wc -l`）／452 splitlines，处于 451–550 预警带；
   门禁只告警不拦，后续扩规则前需先拆文件。
4. 真题语料中「范围/公差/尺寸」真实命中 0（A/B 两库扫描均为 0），
   该三类由单测 golden 覆盖，未伪造真题。
5. 文本类 CJK 单位（如「分」）接入公共点后会补 NBSP，属 #UNIT-NORM-04
   的新口径；与旧存量逐字一致需另行拍板。
6. `bank.write._intake_document`（审核改稿后入库存量）不在识别路径范围，
   未接单位归一。

## 四、关机门禁

- [x] 9 模块全绿
- [x] 快门禁 PASS 6/6
- [x] 真题 10 题／24 片段 0 失败
- [x] 收口文档已落盘并本地提交
- [x] 无代码红、无接线缺口、无提交失败、工作区无异常

满足条件，执行 `shutdown -s -t 30`。
