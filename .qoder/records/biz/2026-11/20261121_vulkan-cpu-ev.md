# 业务记录 · 大图 CPU 完成耗时证据（#VULKAN-CPU-EV）

【状态】 已交付（证据卡，零源码改动；一笔本地提交含回单与记录，push hold 待中央枢纽验收）
【发起日期】 2026-11-21
【需求名】 vulkan-cpu-ev
【交付版本】 底座版本号未升（纯证据卡，只新增回单与业务记录）

## [REQ] 2026-11-21

背景：本机 RX 5600 XT（RDNA1）Vulkan 后端在 llama.cpp 有大图 hang（上游 #28808 未修），
单图视觉 token 超 ≈245–400 即可能卡死/掉设备，生产默认 `-ngl 999` 在大图上是红的。
生产另有 CPU 慢兜底分支（`vlm_service.start()` 在 GPU 不就绪时 `-ngl 0`），但「大图在 CPU 上
能不能跑完、要多久」一直没有实测证据，本卡补这笔欠账。

验收：① 用本卡私有 CPU 实例（不碰生产暖实例、不碰 GPU、禁止 -ngl 999 跑大图），小图基线
＋1848×1920 大图各一次，记录是否 200、耗时、usage、正文前 300 字；② 超时就如实记超时；
③ 证据落 `.system_generated/vulkan-cpu-ev/<tag>-cpu/`（probe.toml／small.png／large.png／
cpu_server.log／probe.log）；④ 前后 llama-server PID 集合未变、本卡端口已关；
⑤ 零源码改动（只新增回单＋业务记录）。
红线：vlm_service/vlm_setup/vlm_local 零改、生产默认参数零改、engines/ 只读、data/ 零写、
插件仓零改、出网零、只点杀本卡自己起的 PID、禁 taskkill /IM、总时长 ≤45 分钟。

## [IMPL] 2026-11-21

- 本卡探针 `run_cpu_probe.py` 住证据目录（不进 `tools/`，保证零源码改动），只读调用
  `vlm_setup.model_paths("intern")` 与 `vlm_local.QUESTION_PROMPT`。
- 本卡私有实例命令（日志只写证据目录，`JZO_DATA_DIR` 隔离到证据目录 `data/`）：
  `llama-server --model InternVL3-2B.Q4_K_M.gguf --mmproj InternVL3-2B.mmproj-f16.gguf
  --host 127.0.0.1 --port 47891 --api-key *** -ngl 0 --no-mmproj-offload
  --ubatch-size 1 --ctx-size 8192 --jinja`。
- 批宽试起定位：卡面 `--batch-size 1` 在本 build 模型加载即崩
  （`llama-context.cpp:2289 GGML_ASSERT(n_outputs_max <= cparams.n_outputs_max)`）；
  `--ubatch-size 1` 单独可用；故只去 `--batch-size 1`。
- 加 `--no-mmproj-offload`：该 build 默认 `mmproj-offload=enabled`，不加会把视觉编码器放上 Vulkan，
  与「不依赖 GPU」判据冲突。
- 请求同生产 `_chat` 形态：多模态 content（data URL 图＋`QUESTION_PROMPT` 原文），
  `temperature=0.1`、`max_tokens=256`；小图单次封顶 300s、大图单次封顶按剩余预算取 1570.9s。

## [VERIFY] 2026-11-21

- 实例 PID 16004，**2.54 秒就绪**；日志 `n_threads = 4`，无 GPU/Vulkan/offload 行。
- 小图 448×448：HTTP 200，**45.36 秒**，`prompt 578 / completion 124 / total 702`。
- 大图 1848×1920：HTTP 200，**310.65 秒**，`prompt 3650 / completion 122 / total 3772`；
  返回可解析题目 JSON（答案 2）；**CPU 能跑完，未超时**。
- 收口：只 `taskkill /PID 16004 /T /F`（rc=0），端口 47891 关闭；前后 llama-server PID 集合
  均为空（65496 暖实例本轮未启动，未碰）；判据 5/5。
- 快门禁 PASS（6 项）。
- 证据：`.system_generated/vulkan-cpu-ev/20261121-140847-cpu/probe.toml`＋`cpu_server.log`＋
  `small.png`＋`large.png`＋`probe.log`＋三份批宽试起日志；
  回单 `docs/handoff/receipts/vulkan-cpu-ev.md`。
- 登记待枢纽判断：生产 CPU 兜底分支只用 `-ngl 0`、未加 `--no-mmproj-offload`，按本 build 默认值
  视觉编码器可能仍上 Vulkan；本卡按红线未实测该 GPU 路径。
