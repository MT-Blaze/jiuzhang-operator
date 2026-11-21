# 回传单 · 大图 CPU 完成耗时证据（#VULKAN-CPU-EV）

【回执编号】 #VULKAN-CPU-EV-01
【回执时间】 2026-11-21 14:17:00+08:00
【实际耗时】 约 12 分钟（真机探针本体 361.18 秒）
【执行结果】 成功

基线：operator `43da674`（开工实测工作树仅有一个他人未跟踪文件 `tools/onnx_probe.py`，未 stage）。
本卡为证据卡，零源码改动；一笔本地提交只含回单与业务记录，push hold。

结论先行：**1848×1920 大图在本机 CPU（-ngl 0）上能跑完**——HTTP 200，总耗时 **310.65 秒**，
`usage.prompt_tokens=3650`、`completion_tokens=122`，返回的是可解析的题目 JSON（答案 2）。
GPU 大图 hang 的既有结论不变（本卡未用 -ngl 999 跑大图，未复现）。

## 【改动清单】

- 新增：`docs/handoff/receipts/vulkan-cpu-ev.md` ×1 —— 本回单。
- 新增：`.qoder/records/biz/2026-11/20261121_vulkan-cpu-ev.md` ×1 —— 过程业务记录。
- 证据产物（`.system_generated/`，已被 `.gitignore:18` 忽略，不进 git）：
  `E:\jiuzhang\jiuzhang-operator\.system_generated\vulkan-cpu-ev\20261121-140847-cpu\`
  - `probe.toml`（判据与全部实测数字）、`probe.log`、`cpu_server.log`（本卡实例日志）、
    `small.png`（448×448）、`large.png`（1848×1920）、`data/`（JZO_DATA_DIR 隔离位）；
  - `run_cpu_probe.py`（本卡探针脚本，住证据目录，**不进 tools/**）、`trial_start.py`；
  - `trial_A_default_batch.log` / `trial_B_batch1.log` / `trial_C_ubatch1.log`（批宽试起证据）。
- 修改：无。`app/`、`tests/`、`tools/`、`static/` 零改动。
- 禁改区自查：
  - `LICENSE` / `AGENTS.md` 铁律一二：未触碰。
  - `app/core/question_contract.py`（450 行）：未触碰。
  - `app/core/content/latex_style_dict.py`（冻结 506 条）：未触碰。
  - `engines/`：只读运行既有 `engines/vlm/llama-bin/llama-server.exe` 与 intern 权重，零写文件；
    `engines/vlm/service.log` 未写（本卡日志只落证据目录）。
  - `data/`：零写；`JZO_DATA_DIR` 指向证据目录 `data/`。
  - `test_papers/`：零写；插件仓：零改；出网：零。

## 【包结构自检】

本次不涉及插件（纯证据卡，插件仓零改）。

## 【三查结果】

本卡零前端/插件代码，三项不适用；插件仓零改，不存在插件侧 `fetch(` / `parent.document` /
`localStorage` 新增命中，也不新增请求 id。

## 【测试与探针】

单测：本卡零源码改动，按 `docs/AGENTS.md` §7「只跑改动沾到的测试模块＋快门禁」口径，
不跑单测；快门禁：

```
bash scripts/check-quick-gate.sh
→ PASS（6/6，详见下方实测行）
```

真机探针：`.system_generated/vulkan-cpu-ev/20261121-140847-cpu/run_cpu_probe.py`（本卡私有 CPU 实例），
判据 **5/5 passed**，产物路径同上。逐步实测：

1. **侦查**：`engines/vlm/llama-bin/llama-server.exe` 存在；`--help` 实查参数名为
   `-ngl/--gpu-layers`、`-ub/--ubatch-size`、`-b/--batch-size`、`-c/--ctx-size`、`--api-key`；
   `vlm_setup.model_paths("intern")` 只读拿到
   `InternVL3-2B.Q4_K_M.gguf`（1065.0 MB）＋`InternVL3-2B.mmproj-f16.gguf`（599.1 MB）。
2. **启动前快照**：`tasklist` 枚举 `llama-server.exe` → `before_pids=[]`（当时系统内无
   llama-server 在跑，65496 暖驻留实例本轮未启动；未碰任何既有实例）。端口 47891 空闲。
3. **本卡私有 CPU 实例**：`-ngl 0 --no-mmproj-offload --ubatch-size 1 --ctx-size 8192 --jinja`，
   PID 16004，**2.54 秒就绪**（/health 200），日志 `cpu_server.log` 只见
   `n_threads = 4`（CPU 线程池），无 GPU/Vulkan/offload 行。
4. **小图基线** 448×448：HTTP 200，**45.36 秒**，
   `prompt_tokens=578 / completion_tokens=124 / total_tokens=702`；
   日志：prompt eval 38463 ms（15.03 t/s），eval 6862 ms（17.92 t/s）。实例本身正常。
5. **大图正题** 1848×1920：HTTP 200，**310.65 秒**（未超时；单次封顶当时 1570.9 秒，未触顶），
   `prompt_tokens=3650 / completion_tokens=122 / total_tokens=3772`；
   日志：prompt eval 301028 ms（12.13 t/s），eval 9429 ms（12.83 t/s）。
   返回正文前 300 字（原文）：

   ```
   ```json
   {
     "type": "single_choice",
     "stem": "已知 \( f(x) = x^2 + 1 \)，求 \( f(1) = \) ",
     "options": [],
     "answer": "2",
     "solution": "已知 \( f(x) = x^2 + 1 \)，将 \( x = 1 \) 代入得 \( f(1) = 1^2 + 1 = 2 \)。",
     "question_no": "",
     "difficulty": "L2"
   }
   ```
   ```

   内容识别正确（答案 2）；外层 ```json 围栏与 `\(...\)` 记号由既有归一链处理（#MINICPM-NOTATION），
   本卡未改。
6. **finally 收口**：只 `taskkill /PID 16004 /T /F`（rc=0，连带其子进程 15236；其父 3324 是本卡
   探针 python），**端口 47891 复验关闭**（无 LISTENING）；`after_pids=[]`，
   `existing_pids_untouched=true`。总耗时 361.18 秒，预算剩余 1318.82 秒。

判据实测（probe.toml `[verdict.checks]`）：

| 判据 | 结果 |
|---|---|
| `small_ok` | true（200，45.36s） |
| `large_ok_or_timeout` | true（**completed**，200，310.65s） |
| `own_port_closed` | true |
| `existing_pids_untouched` | true（before=[]，after=[]） |
| `no_gpu_used` | true（-ngl 0＋--no-mmproj-offload；日志无 GPU/offload 行） |

**1848×1920 的实际 token 量级**：`usage.prompt_tokens=3650`（其中含 `QUESTION_PROMPT` 正文；
同提示词下 448×448 小图为 578，故大图的视觉部分量级约 3k 级，>RDNA1 大图 hang 的
≈245–400 阈值区间一个数量级）。本卡未单独拆分「文本 token／视觉 token」，不臆造。

前端改动：无。

## 【未决问题与偏离】

- **偏离 1（卡面参数在本 build 直接崩）**：卡面指定的 `--batch-size 1` 实测在本 build
  **模型加载即崩**：`llama-context.cpp:2289 GGML_ASSERT(n_outputs_max <= cparams.n_outputs_max) failed`
  （退出码 3221226505，1.5 秒）。三变体定位：默认批宽 ok（2.6s 就绪）、`--batch-size 1` 崩、
  `--ubatch-size 1` 单独 ok（2.5s 就绪）。故主跑**保留 `--ubatch-size 1`、去掉 `--batch-size 1`**；
  失败与成功的三份日志均留证（`trial_A/B/C_*.log`）。
- **偏离 2（补 `--no-mmproj-offload`）**：该 build `--help` 明示 `--mmproj-offload` **默认 enabled**。
  只给 `-ngl 0` 会把视觉编码器仍放上 Vulkan，与卡面判据 `no_gpu_used` 冲突，也有触发 RDNA1
  大图路径的风险。故显式加 `--no-mmproj-offload`，保证视觉编码也在 CPU。
- **观察（未验证、未改动，交枢纽判断）**：生产 CPU 慢兜底分支
  `vlm_service.start()`（`app/core/ingest/recognize/vlm_service.py` 起服参数处）只给 `-ngl 0`，
  **未加** `--no-mmproj-offload`；按本 build 的默认值，CPU 兜底时视觉编码器可能仍被放上 Vulkan。
  本卡按红线未去实测这条 GPU 路径（禁复现大图 hang），仅据 `--help` 默认值登记，不下结论。
- **解释性口径**：卡面 `--ubatch-size 1` 是物理批宽下限，本卡照留；它比生产 CPU 兜底的默认批宽
  （2048/512）更保守，因此 **310.65 秒是偏上限侧的保守值**，生产默认批宽下的 CPU 耗时未实测。
- **时间口径**：卡面大图单次封顶 1800s；因总时长 45 分钟约束，实际单次封顶按剩余预算取
  1570.9 秒，**未触顶**（实际 310.65 秒）。
- **未验证**：minicpm 座（卡面明示不测）；GPU 大图 hang（禁复现，结论沿用上游 #28808 未修）；
  生产默认批宽下的 CPU 耗时；全量回归（零源码改动，按口径不必）。
- **收口**：本卡只补 CPU 大图「能完成＋耗时/ token 量级」证据，不改生产默认（默认仍 `-ngl 999`；
  GPU 大图 hang 结论不变）；一笔本地提交，禁 push，等中央枢纽验收。
