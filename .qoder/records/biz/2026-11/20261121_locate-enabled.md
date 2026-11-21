# 业务记录 · 启用态【定位原卷页】真点复验（#20 LOCATE-ENABLED）

【状态】 已交付（零源码改动；底座一笔本地提交只含回单与业务记录，push hold）
【发起日期】 2026-11-21
【需求名】 locate-enabled
【交付版本】 底座版本号未升（纯真机证据卡）

## [REQ] 2026-11-21

用 Playwright 真浏览器、隔离数据目录，走用户路径证明批次卡失败清单里的
【定位原卷页】两种状态：
A) 有页图（第 2 页失败、page_count≥1）→ 按钮启用，真点后进入三栏审核，
左栏 `data-page-index="1"` 的第 2 页落在视口内并挂 `is-fail-located` 描边，
页图 URI 就是生产接口给的第 2 页；
B) 无页图（page_count=0）→ 同一位置按钮禁用（disabled/aria-disabled/title），
强点不发事件、不误开批次、仍在批次列表。
红线：零源码改动首选；禁碰冻结字典/契约/engines/data/test_papers/LICENSE；
不碰用户 data/、不碰 65496、不出网；只杀本卡 uvicorn PID；不 push。

## [IMPL] 2026-11-21

- 零源码改动、插件仓零改。证据脚本住
  `.system_generated/locate-enabled/20261121-180535/probe_locate_enabled.py`
  （未进 `tools/`）。
- 隔离：`JZO_DATA_DIR=<tag>/data`、`JZO_PLUGINS_DIR=<tag>/plugins`（复制
  editor + bank-engine）、自选空闲端口起 uvicorn、`JZO_LOCAL_TOKEN` 写令牌、
  `JZO_RESTART_DISABLED=1`、`JZO_POOL_ADMIT_DISABLED=1`。
- 造数据全走生产代码路径（不手写 SQL）：`bank_batches.create_batch` →
  `set_batch_pages`（两页 900×1272 真 PNG + regions）→ `set_batch_route`
  （failures page_no=2 / page_no=1）；另造 900×2600 超长卷批次作补滚诊断。
- 批次号与 page_count 一律起服后从 `GET /api/pending/batches` 按 source_name 回读，
  并核对页图经 `/static/pending/` 托管可直取 PNG。

## [VERIFY] 2026-11-21

- 真机探针 **PASS 31/31**：
  - A：按钮 `disabled=false`、无 aria-disabled、aria-label 点名第 2 页；
    真点后 `data-mode=review`，cell2 `is-fail-located`、outline 3px solid
    rgb(178,122,48)、locatedCount=1；img src 与生产接口第 2 页 URI 逐字相同、
    natural 900×1272；cell2 top=270/bottom=529、视口 660、page1Bottom=270，
    整格完整在视口且紧接第 1 页下方。
  - B：`disabled=true`、`aria-disabled=true`、
    `title=这一条没有对应的原卷页`；`el.click()` 强点后仍 `data-mode=list`、
    三栏隐藏、B 卡片仍在，写请求 0 新增、pageerror 0 新增。
  - 全局：pageerror 0、HTTP ≥400 响应 0；只 taskkill 本卡 PID，端口 8608 已关闭。
- 快门禁 PASS（6 项全过）；审计 ERROR 0 · WARN 35 · INFO 3；
  体积预警 22 份（现状抄回单）。
- 偏离：卡面「滚动位置下移」判据在默认 20% 左栏 + A4 双页几何下不可满足
  （两页全容得下，scrollTop=0 合法），替换为「整格完整在视口 + 紧接第 1 页下方」。
- 欠账：超长卷（900×2600）首开定位不补滚——页图解前 `scrollIntoView` 无处可滚，
  1.5s 后 scrollTop 仍 0、第 2 页只有顶部露在视口下沿。建议另卡修
  （img 固有尺寸或 load 后再对齐），本卡按零源码改动口径只记欠账。
- 回单：`docs/handoff/receipts/locate-enabled.md`。push hold，待中央枢纽验收。
