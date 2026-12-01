#!/usr/bin/env bash
# L0 门禁：插件侧三查 + 依赖方向红线（docs/AGENTS.md 铁律二、机械证据回传单第 3 项）
# 只读，不写任何文件。插件源码在兄弟仓库（JZO_PLUGIN_SOURCE_DIR 或 ../jiuzhang-plugins/src），
# 底座仓库不再存放插件源码；发行包里退回包内 plugins/。
# 插件打包时排除 dev/（tools/build_plugin.py），所以 dev/ 下的调试页允许出现 fetch(，
# 不纳入三查统计。
set -u
cd "$(dirname "$0")/.." || exit 1

PLUGIN_SRC="${JZO_PLUGIN_SOURCE_DIR:-$PWD/../jiuzhang-plugins/src}"
if [ ! -d "$PLUGIN_SRC" ]; then
  PLUGIN_SRC="$PWD/plugins"
fi
if [ ! -d "$PLUGIN_SRC" ]; then
  echo "[FAIL] 找不到插件源码目录：设置 JZO_PLUGIN_SOURCE_DIR 或检出同级 jiuzhang-plugins"
  exit 1
fi

SCOPE_INCLUDES=(--include=*.js --include=*.html --include=*.css --include=*.json --include=*.py)
EXCLUDES=(--exclude-dir=dev --exclude-dir=node_modules --exclude-dir=__pycache__)
PATTERNS=("fetch(" "parent.document" "localStorage")
fail=0

for pattern in "${PATTERNS[@]}"; do
  if [ "$pattern" = "fetch(" ]; then
    # 词边界匹配，避免把 Python 的 _fetch( / WholePrefetch( 误判成浏览器请求。
    hits=$(grep -rnE "${EXCLUDES[@]}" "${SCOPE_INCLUDES[@]}" -- '\bfetch[[:space:]]*\(' "$PLUGIN_SRC" 2>/dev/null)
  else
    hits=$(grep -rnF "${EXCLUDES[@]}" "${SCOPE_INCLUDES[@]}" -- "$pattern" "$PLUGIN_SRC" 2>/dev/null)
  fi
  count=$(printf '%s' "$hits" | grep -c . || true)
  if [ "$count" -ne 0 ]; then
    echo "[FAIL] 插件侧三查命中：$pattern（$count 处，必须为 0）"
    printf '%s\n' "$hits" | head -10
    fail=1
  else
    echo "[PASS] 插件侧三查：$pattern 命中 0"
  fi
done

# backend/ 是契约允许的后端插件代码（本地受信，跑在底座解释器里），但它只能 import
# jzo_plugin_sdk、标准库与三方库；任何 ``import app`` 都等于把插件重新焊回底座。
py_files=$(find "$PLUGIN_SRC" -name '*.py' -not -path '*/dev/*' -not -path '*/backend/*' 2>/dev/null | grep -c . || true)
if [ "$py_files" -ne 0 ]; then
  echo "[FAIL] 插件源码下出现 backend/ 与 dev/ 之外的 Python 文件（$py_files 个），底座与插件之间不允许代码依赖"
  find "$PLUGIN_SRC" -name '*.py' -not -path '*/dev/*' -not -path '*/backend/*' | head -10
  fail=1
else
  echo "[PASS] 插件源码的 Python 只出现在 backend/ 或 dev/"
fi

backend_hits=$(grep -rnE --include='*.py' --exclude-dir=__pycache__ \
  '^[[:space:]]*(from[[:space:]]+app([.[:space:]]|$)|import[[:space:]]+app([.[:space:]]|$))' \
  "$PLUGIN_SRC" 2>/dev/null | grep '/backend/' || true)
backend_count=$(printf '%s' "$backend_hits" | grep -c . || true)
if [ "$backend_count" -ne 0 ]; then
  echo "[FAIL] 插件 backend 出现 import app（$backend_count 处），只能 import jzo_plugin_sdk / 标准库 / 三方库"
  printf '%s\n' "$backend_hits" | head -10
  fail=1
else
  echo "[PASS] 插件 backend 无 import app"
fi

host_fetch=$(grep -rlF "${SCOPE_INCLUDES[@]}" -- "fetch(" static/js 2>/dev/null | grep -c . || true)
echo "[INFO] 宿主侧 static/js 中带 fetch( 的文件数：$host_fetch（出网必须由用户当场点击发起，见 docs/AGENTS.md §2）"

if [ "$fail" -ne 0 ]; then
  echo "check-plugin-boundary: FAIL"
  exit 1
fi
echo "check-plugin-boundary: PASS（三查 0 命中、插件 Python 仅 backend/dev 且无 import app）"
