# 回传单 · py3.14 离线迁移兜底加固（#PY314-FALLBACK）

【回执编号】 #PY314-FALLBACK-01
【回执时间】 2026-11-21 14:05:00+08:00
【实际耗时】 约 20 分钟
【执行结果】 成功

基线：operator `8a05a10`（开工实测 ahead 10）；本卡一笔本地提交，提交后 ahead 11，push hold。

**本卡能力边界（先钉死）**：本卡干不成「让 py3.14 纯 pip 装成 mineru-llama-cpp」——
国内镜像确无 cp314 预编译轮，本卡不伪造轮、不新增下载源、不出网。本卡只把
「无 MinerU 本地座机器」的笼统失败，改成能分清缺源/缺件、并告诉老师下一步点哪儿的可执行指引。

## 【改动清单】

- 新增：`tests/test_vlm_fallback.py` ×1 —— 四分支隔离单测 7 例（临时目录＋monkeypatch，绝不碰真 `engines/`）。
- 修改：`app/core/ingest/vlm_setup.py`（341→416 行）
  - `:8` 模块 docstring 补一行：迁移源缺失/残缺时文案点名下一步（不伪造轮、不承诺）。
  - `:194` 新增常量 `NO_WHEEL_PY=(3,14)`、`MINERU_ADVICE`。
  - `:199 _mineru_bin_folder()` —— 从原 `_mineru_bin` 抽出的同一路径判定逻辑（win32 `Lib/site-packages`／posix `lib/python*/site-packages`）。
  - `:209 _mineru_bin()` —— 改为复用 `_mineru_bin_folder()`；**判定口径原样不动**（server 文件＋ggml-vulkan 库齐才算在）。
  - `:217 _missing_source_pieces(folder)` —— 逐件点名缺「llama-server 可执行文件」/「ggml-vulkan 运行库」。
  - `:226 _no_prebuilt_wheel()` —— py≥3.14 事实判定（只读版本号）。
  - `:230 engine_fallback_report()` —— 新纯函数：返回 `source`（ready 时路径，否则 None）、`state=ready|missing|incomplete`、`missing` 件名、`needs_mineru_first`、`advice`；只读目录＋`health()`（同样只读），不写盘、不起进程、不出网。
  - `:264 _fallback_failure_message(last_error)` —— pip 全败后的分支文案：missing→先装 MinerU 座；incomplete→点名缺件并请重装 MinerU 座；ready（复制失败）→重试指引；保留「发动机安装全败」「py3.14 上游暂无 cp314 预编译轮（CUDA 专轮国内镜像无货，欠账）」事实句。
  - `:302 start_install()` 引擎未装分支（`:310 hint`）—— 初始 status message 追加 `engine_fallback_report()["advice"]`（已装好分支不提示；既有的「创建隔离环境」「engines/vlm/」文案保留）。
  - `:331 _install_engine()` 全败（`:353`）—— 改抛 `_fallback_failure_message(last_error)`；迁移成功后 `engine.toml` 仍写 `origin=engines/mineru 离线迁移`（`_migrate_engine` 未动）。
- 删除：无。
- 未改：`health()` 返回结构、`bin_dir`/`_migrate_engine`/`uninstall`/权重链路；无新增网络调用或镜像源。
- 禁改区自查：
  - `LICENSE` / `docs/AGENTS.md` 铁律一二：未触碰。
  - `app/core/question_contract.py`、`app/core/content/latex_style_dict.py`（冻结 506）：未触碰。
  - `app/core/content/scan_text.py`、`pua_*`、`vlm_local.py`：零改。
  - `engines/`：零写零删（单测把 `config.PROJECT_ROOT` patch 到临时目录；真机只跑 `health()`/`engine_fallback_report()` 只读体检）。
  - `data/`：零写；`test_papers/`：零读写；插件仓：零改；出网：零。
  - `tools/onnx_probe.py`：保持未暂存。

## 【包结构自检】

本次不涉及插件（底座安装兜底文案与判定，插件仓零改）。

## 【三查结果】

本次不涉及插件前端（插件仓零改），仍按单子对兄弟仓 `jiuzhang-plugins/src/` 实测留底：

- `fetch(`：1 命中，仅 `src/org.jiuzhang.editor/dev/preview.html:165`（开发预览页读本地 fixtures.json，既有物，本卡零改；快门禁插件边界检查 PASS）。
- `parent.document`：0。
- `localStorage`：0。
- 请求 id：本次无新增请求 id，不涉及。

## 【测试与探针】

解释器一律 `.venv/Scripts/python.exe`（Python 3.14.6）。

| 模块 | 结果 | 说明 |
|---|---|---|
| `tests.test_vlm_fallback`（新增） | **Ran 7 tests … OK（7/7）** | ready 真复制＋engine.toml／missing 文案点名 MinerU＋3.14＋先装／incomplete 缺 server、缺 vulkan 两例点名件名／report 纯读不改全局状态／点击前 advice 进初始 message／已装发动机不再提 MinerU |
| `tests.test_vlm_setup`（既有，判据零改写） | **Ran 33 tests … OK（33/33）** | 含「全败无迁移源」原判据（`发动机安装全败`＋`CUDA 专轮国内镜像无货`）与迁移成功原判据 |
| `tests.test_mineru_setup`（迁移源口径不误伤） | **Ran 19 tests … OK（19/19）** | MinerU 安装/体检/卸载未受 `_mineru_bin_folder` 抽取影响（该模块不依赖 vlm_setup） |

- 快门禁：`bash scripts/check-quick-gate.sh` → **PASS（6 项全过）**；体积预警 22 份（本卡文件不在 451–550 带内：vlm_setup 416、test_vlm_fallback 162）。
- 真机只读对照（一次，未起进程/未写盘）：Python 3.14.6；`health` = `{"ok": true, "state": "ready", "version": "0.2.1", "engine": "vulkan"}`；`engine_fallback_report` = `state=ready`、`source=E:\jiuzhang\jiuzhang-operator\engines\mineru\Lib\site-packages\mineru_llama_cpp\bin`、`needs_mineru_first=false`、`advice=""`（发动机已装好，不再提示装 MinerU）。
- 真机失败态**未复现**：按卡要求禁止卸载/移动真引擎、禁止真跑 pip，失败分支仅隔离模拟验证；不以模拟冒充真机验收。
- 前端：本次无前端改动。

## 【未决问题与偏离】

- **欠账（本卡不解决）**：py3.14 仍无 cp314 预编译轮；没装 MinerU 本地座的机器，本卡只保证「装失败时看懂下一步」，不保证能装上 VLM 发动机。补轮或独立发动机包仍待另卡。
- **解释性口径**：卡 §B1 字面写 `needs_mineru_first = py>=3.14 且 source 非 ready`，§C 又要求「已有发动机时 … needs_mineru_first=False」。采口径：再加「本机 VLM 发动机未装」条件才为 True——否则已装好的老师会被误导去装 MinerU。已在函数 docstring 写明。
- **解释性口径**：`engines/mineru` 目录**不存在**判 `missing`；目录在但 bin 目录/件不全判 `incomplete`（venv 建了但装败即属此类），incomplete 文案逐件点名并建议重装 MinerU 座。
- **未验证**：真机「无 MinerU 座」「MinerU 残缺」两态无法在不破坏现网的前提下复现；文案与判定只经隔离模拟＋单测取证。
- **偏离**：无其他偏离；failure 文案保留既有「CUDA 专轮国内镜像无货」原句以守住既有判据，不新增承诺性表述。
