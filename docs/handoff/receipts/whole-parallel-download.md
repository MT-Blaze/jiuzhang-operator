# 回传单 · 整卷发云与切题并行 + 结果包下载收口（#WHOLE-PARALLEL / #RESULT-DOWNLOAD）

【回执编号】 #WHOLE-PARALLEL-DOWNLOAD-01
【回执时间】 2026-12-01
【执行结果】 代码落盘完毕，A、B 两段均按卡面口径接完端到端接线；**本次不跑测试**，
　　　　　　按卡片只做 `py_compile` 与 `git diff --check`（双双 rc=0）。
　　　　　　未 commit、未 push、未升版本、未打 zip、未重启宿主、未烧云端。

【基线】 plugins `8b6479e`，operator `8c430d6`，均在工作区改动、零提交。

## 【改动清单与行数】

插件仓 jiuzhang-plugins（`src/org.jiuzhang.editor/backend/ingest/`）：

| 文件 | 行数（改前→改后） | 状态 |
|---|---|---|
| `recognize/whole_prefetch.py` | 新增 203 行 | 正常（新增文件 ≤550） |
| `recognize/mineru_download.py` | 新增 337 行 | 正常（新增文件 ≤550） |
| `recognize/mineru_whole.py` | 353 → 450 | 正常（≤450 顶格，未越线） |
| `recognize/mineru_extract.py` | 394 → 379 | 正常（下载段迁出后变短） |
| `recognize/mineru.py` | 174 → 191 | 正常 |
| `recognize/router.py` | 215 → 234 | 正常 |
| `ingest/service.py` | 461 → 486 | **警报带（451–550）登记，未修** |
| `ingest/route.py` | 491 → 530 | **警报带（451–550）登记，未修** |

`git diff --stat`（插件仓，仅已跟踪文件；两个新增文件未计入）：

```
 .../backend/ingest/recognize/mineru.py             |  23 ++-
 .../backend/ingest/recognize/mineru_extract.py     |  63 +++-----
 .../backend/ingest/recognize/mineru_whole.py       | 177 ++++++++++++++++-----
 .../backend/ingest/recognize/router.py             |  21 ++-
 src/org.jiuzhang.editor/backend/ingest/route.py    |  49 +++++-
 src/org.jiuzhang.editor/backend/ingest/service.py  |  61 ++++---
 6 files changed, 288 insertions(+), 106 deletions(-)
```

底座仓 jiuzhang-operator：仅新增本回传单，无代码、无测试改动。

禁改区自查：`model_prefs.toml`、`models/`、`tools/onnx_probe.py`、`.system_generated/`、
`__pycache__/` 未 stage、未改（`git status` 里它们只是未跟踪项）；生产库
`data/pending.db` 未读未写；未碰 `plugin.toml`/`plugins.json`/版本文本。

## 【A · 整卷发云与切题并行】

1. **并行点**：`service.run_ingest_jobs` 的扫描卷分支在 `set_batch_pages` 之后、本地切题之前
   调 `whole_prefetch.start(...)`；紧接着 `await whole_prefetch.split_with_cloud(...)` 把
   `auto_split_pages` 整个塞进 `asyncio.to_thread`，事件循环每 0.1 s 泵一次云端阶段事件。
   没有「`create_task` 发云 + 同步切题」那种写法。
2. **只发一次**：句柄存在 `whole_prefetch._ACTIVE[batch_id]`，`take()` 出队即销；
   `mineru.run` 先 `take()` 再交 `mineru_whole.try_whole(prefetched=...)`，预取命中就
   **只等结果、绝不二次上传**（`send()` 只被预取线程或正式派发二选一调用）。
   `service` 的 `finally: whole_prefetch.discard(batch_id)` 兜底作废；同批次重跑时
   `start()` 会把上一轮没人结算的句柄 `cancel()`，不并发发两份。
3. **座位只有一处解析**：新增 `router.whole_binding(engine)`——显式 MinerU，或自动档
   默认整题座就是 MinerU 且 `state=ready/enabled`，才返回 `ai_center.find_mineru()`；
   预取（`whole_prefetch.start`）与正式派发（`_fill_single` 的 `steps == ("mineru",)` 分支）
   都问它。自动档判定条件与 `_auto_image` 的座门禁逐字同源。
4. **最终不走整卷就作废**：`mineru.run` 的 `binding is None` 分支 `prefetched.cancel()`；
   `service` 的 `finally` 再 `discard`。作废后无人消费结果，发送线程收尾也不写 route。
5. **完成旗标**：`route["done"]` 仍由 `finish_route`/`fill_scan_batch` 收口写，预取线程与
   切题线程都不写 `done`/`phase`——`route.done` 只有在「云端结算完 + 本地切完」之后才为真。
6. **线程安全**：发送线程的阶段回调只 `queue.put`，事件循环 `drain()` 后经
   `heartbeat_relay` 并账 + `save_route` 落盘；切题线程记的流水落在自己的账本里，回到
   事件循环由新增的 `route.merge_ledger()` 并回主账本（失败按 `file+step` 去重、流水重排
   `seq` 并裁到 `PROGRESS_LIMIT`），谁的 `seq` 都不覆盖谁。
   落盘一律交**整份 route**（`beat`/`save_route` 是整份覆盖写，绝不喂半张快照：
   `fill_scan_batch` 先把阶段补丁并进 route 再回调，`service` 的 0 题块分支同理）。
7. **整卷失败**：仍是 `_run_whole` 那一处——`_record_failure(route, ...)` 记**一条**
   「识别·MinerU（整卷）」失败账，保留本地切图，**不逐题降级**、不自动改走单题批送。
8. **0 题块/无页图**：`route.fill_scan_batch` 的 `if not items:` 分支与 `service` 的
   「没有可自动切出的题块」分支都会 `settle_empty()` 等云端收口，然后
   `_append_failure(..., MISSING_STEP 文案)`/`_record_failure` 记一条提醒（severity=warn 或
   error），**不造假题**，页图一张不删，最后照常 `finish_route` 补完成旗标。
9. **逐题 `extract_batch` 派发口径未动**：申请/上传/轮询/顺序/并发/失败聚合一字未改。

## 【B · 下载阶段可见 + 硬超时】

新文件 `recognize/mineru_download.py`（结果包下载独立出来），`mineru_extract._download_markdown`
改成薄壳委派；`_request` 的通用 API 语义一字未动（申请/上传/轮询仍走它）。

1. **只走 IPv4**：`resolve_ipv4()` 用 `socket.getaddrinfo(host, port, AF_INET, SOCK_STREAM)`
   只取 A 记录；`_IPv4HTTPConnection`/`_IPv4HTTPSConnection` 覆盖 `connect()` 逐 IP 直连。
   TLS 仍 `wrap_socket(sock, server_hostname=原域名)`，Host 头仍是原域名，证书照验，
   不改整机网络、不偷偷回退 IPv6；没有 A 记录就是显性失败
   「结果包 host X 没有 IPv4 地址」。重定向逐跳重新按 IPv4 解析（最多 3 跳）。
   *偏差说明*：卡面建议的 `socket.create_connection(..., family=AF_INET)` 在 CPython
   里没有 `family` 参数，故改为覆盖 `http.client` 连接子类的 `connect()`，语义等价。
2. **总预算 180 秒**：`RESULT_DOWNLOAD_BUDGET = 180.0`，`deadline = began + 180` 贯穿
   **3 次尝试 + 2/5 秒退避 + 连接 + TLS + 读正文 + 解压**，不是「每次 180 秒 × 3」；
   预算不足连重试都不排（detail 里注明「总预算不足，不再重试」）。
3. **20 秒无字节自停**：每次 `read` 前置 `settimeout(min(20, 剩余预算))`，到点由读循环
   自己抛 `ResultPackTimeout`——**不用** `future.result(timeout)` 假杀线程；成功一次后
   字节持续在流可以一直读到预算用完；退避 2 秒、5 秒（`RESULT_RETRY_DELAYS`）。
4. **阶段心跳**：下载中每 20 秒一条 `download/progress` 事件（第几次/共几次、已用秒数、
   已收字节与 Content-Length、总预算 3 分钟）；`download/start`、`download/retry`（带成因
   与「N 秒后重试」）、`unpack/start`、`done` 各留人话流水。事件经
   `mineru_whole.stage_snapshot()` 统一转成 `note` + `recognize_progress`，
   phase 为 `mineru_whole_download` / `mineru_whole_download_2` / `mineru_whole_unpack` /
   `mineru_whole_done`（Word 路同口径，前缀 `word_mineru_`），切题期预取的同一条心跳
   由 `whole_prefetch.snapshot()` 走同一函数，不另立一套文案。
5. **阶段顺序**：`download` → `unpack` → `done`；阶段事件只在「整批 1 份」（整卷/Word/单文件，
   `total == 1`）时上报，逐题批送多份包并行时只留诊断串不报阶段，避免四条线程的
   `stage` 互相覆盖。
6. **失败口径**：保留既有「MinerU 结果包下载/解压失败：…」措辞（另有「MinerU 结果包下载超时：…」
   区分预算/无字节），原始异常文本不吞；整卷路仍是 `_record_failure` 记一条整卷失败账。
7. **每次尝试的诊断**：`结果包 host=<域名，不含签名 query> ip=<远端 IPv4> 连接=<>s TLS=<>s
   Content-Length=<> 已收=<> 最后异常=<类型名>`；请求行只发 `path + 原始签名 query`。

## 【实际执行的检查】

```
cd jiuzhang-plugins/src/org.jiuzhang.editor/backend/ingest
python -m py_compile recognize/mineru_download.py recognize/mineru_extract.py \
  recognize/mineru_whole.py recognize/whole_prefetch.py recognize/router.py \
  recognize/mineru.py route.py service.py
→ 无输出，py_compile rc=0

cd jiuzhang-plugins
git diff --check
→ 无输出，rc=0（无空白/冲突标记）
```

未执行（按卡面明令）：任何 unittest、`scripts/check-quick-gate.sh`、全量回归、
宿主启动（65496）、任何解析/识别/真实 MinerU 调用。**全程零云端**，未读真实 `data/`。

## 【主会话复核 2026-12-01】

- 静态检查复核：8 个改动文件 `py_compile` rc=0；plugins/operator 两仓 `git diff --check` rc=0。
- **修正回传单一处不准确**：第 2 条“同批次重跑时 `start()` 会 cancel，不并发发两份”原不成立——
  `whole_prefetch.start()` 对旧句柄只做 `cancel()` 置位，发送线程不会被中断，同一 batch
  在旧线程未收口前重跑会再发一份真实云任务。
  **已按单飞修复（2026-12-01）**：`recognize/whole_prefetch.py` 的 `start()` 改为在途句柄复用——
  `_ACTIVE` 里的旧句柄只要 `handle.sender.done()` 为假（发送线程还在上传/排队/下载）就原样返回它，
  不新建句柄、不启动第二个线程；只有旧句柄 `done()`（成功或失败）之后才从 `_ACTIVE` 摘除并换新，
  属顺序重跑而非并发双发。取旧句柄的两条分支都 `return` 在 `threading.Thread(...).start()` 之前；
  `_ACTIVE` 的读取/摘除/登记全在 `_LOCK` 内，判定前快筛一次、判定后再复查一次，避免两个调用
  在判断窗口里各建一个；登记与起线程同锁，杜绝“登记了却永远不起线程”的空句柄。
  `cancel()` 语义未动（仍只表示“结果没人要”，不负责停线程），`take`/`discard`/`settle` 未改，
  A/B 其他文件未动。本次修复**仍未跑任何测试**（无 unittest、无门禁），
  **未 commit、未 push**；只做了 `python -m py_compile`（rc=0）与 `git diff --check`（rc=0）。
- **残留边界（未完全封死）**：若上一轮 run 在 `finally` 里 `discard(batch_id)` 时发送线程
  仍在跑，句柄已从 `_ACTIVE` 摘除；下一轮 run 的 `start()` 看不到它，仍可能新建一份云任务，
  与旧线程并行。`api/ingest.py` 的 `_JOB_POOL` 是单工作线程，正常同批任务串行，能降低暴露面，
  但不能保证“旧发送线程绝不越界”。要彻底封死，需要保留“已 discard 但仍在途”的登记，
  或给发送线程加协作取消；这是下一刀，不在本次最小修复内。
- **0 题块行为变了**：`fill_scan_batch` 的 0 题分支与 `service` 的无题块分支都会
  `settle_empty()` 等云端收口，最长按整卷等待口径；不是立刻写完 `done`。如果产品不接受
  空卷等云端，需要另拍板。
- **测试债按代码路径判断**：新下载器绕开 `mineru_extract._request`，`test_mineru_batch`、
  `test_mineru_auto_batch`、`test_mineru_extract` 中把结果包交给假 `_request` 的用例预计会红；
  本次未实测、未修改测试。

## 【三桶】

### 绿（已完成且有据）

- A 的 9 条、B 的 9 条均已在代码里接成端到端：预取→并行切题→`take`→整卷结算→按题号回填
  / 0 题块提醒 / 失败单条账 / 完成旗标；下载器 IPv4-only、180 秒总预算、20 秒无字节自停、
  阶段心跳与诊断串。
- 改动文件全部 `py_compile` 通过；`git diff --check` 干净。
- 单文件行数：两个新文件 203/337 行；`mineru_whole.py` 450 行顶格未越线。

### 未达（本次明确没做到，需要后续动作）

1. **测试欠账（必读，门禁不会自动绿）**：新下载器绕开了 `mineru_extract._request`，
   现有若干用例把结果包也交给假 `_request` 服务，改成真 IPv4 直连后**这些用例会红**：
   - `tests/test_mineru_batch.py`：`_BatchServer`（BASE=`https://mineru.test`）——
     `test_14_stage_events_...`（阶段序列多了 download/unpack 事件）、
     `test_16_stage_callback_error_is_swallowed`、以及任何断言 zip 路 `ok=True` 的用例；
   - `tests/test_mineru_auto_batch.py`：`_Cloud.request` 的 `/zip/` 分支（`test_40`、`test_41` 等）；
   - `tests/test_mineru_extract.py`：`ResultDownloadRetryTest`（直接 patch `_request` 调
     `_download_markdown`）与 `test_13_single_extract_regression_untouched` 的 zip 路。
   **修法（二选一，未实施）**：① 用例改为 `mock.patch.object(mineru_download, "_fetch", ...)`
   或给 `download_markdown(fetch=...)` 塞假包（已预留该注入点）；② 假服务改成真
   `127.0.0.1` HTTP 服务出 zip（`tests/test_ingest_routing.py`、`tests/test_mineru_extract.py`
   里的 localhost 用例即属此类，不受影响）。
   `RESULT_DOWNLOAD_TIMEOUT/ATTEMPTS/RETRY_DELAYS` 三个旧名保留并同源于新模块，只为老引用不断。
2. 未跑门禁 `scripts/check-quick-gate.sh`、未做真机/真云烟测，因此「端到端真的能跑通」
   本次只有静态证据。
3. `service.py`(486) 与 `route.py`(530) 落在 451–550 警报带，本卡按红线只登记不拆。

### 阻塞

无。没有契约冲突、没有与他人重叠区域的覆盖、没有任何云端调用需要叫停。

## 【风险与观察点（交给测试）】

1. **DB 并发**：切题线程会 `save_draft`/`set_batch_pages`（各自 `connect()`），事件循环同时
   `save_route` 落心跳。库是 WAL + `busy_timeout=5000` + `timeout=10`，写冲突会重试不一定失败，
   但**并发写同一批次**是本次新增的时序，建议烟测时盯 `database is locked` 日志。
2. **作废的预取线程不能被杀**：`cancel()` 只表示结果没人要，线程自己跑完（最多 15 分钟等待口径）。
   它不再写 route/库，但会照常占用一次云端额度（已在发云前判过座与页数，属可接受成本）。
3. **0 题块批次会等云端收口**：为了让「完成旗标」在两侧都落定后才写，0 题块的扫描卷会在
   `settle_empty` 处阻塞到云任务结束（原来立刻返回）。若产品不接受这个等待，需要另行拍板。
4. **`mineru_whole.py` 已顶到 450 行**：下一次动这个文件必须先拆模块（阶段文案/回填可分离）。
5. **`extract()` 没有 `on_stage`**：单题 `extract` 只在测试里被调用，生产走 `extract_batch`；
   本次只给它补了 `clock`（预算随注入时钟走），未加阶段回调。

## 【未真调声明】

按卡面：**未跑测试、未写新测试、未 commit、未 push、未升版本、未打 zip、未重启宿主、未烧云端**
（未启动宿主 65496、未调用 MinerU/AI、未解析任何真实卷、未读写真实 `data/`）。
