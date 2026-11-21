# 业务记录 · 文字直取层向量箭头几何绑定映射（#VECTOR-ARROW-01）

【状态】 已交付（底座一笔本地提交，push hold 待中央枢纽收口）
【发起日期】 2026-11-21
【需求名】 vector-arrow-01
【交付版本】 底座版本号未升（纯文字直取清洗层修复，回单与代码同笔提交）

## [REQ] 2026-11-21

背景：MathType/WPS 卷子的向量箭头是重音字形 U+F072，画在基字母上方、字符流里
排在基字母甚至整行换行之后，查表层故意保留（pua_symbols F072=None），主公实测
I3/I1/A2 三卷向量处乱码。几何证据采信侦查卡（600dpi 目检＋charbox：重音在基字母
正上方纵缝 ~1.2–3.9pt；Kingsoft 箭头=3 段 F075 箭杆＋1 个 F072 箭头横跨两字母）。
验收：I3 p1 出 $\vec{a}$/$\vec{b}$、A2 p3 出 $\overrightarrow{AC}$/$\overrightarrow{AD}$、
I1 p1 箭头处零 F072；目标页零 F072/F075 残留；刀 A 已映射符号逐字不变；合成单测＋
定向复跑＋快门禁绿。红线：净室只动本卡面、冻结字典与契约零触、data/ 零写、禁 push。

## [IMPL] 2026-11-21

- `app/core/content/pua_symbols.py`（116→286 行）：新增整块几何绑定层——
  `page_chars` 整页采集、`bind_vector_arrows` 纯函数（F072 锚点→同 y 带向左吸收
  F075 箭杆→正下方连续 ASCII 字母数字 run→单字符 `$\vec{x}$`／多字符
  `$\overrightarrow{XY}$`，绑不上原样保留）、`ArrowRun` dataclass、`_arrow_family`
  另设识别认 mt-extra/kingsoftextra（**不动 font_family 查表族门控**，既有 14 例
  契约原样全绿）。F072 表项仍 None，注释改述交几何层。
- `app/core/ingest/render/regions.py`:124-137（423→425 行）：薄消费层，循环前拿
  绑定表、run 起点吐包装文本＋并集 box、skip 下标跳过；charbox 异常/有限性检查
  移入 page_chars，其余逐字符逻辑零改。
- 新增 `tests/test_vector_arrow.py` 15 例（独立模块）；`tools/vector_arrow_probe.py`
  只读真卷探针（隔离 JZO_DATA_DIR，含「patch 回空绑定＝旧行为」全卷逐字 diff）。
- 施工期修一处真 bug：箭杆吸收条件依赖迭代顺序漏吸压在箭头底下的最右段，改为
  搭接判据（段左缘 ≤ 跨度右缘）与顺序无关。
- 使用 skill 口径：sync-biz-record（本记录）；测试按 run-regression 定向逐模块＋快门禁。

## [VERIFY] 2026-11-21

- 单测五模块全绿：test_vector_arrow 15/15、test_pua_symbols 14/14（未改）、
  test_page_render 64 OK(skipped=4 既有)、test_ingest_scan 14/14、test_ingest_triage 21/21。
- 探针 run2 14/14 PASS：三目标页判据全中、零 F072/F075 残留；全卷普查箭头
  I3 5/5、A2 47/47、I1 4/4 绑，箭杆残留 0；三卷 26 页新旧非空白字符逐字相同
  （刀 A 不变量）；包装文本穿过 clean_for_write 逐字不变且幂等。
  证据：`.system_generated/vector-arrow-fix/run2/probe.toml`＋三页行文本 dump。
- 快门禁 PASS（6 项全过）；四文件 286/425/239/157 行均在红线内。
- 偏离披露（详见回单）：I1 实测双字母 CO/OD 带箭杆（卡说单字母）；紧邻空格只吞
  零宽排版空格（A2 p8/p9 标点旁空白随之变，非空白字符不变）；基字符只认 ASCII
  字母数字；\overrightarrow 走清洗器 unknown 清单但正文保留。
- 回单：`docs/handoff/receipts/vector-arrow-01.md`。push hold，待中央枢纽独立复跑。