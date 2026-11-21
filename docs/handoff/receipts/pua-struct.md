# 机械证据回传单 · #PUA-STRUCT（私有区字符结构层解码）

【回执编号】 #PUA-STRUCT
【回执时间】 2026-11-21 13:06:20+08:00
【实际耗时】 未精确计时（跨上下文续跑，仅记完成时刻）
【执行结果】 成功（部分设计取舍与台账偏差主动披露，见【未决问题与偏离】）

军令：把 #PUA-KINGSOFT 交下的结构件欠账做成独立纯函数层——镜像括号按文本
矩阵判向、帽子/上划线绑下方基字符、PMExtra 箭头扩族、跨行括号拆件先侦查再决定。
每一码必须有去向：解码或书面说明为何留。红线：冻结字典 506 行与契约零触、
data/ 零写、test_papers 只读、出网零、无 lookbehind、文件 ≤450 行、一笔本地
提交、禁 push、不 stage `tools/onnx_probe.py`。

## 【改动清单】

底座仓 `E:\jiuzhang\jiuzhang-operator`（插件仓零改）：

- 新增：`app/core/content/pua_structure.py` ×1（171 行）——结构层单一入口：
  `ENABLE_PUA_STRUCTURE` 一处开关；`mirror_target()`/`decode_mirrors()` 读
  `FPDFText_GetMatrix` 的 a 分量判左右互镜；`bind_accents()` 复用
  `pua_symbols._base_run` 把帽子/上划线绑到基字符 run；`DEFERRED_CODES` 逐族
  登记跨行括号拆件。
- 修改：`app/core/content/pua_symbols.py`（360→389 行）——
  :27 延迟导入结构层；:207-210 新增 PMExtra 箭头头/杆码位；:233-242
  `_arrow_family()` 加 PMExtra 分支（mt-extra/kingsoftextra 分支逐字不变）；
  :245-256 新增 `_arrow_heads()`/`_arrow_shafts()`，仅在结构层开关打开时认
  PM 码；:274 `page_chars()` 出口接 `decode_mirrors()`；:287-297 锚点/箭杆
  判定改用上述二函数；:328-330 零宽空格消费覆盖 PM 码；:339 箭头循环末尾接
  `bind_accents()`；:343-357 `_base_run()` 加 `look_ahead=False` 参数，仅帽子
  走双向，箭头保持只向前，原有几何常量零改。
- 新增：`tests/test_pua_structure.py` ×1（201 行，19 例）——镜像正/反/未知
  矩阵、括号拆件不映射、帽子正/反向绑定、无底座保留、上划线分母守卫、
  远上方正文不误判、多字上划线、PM 单/双字箭头、开关回退、暂缓码保留。
- 新增：`tools/pua_struct_probe.py` ×1（173 行）——四目标卷 before/after
  residual ＋三无码卷 ON/OFF 行文本不变量；`JZO_DATA_DIR` 隔离到证据目录。
- 删除：无。
- 禁改区自查：`latex_style_dict.py`（冻结 506 行）与 `question_contract.py`
  均未进入 `git status`；`data/` 零写（探针数据目录
  `.system_generated/pua-struct-fix/data`）；`test_papers` 只读；无出网；
  无正则 lookbehind；`tools/onnx_probe.py` 仍 untracked 未 stage；
  `.system_generated/` 证据留盘不入提交；净室——代码当次手写。

## 【包结构自检】

本次不涉及插件。

## 【三查结果】

本卡无插件侧改动，三查不适用；快门禁内置全插件面三查随 6 项 PASS。

## 【测试与探针】（全部当次实测，解释器 `.venv/Scripts/python.exe`）

- 单测（逐模块点名，无 pytest/discover）：
  - `tests.test_pua_structure` → **Ran 19 tests, OK**
  - `tests.test_pua_symbols` → **Ran 27 tests, OK**（旧 14 例判据未改）
  - `tests.test_vector_arrow` → **Ran 15 tests, OK**（箭头既有几何零回归）
  - `tests.test_page_render` → **Ran 64 tests, OK (skipped=4 既有环境项)**
  - `tests.test_ingest_scan` → **Ran 14 tests, OK**
  - `tests.test_scan_text` → **Ran 12 tests, OK**
- 真卷探针 `tools/pua_struct_probe.py` → **33/33 PASS**
  （走生产出口 `regions._pdf_text_lines`，ON=默认，OFF=开关置 False）：
  - I1 残量 **59→46**：F0D9×13 全绑成 `$\hat{...}$`；46 件花括号拆件按计划暂缓。
  - A2 残量 **163→163**：16 码跨行括号拆件全部暂缓；ON/OFF 行文本逐字相同。
  - A3 残量 **80→9**：F026×7＋F0DC×1 上划线、F027×3 帽子、F0CB×12/
    F0E4×30/F0EE×18 镜像括号全部消费；余 9 件拆件。
  - I2 残量 **51→9**：F026×1 上划线、F029×5/F097×4/F099×4 箭头全部消费、
    F0E4×2/F0EE×26 镜像括号消费；余 9 件拆件。
  - 不变量：A2 897 行、I3 141 行、C3 112 行，ON/OFF 逐字相同（F0EE 在
    I1/A2 是暂缓拆件、在 A3/I2 才是 PMExtra 完整括号，探针已按卷分表）。
  - 证据：
    `E:\jiuzhang\jiuzhang-operator\.system_generated\pua-struct-fix\run1\probe.toml`
    ＋ `I1/A2/A3/I2_lines_{before,after}.txt`。
- 600dpi 取证（只读真卷，600dpi 字形＋上下 8pt 上下文；绑定项窄图按
  「重音∪底座」合框）：
  - `E:\jiuzhang\jiuzhang-operator\.system_generated\pua-struct-fix\evidence\evidence.toml`
    ＋ 45 张 `montage_<卷>_<族>_U+XXXX.png`；逐实例记录 code/family/box/
    matrix_a/state/detail。
  - 目检：I1 帽子 13/13 压在 b/a/y 上；A3 F026 7/7 压 t/y，F0DC 压 t²；
    I2 F026 压共轭 z；PM 箭头压 AD/AB/AO；F0CB a>0=`(`/a<0=`)`、
    F0E4 a>0=`{`/a<0=`}`、F0EE a>0=`(`/a<0=`)`；I1/A2/PM 拆件均见
    “部件与正文被换行隔开”的实样。
- 快门禁：`bash scripts/check-quick-gate.sh` → **PASS（6 项全过）**；
  22 份 451–550 行体积 WARN 为存量排队项，非本卡引入；本卡四文件
  171/389/201/173 行。
- `git status` 自查：仅 `pua_symbols.py` 修改＋三个新文件＋回单/业务记录；
  `tools/onnx_probe.py` 未 stage；无 `data/` 内容。

### 逐码去向表

| 卷 | 族 | 码位 | 次数 | 几何身份 | 处置 |
|---|---|---:|---:|---|---|
| I1 | SymbolMT | F0D9 | 13 | 帽形浮于字母上方 | 绑 `$\hat{a/b/y}$` |
| I1 | SymbolMT | F0EC/F0ED/F0EE/F0EF | 14/14/14/4 | 花括号上下拆件 | 暂缓，原样保留 |
| A2 | KingsoftSign | F0E6/F0E7/F0E8 | 15/15/15 | 大括号拆件 | 暂缓，原样保留 |
| A2 | KingsoftSign | F0E9/F0EA/F0EB | 7/5/7 | 大括号拆件 | 暂缓，原样保留 |
| A2 | KingsoftSign | F0EC/F0ED/F0EE | 7/7/7 | 大括号拆件 | 暂缓，原样保留 |
| A2 | KingsoftSign | F0EF/F0F6/F0F7 | 14/15/15 | 大括号拆件 | 暂缓，原样保留 |
| A2 | KingsoftSign | F0F8/F0F9/F0FA/F0FB | 15/7/5/7 | 大括号拆件 | 暂缓，原样保留 |
| A3 | PMExtra | F026 | 7 | 字母上方横杆（非分数线） | 绑 `$\overline{t/y}$` |
| A3 | PMExtra | F0DC | 1 | t² 上方横杆 | 绑 `$\overline{t2}$`（见偏离） |
| A3 | PMExtra | F027 | 3 | 帽形 | 绑 `$\hat{y/b}$` |
| A3 | PMExtra | F0CB | 12 | 同码圆括号互镜 | a>0→`(`、a<0→`)` |
| A3 | PMExtra | F0E4 | 30 | 同码花括号互镜 | a>0→`{`、a<0→`}` |
| A3 | PMExtra | F0EE | 18 | 同码圆括号互镜 | a>0→`(`、a<0→`)` |
| A3 | PMExtra | F0E0/F0E1/F0E2 | 1/1/1 | 花括号拆件 | 暂缓，原样保留 |
| A3 | PMExtra | F0E8/F0E9/F0EA | 2/2/2 | 方括号拆件（可读镜像方向） | 暂缓，不拼单字 |
| I2 | PMExtra | F026 | 1 | 共轭 z 上方横杆 | 绑 `$\overline{z}$` |
| I2 | PMExtra | F029 | 5 | 整支单字母箭头 | 绑 `$\vec{a}$` |
| I2 | PMExtra | F097 | 4 | 双字母箭头头 | 绑 `$\overrightarrow{AD/AB/AO}$` |
| I2 | PMExtra | F099 | 4 | 双字母箭头杆 | 被箭头吸收 |
| I2 | PMExtra | F0E4 | 2 | 同码花括号互镜 | a>0→`{`、a<0→`}` |
| I2 | PMExtra | F0EE | 26 | 同码圆括号互镜 | a>0→`(`、a<0→`)` |
| I2 | PMExtra | F0E0/F0E1/F0E2 | 1/1/1 | 花括号拆件 | 暂缓，原样保留 |
| I2 | PMExtra | F0E8/F0E9/F0EA | 2/2/2 | 方括号拆件（可读镜像方向） | 暂缓，不拼单字 |

## 【未决问题与偏离】

- **台账偏差（镜像码次数）**：军令写「镜像六码 ×79」，当次四卷扫描实际六码
  共 **100 次**（A3 66＋I2 34），其中完整括号 88 次（F0CB 12＋F0E4 32＋
  F0EE 44）、F0E8/E9/EA 拆件 12 次。79 无法从当前四卷复现；按实测 100 记账，
  完整括号全部按矩阵解向，拆件暂缓。
- **F026/F0DC 分类偏离**：军令列为「分数线」，600dpi 几何显示横杆紧压字母
  上方、正上方 6pt 内无分子，全部 9 次是 overline 而非 fraction。按几何
  绑 `$\overline{...}$`；未实现 `\frac`，因为无实样支持。
- **F0DC 的 t² 口径**：唯一实例横杆同时压住 t 与其上标 2，基字符 run 是
  `t2`，输出 `$\overline{t2}$` 是字面并排包裹，未重建上标语义；若后续要
  `\overline{t^{2}}` 需另开上标识别卡。
- **帽子入流方向**：I1 实测帽子锚点有时先于基字符入流（最远 +31 个下标、
  中间夹换行），故 `_base_run` 加 `look_ahead` 仅给结构层用；箭头仍只向前，
  既有 `test_vector_arrow` 15 例全绿证明未改箭头行为。
- **跨行拆件暂缓**：I1 46＋A2 163＋PM 18＝227 件。文本流里拆件被换行和正文
  隔开（见 600dpi 拼版），行式出口无法可靠圈定括号内容；按「宁可保留不猜」
  不拼，留待专门的结构组装卡。
- **开关与下架**：`ENABLE_PUA_STRUCTURE=False` 即恢复旧行为（不读矩阵、不绑
  重音、不认 PM 箭头）；整块下架＝删 `pua_structure.py` 并还原
  `page_chars()`/`bind_vector_arrows()` 两处接线。无其他散点。
- **未验证**：无前端改动，未走浏览器真人路径；本卡验收出口是文本行。
- **提交口径**：一笔本地提交（瞬态身份 MT-Blaze），基线 `fa1d103`（ahead 6）
  → ahead 7；**push 未执行**，等中央枢纽验收。
