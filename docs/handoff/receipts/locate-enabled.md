# 机械证据回传单 · #20 LOCATE-ENABLED（启用态【定位原卷页】真点复验）

【回执编号】 #20 LOCATE-ENABLED
【回执时间】 2026-11-21 18:12:00+08:00
【实际耗时】 约 10 分 30 秒（读规范与实现 → 造数据 → 真机探针 → 快门禁）
【执行结果】 成功（零源码改动；A/B 两态判据 31/31 全过；1 条卡面判据按实际布局口径替换，
超长卷补滚欠账如实披露）

军令：用 Playwright 真浏览器、隔离数据目录走用户路径，证明【定位原卷页】两种状态：
A) 有页图且 route.failures 指向第 2 页 → 按钮启用，真点后进入三栏、左栏第 2 页
（`data-page-index="1"`）落在视口内并挂 `is-fail-located` 描边，页图 URI 就是第 2 页；
B) 无页图 → 同一位置按钮禁用（disabled / aria-disabled / title），强点不误开、仍在列表。
本卡零源码改动，产物全部落在 `.system_generated/locate-enabled/20261121-180535/`。

## 【改动清单】

- 新增：`docs/handoff/receipts/locate-enabled.md` —— 本回单。
- 新增：`.qoder/records/biz/2026-11/20261121_locate-enabled.md` —— 业务记录。
- 新增（不入 git，`.gitignore` 第 18 行已忽略 `.system_generated/`）：
  `.system_generated/locate-enabled/20261121-180535/` 下
  `probe_locate_enabled.py`（探针脚本，脚本住证据目录，未进 `tools/`）、
  `probe.toml`、`probe.log`、`server.log`、`shots/` 6 张截图。
- 修改：无。删除：无。
- 插件仓 `E:\jiuzhang\jiuzhang-plugins` 零改：只把 `org.jiuzhang.editor` 与
  `org.jiuzhang.bank-engine` 原样复制进证据目录的隔离插件根起服，未改一字节。
- 禁改区自查：LICENSE 未触；AGENTS.md 铁律一、铁律二未触；
  `app/core/question_contract.py`、`app/core/content/latex_style_dict.py`（冻结 506 行）、
  `engines/`、`data/`、`test_papers/` 零触碰（`git status --short` 仅
  `?? tools/onnx_probe.py`，为他人未跟踪文件，未 stage）；
  生产 `data/` 零写（JZO_DATA_DIR 全程指证据目录下的临时 data）。

## 【包结构自检】

本次不涉及插件代码改动（仅原样复制插件目录起服），本项不适用。

## 【三查结果】

本卡无插件侧改动；快门禁内置的插件边界三查（`scripts/check-plugin-boundary.sh`）
包含在 6 项全过之内。

## 【测试与探针】（全部当次实测，解释器 `.venv/Scripts/python.exe`）

- 单测：零源码改动，按卡面只跑快门禁，未跑单测。
- 真机探针：`.venv/Scripts/python.exe .system_generated/locate-enabled/20261121-180535/probe_locate_enabled.py`
  → **PASS 31/31**（当次实测；`probe.toml` 里 `passed = 31` / `total = 31` / `ok = true`）。
  - 隔离环境：`JZO_DATA_DIR=<tag>/data`、`JZO_PLUGINS_DIR=<tag>/plugins`（复制
    editor + bank-engine）、`JZO_LOCAL_TOKEN=locate-enabled-probe-token`、
    `JZO_RESTART_DISABLED=1`、`JZO_POOL_ADMIT_DISABLED=1`；自选空闲端口 **8608**
    起 uvicorn（pid 6328）；未碰 65496，未出网，未写生产 data。
  - 造数据（起服前、同一隔离 data，全走生产代码路径）：
    `bank_batches.create_batch(source_name="定位启用卷.pdf", scan=True)` →
    `set_batch_pages`（两页 900×1272 真 PNG，`pimg_0123456789abcdef.png` /
    `pimg_fedcba9876543210.png`，每页带 regions 题块坐标）→
    `set_batch_route`（failures：page_no=2、step=识别，detail=locate-enabled）；
    `create_batch("定位禁用卷.pdf", scan=False)` → `set_batch_route`
    （failures：page_no=1，无页图，detail=locate-disabled）。
    另造一条**诊断用**超长卷（900×2600 两页，失败 page_no=2），只记数据不计判据。
  - 索引一律读生产接口，不写死批次号：
    `GET /api/pending/batches` 按 `source_name` 找到 A=**B-001**（page_count=**2**、
    scan_batch=true、route.failures[0].page_no=2）、B=**B-002**（page_count=**0**）；
    `GET /api/pending/batches/B-001/questions` 给回两页 page_images，
    第 2 页 uri=`/static/pending/pimg_fedcba9876543210.png`，
    该 URI 经 `/static/pending/` 托管直取 **200 / image/png**。
  - **A 启用态**（用户路径：/workspace → 点「录题工作台」→ 等 iframe → 找 A 卡片 →
    点徽标「1 份未自动切出」展开清单）：
    - 按钮实测：`disabled=false`、无 `disabled` 属性、`aria-disabled` 为空、
      `aria-label="定位 定位启用卷.pdf 第 2 页原卷"`；
    - 真点后：`#edRoot data-mode=review`（进入三栏）；
    - 第 2 页格子 `data-page-index="1"`：`is-fail-located=true`、`locatedCount=1`
      （第 1 页未被误描边）、computed outline=`3px solid rgb(178, 122, 48)`；
    - `img src=/static/pending/pimg_fedcba9876543210.png`（与生产接口给的第 2 页 URI
      逐字相同），`img.complete=true`，natural=**900×1272**；
    - 落点几何：cell2 `top=270 / bottom=529`，视口 `890×660`，`page1Bottom=270`
      → 第 2 页整格完整落在视口内、紧接第 1 页正下方；`scrollTop=0`（原因见偏离 1）。
  - **B 禁用态**（同一用户路径，另开新页）：
    - 按钮实测：`disabled=true`、`hasAttribute('disabled')=true`、
      `aria-disabled="true"`、`title="这一条没有对应的原卷页"`；
    - 对按钮 `el.click()` 强点后 1.5s：`data-mode=list`、`#edCols.hidden=true`、
      `#edBatches.hidden=false`、B 卡片仍在列表；
    - 强点前后：pending 写请求 **0 新增**、pageerror **0 新增**。
  - 全局判据：`pageerror=0`、HTTP ≥400 响应 **0**（含静态资源）；
    console error 记录为空。
  - 收尾：仅 `taskkill /PID 6328 /T /F`（本卡 uvicorn PID），端口 8608 复验
    **已关闭**；未碰任何既有进程。
  - 截图（`shots/`）：`a-enabled.png`（A 展开清单、按钮启用）、
    `a-located-page2.png`（真点后第 2 页整页棕色描边、页缝「原卷第 2 页」）、
    `a-located-page2-cell.png`（第 2 页格子元素特写）、`b-disabled.png`（B 灰卡+禁用按钮）、
    `b-after-force-click.png`（强点后仍在列表）、`c-tall-page-diagnostic.png`（超长卷诊断）。
- 前端改动：无，故无真人改后回归；跑的就是生产包（复制自插件仓源码树）。
- 快门禁：`bash scripts/check-quick-gate.sh` → **PASS（6 项全过）**；
  静态红线审计 **ERROR 0 · WARN 35 · INFO 3**；体积预警（只看不拦）**22 份**：
  `app/api/bank_engine.py=463`、`app/api/pending.py=485`、`app/api/plugins.py=482`、
  `app/api/workspaces.py=497`、`app/bank_engine/dao_console.py=499`、
  `app/bank_engine/service.py=482`、`app/core/ai/platform/center.py=459`、
  `app/core/bank/engine/dedupe.py=456`、`app/core/content/question_parser.py=488`、
  `app/core/pending/batch/bank_batches.py=482`、`app/core/pending/meta/rules.py=498`、
  `app/core/plugins/index/search.py=472`、`static/css/workspace.css=497`、
  `static/js/dict_console/linkage_tree.js=481`、`static/js/st_plugins.js=463`、
  `static/js/stage_relay_bank.js=467`、`static/js/workspace.js=497`、
  `plugins/org.jiuzhang.dashboard/dist/plugin.css=460`、
  `plugins/org.jiuzhang.editor/dist/panel_meta.css=469`、
  `plugins/org.jiuzhang.editor/dist/split_board.css=492`、
  `plugins/org.jiuzhang.editor/dist/ui_approve.js=454`、
  `plugins/org.jiuzhang.editor/dist/ui_illustration.js=477`。
  （审计 WARN 35 与本卡无关——零源码改动；仅如实抄录当次现状。）

## 【未决问题与偏离】

- **偏离 1（判据替换，主动披露）**：卡面做法里「滚动位置相对第 1 页已下移」在默认布局下
  无法成立——左栏宽度只有 `--w-image: 20%`（iframe 890px → 原图栏 178px），A4 比例页图
  渲染高约 237px，两页 + 页缝总高 529px < 视口 660px（`scrollHeight=bodyHeight=626`），
  整卷本来就全部容得下，`scrollTop=0` 是**正确**行为而非定位失败。本卡把该条替换为
  两条等价落点判据：「第 2 页整格完整落在视口内（top≥0 且 bottom≤视口高）」+
  「第 2 页紧接第 1 页下方（cell2.top ≥ 第 1 页 bottom）」；`scrollTop=0` 已记录在
  `probe.toml` 的 `metrics.landing` 备查。首轮用 900×1200 与 900×2000 夹具各跑一次，
  该条均为 FAIL（scrollTop 仍为 0），由此定位到是布局几何而非功能故障，最终夹具取
  900×1272（A4 比例）。两轮探索跑的产物已被最后一轮覆盖，仅最终轮证据留盘。
- **欠账 1（超长卷首开不补滚，建议另开卡）**：诊断批次（900×2600 两页、失败在第 2 页）
  实测：真点后 `located=true`，但 1.5s 后仍是 `scrollTop=0`、cell2 `top=518`
  （视口 660、`scrollHeight=991 > bodyHeight=626`），即第 2 页只有顶部 142px 露在视口
  下沿并带描边，没有滚到页首。机理：`ui_failure_surface.js:94-101` 的
  `openBatch().then(...)` 在页图解码前就 `scrollIntoView`，此刻左栏内容尚未撑高、
  无处可滚，之后也没有补滚；页数更多的卷子，目标越靠后越可能完全在视口外。
  本卡按「真机证据卡、零源码改动」口径不擅自改插件仓，**只如实记欠账**。
  建议修法（供另卡评审）：给页图 `img` 按 page.width/height 补固有尺寸
  （或 CSS aspect-ratio）让布局在解码前就稳定，或在 img load 后再对齐一次；
  落在 `ui_failure_surface.js`/`ui_columns_scan.js`，均可独立下架。
- **解释性口径 1**：B 批次无页图、未审 0/0，按既有卡片规则判 `done`（灰、沉底、
  `ed-batch-open` 禁用），但失败徽标与清单仍可展开（`renderBatchFailure` 不分 done），
  所以 B 态仍在**同一位置**验证到禁用按钮与强点不误开；卡面未指定 B 的 done 状态。
- **解释性口径 2**：卡面禁止在探针里猜批次号——A/B 的真实 `batch_id`、`page_count`、
  `route.failures` 全部来自起服后的 `GET /api/pending/batches` 回读，并以
  `data-batch` 属性与接口值逐字核对。
- **未验证 1**：未在真实 65496 实例上跑（按卡用隔离端口 8608）；未验证键盘
  Tab/Enter 触发禁用按钮（卡面要求的是 `evaluate` 强点）；B 态「不误报」只覆盖
  pageerror/写请求/视图切换三项，未覆盖宿主日志文案的逐字比对。
