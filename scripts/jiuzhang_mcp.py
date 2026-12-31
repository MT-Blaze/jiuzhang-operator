"""九章算子 MCP stdio 入口（Claude Code / Codex 等客户端直接拉起）。

源自 JudgePeach/math-question-bank（AGPL-3.0-only），已修改：
参照参考项目 ``scripts/mathbank_mcp.py`` 的 stdout 保留策略；服务实现位于
``jiuzhang-plugins/src/org.jiuzhang.editor/backend/assistant_mcp``，本脚本只负责
定位插件源码并以独立包名装载，不依赖运行中的宿主进程即可响应 help/tools/list。
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import os
import sys
from pathlib import Path

OPERATOR_ROOT = Path(__file__).resolve().parents[1]


def _package_dir() -> Path:
    override = os.environ.get("JZO_MCP_PACKAGE_DIR", "").strip()
    candidates = []
    if override:
        candidates.append(Path(override))
    for env in ("JZO_PLUGIN_SOURCE_DIR", "JZO_PLUGINS_DIR"):
        value = os.environ.get(env, "").strip()
        if value:
            candidates.append(Path(value) / "org.jiuzhang.editor" / "backend" / "assistant_mcp")
    candidates.extend((
        OPERATOR_ROOT / "plugins" / "org.jiuzhang.editor" / "backend" / "assistant_mcp",
        OPERATOR_ROOT.parent / "jiuzhang-plugins" / "src" / "org.jiuzhang.editor" / "backend" / "assistant_mcp",
    ))
    for candidate in candidates:
        if (candidate / "__init__.py").is_file():
            return candidate
    raise SystemExit("找不到九章 MCP 助手后端包；请确认 jiuzhang-plugins 与 jiuzhang-operator 同级，或设置 JZO_PLUGIN_SOURCE_DIR。")


def _load_package() -> object:
    if str(OPERATOR_ROOT) not in sys.path:
        sys.path.append(str(OPERATOR_ROOT))
    package_dir = _package_dir()
    name = "jiuzhang_mcp"
    existing = sys.modules.get(name)
    if existing is not None and getattr(existing, "__file__", "") == str(package_dir / "__init__.py"):
        return existing
    spec = importlib.util.spec_from_file_location(
        name, package_dir / "__init__.py", submodule_search_locations=[str(package_dir)])
    if spec is None or spec.loader is None:
        raise SystemExit("无法装载九章 MCP 助手后端包。")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="jiuzhang_mcp",
        description="九章算子 MCP stdio 服务：无参数启动 JSON-RPC 2.0 服务；--list-tools 列出工具。",
        add_help=True)
    parser.add_argument("--version", action="store_true", help="显示版本号后退出")
    parser.add_argument("--list-tools", action="store_true", help="以 JSON 输出工具清单后退出")
    args = parser.parse_args(argv)
    if args.version:
        print("jiuzhang-mcp 1.0.0")
        return 0
    package = _load_package()
    if args.list_tools:
        import json
        tools_module = importlib.import_module("jiuzhang_mcp.tools")
        print(json.dumps(tools_module.list_tools(), ensure_ascii=False, indent=2))
        return 0
    output = sys.stdout.buffer
    sys.stdout = sys.stderr  # 原始二进制 stdout 只留给 JSON-RPC
    server = importlib.import_module("jiuzhang_mcp.server")
    try:
        server.run_stdio(sys.stdin.buffer, output)
    except (BrokenPipeError, KeyboardInterrupt):
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
