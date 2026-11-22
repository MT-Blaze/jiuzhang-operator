"""按清单装载插件后端：唯一包名、相对 import、AST 拒绝 ``app`` 依赖、失败隔离。

后端插件是**本地受信代码**，跑在底座的公共 Python 环境里，不是沙箱；
它只能 import ``jzo_plugin_sdk``、标准库与第三方库。运行时安装/卸载要求重启生效。
"""

from __future__ import annotations

import ast
import importlib.util
import inspect
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any

from fastapi import APIRouter, FastAPI

from app import __version__
from app.core.config import (
    current_workspace_id,
    load_current_workspace,
    plugins_dir,
    root_data_dir,
    settings,
)
from app.core.plugins.registry import discover_plugins
from jzo_plugin_sdk import PluginContext

from . import services
from .errors import BackendLoadError

logger = logging.getLogger("uvicorn.error")
_PACKAGE_PREFIX = "jzo_plugin_backend_"


def _module_name(plugin_id: str) -> str:
    return _PACKAGE_PREFIX + re.sub(r"[^0-9A-Za-z_]", "_", plugin_id)


def _python_files(base: Path):
    if base.is_file():
        yield base
        return
    for path in sorted(base.rglob("*.py")):
        if "__pycache__" not in path.parts:
            yield path


def _forbidden_imports(base: Path) -> list[str]:
    """AST 扫描 backend 下所有 .py：出现 import app / from app 直接拒绝。"""
    hits: list[str] = []
    for path in _python_files(base):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError) as exc:
            line = getattr(exc, "lineno", "?")
            raise BackendLoadError(f"{path}:{line}: 无法解析（{exc}）") from exc
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "app" or alias.name.startswith("app."):
                        hits.append(f"{path}:{node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    continue
                module = node.module or ""
                if module == "app" or module.startswith("app."):
                    hits.append(f"{path}:{node.lineno}: from {module} import ...")
    return hits


def _resolve_base(plugin_dir: Path, spec: dict[str, Any]) -> Path:
    raw = spec.get("module") or "backend"
    relative = PurePosixPath(str(raw))
    if relative.is_absolute() or ".." in relative.parts:
        raise BackendLoadError("backend.module 必须是包内相对路径")
    base = plugin_dir.joinpath(*relative.parts)
    if not base.exists():
        raise BackendLoadError(f"backend 路径不存在：{relative.as_posix()}")
    if base.is_dir() and not (base / "__init__.py").is_file():
        raise BackendLoadError("backend 目录缺少 __init__.py")
    if base.is_file() and base.suffix != ".py":
        raise BackendLoadError("backend.module 只接受目录或 .py 文件")
    return base


def _purge_modules(name: str) -> None:
    for key in [key for key in sys.modules if key == name or key.startswith(name + ".")]:
        del sys.modules[key]


def _load_module(name: str, base: Path) -> ModuleType:
    if base.is_dir():
        spec = importlib.util.spec_from_file_location(
            name, base / "__init__.py", submodule_search_locations=[str(base)]
        )
    else:
        spec = importlib.util.spec_from_file_location(name, base)
    if spec is None or spec.loader is None:
        raise BackendLoadError(f"无法为 {base} 构造模块装载器")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


@dataclass
class BackendHandle:
    plugin_id: str
    service: Any
    router: APIRouter


@dataclass
class BackendRuntime:
    handles: list[BackendHandle] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)

    def load(self, app: FastAPI) -> "BackendRuntime":
        services.reset()
        # 上下文里的数据目录按当前工作区解析；工作区切换本身要求重启底座。
        load_current_workspace()
        report = discover_plugins()
        for info in report.get("plugins") or []:
            spec = info.get("backend")
            if not info.get("enabled") or not isinstance(spec, dict):
                continue
            plugin_id = str(info["id"])
            try:
                handle = self._load_one(info, spec)
            except Exception as exc:  # noqa: BLE001 - 单个后端坏了不能拖垮底座
                self.errors[plugin_id] = f"{type(exc).__name__}: {exc}"
                logger.exception("插件后端加载失败：%s（%s）", plugin_id, exc)
                continue
            app.include_router(handle.router)
            for capability in info.get("capabilities") or []:
                services.register(plugin_id, capability, handle.service)
            self.handles.append(handle)
            logger.info("插件后端已挂载：%s", plugin_id)
        return self

    def _load_one(self, info: dict[str, Any], spec: dict[str, Any]) -> BackendHandle:
        plugin_id = str(info["id"])
        plugin_dir = plugins_dir() / plugin_id
        base = _resolve_base(plugin_dir, spec)
        hits = _forbidden_imports(base)
        if hits:
            raise BackendLoadError("backend 禁止 import app：" + "；".join(hits[:5]))
        name = _module_name(plugin_id)
        _purge_modules(name)
        module = _load_module(name, base)
        factory = getattr(module, spec.get("factory") or "create", None)
        if not callable(factory):
            raise BackendLoadError(f"找不到工厂函数 {spec.get('factory') or 'create'}()")
        context = PluginContext(
            plugin_id=plugin_id,
            plugin_dir=plugin_dir,
            workspace_data_dir=Path(settings.data_dir),
            workspace_id=current_workspace_id(),
            host_version=__version__,
            root_data_dir=Path(root_data_dir()),
            logger=logging.getLogger(f"jzo.plugin.{plugin_id}"),
        )
        service = factory(context)
        if service is None:
            raise BackendLoadError("工厂函数返回了 None")
        router = getattr(service, "router", None)
        if not isinstance(router, APIRouter):
            raise BackendLoadError("后端对象必须提供 FastAPI APIRouter（router 属性）")
        return BackendHandle(plugin_id, service, router)

    async def start_all(self) -> None:
        for handle in self.handles:
            try:
                starter = getattr(handle.service, "start", None)
                if callable(starter):
                    outcome = starter()
                    if inspect.isawaitable(outcome):
                        await outcome
                logger.info("插件后端已启动：%s", handle.plugin_id)
            except Exception as exc:  # noqa: BLE001 - 失败只标记，不拖垮底座
                self.errors[handle.plugin_id] = f"{type(exc).__name__}: {exc}"
                logger.exception("插件后端启动失败：%s（%s）", handle.plugin_id, exc)

    async def stop_all(self) -> None:
        for handle in reversed(self.handles):
            try:
                stopper = getattr(handle.service, "stop", None)
                if callable(stopper):
                    outcome = stopper()
                    if inspect.isawaitable(outcome):
                        await outcome
            except Exception:  # noqa: BLE001 - 收口失败只记日志
                logger.exception("插件后端停止失败：%s", handle.plugin_id)


def load_backends(app: FastAPI) -> BackendRuntime:
    return BackendRuntime().load(app)


__all__ = ["BackendHandle", "BackendRuntime", "load_backends"]
