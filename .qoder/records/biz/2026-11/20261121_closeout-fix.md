# 业务记录 · 收口全量回归三红修复（#CLOSEOUT-FIX）

【状态】 已交付（底座一笔本地提交，push hold 待中央枢纽收口）
【发起日期】 2026-11-21
【需求名】 closeout-fix
【交付版本】 底座版本号未升（测试与 ingest 排版瘦身，回单与代码同笔提交）

## [REQ] 2026-11-21

背景：收口卡 #22 实测全量回归 149 模块 2964 用例，3 个模块红；重启/六座/快门禁/冻结均绿。
本卡只修三红：① `test_command_registry` 期望 editor 2.26.3，实际 manifest 2.26.4；
② `test_ingest_triage` 四百行判据红（service.py=402、route.py=406）；
③ `test_note_warn_merge::test_crlf_lf_same_semantics_verbatim` 时间戳闪烁。
红线：不重构、不拆别文件、不动图标体积预警带；单文件 ≤550 与 `test_file_size_contract` 保持绿；
冻结 506/450 不动；插件仓零触碰；一笔本地提交、不 push。

## [IMPL] 2026-11-21

- `tests/test_command_registry.py:519`：editor 期望 2.26.3 → 2.26.4（先读
  `jiuzhang-plugins/src/org.jiuzhang.editor/plugin.toml:4` 核实）。
- `app/core/ingest/service.py:57-58`：`__all__` 合并两行，402 → 395 行。
- `app/core/ingest/route.py:36-37,283,305,349-351,361-364`：garbled note 拼接、
  append 收尾、节注释空行、`log_stats` 日志调用、`fill_scan_batch` 签名排版收行，
  406 → 398 行；逻辑/字符串/默认值零改。
- `tests/test_note_warn_merge.py:154-177`：新增 `comparable()`，比较前剔除 `id` 与
  `meta.created_at`/`meta.updated_at`；其余字段与 meta 仍逐字比。生产时间戳未动。

## [VERIFY] 2026-11-21

- 三红单测模块全绿；`test_file_size_contract` 13/13；冻结实测 506/450。
- 六个 ingest 模块 53/53；triage+registry+file-size 69/69（triage 21/21）。
- `test_note_warn_merge` 连跑 20 次：OK=20，FAILED=0。
- 全量：`模块 149 个，用例 2964 个，失败模块 0 个`。
- 快门禁：PASS（6 项全过）；体积预警 22 份与基线一致。

## [DEVIATION]

- 红 2 未采用「抽小工具到同目录模块」，只做排版合并，避免扩大改动面；以全量回归兜底。
- 插件仓零改动；`tools/onnx_probe.py` 未跟踪件保持原样未 stage。
