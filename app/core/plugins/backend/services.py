"""按能力登记插件后端服务，并提供通用的活跃能力偏好。

同一能力可有多支已装插件声明；底座只认「已启用并装载成功」的那一支。
用户选中的能力偏好落在当前工作区的 ``capabilities.toml``，格式是
``[capabilities]`` 表，键为能力名、值为插件 id。底座本身不认识任何具体
插件 id——默认值就是本轮装载顺序里的第一支（没有装载时退到已装清单排序首项）。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.core import state_store
from app.core.config import current_workspace_id, workspace_storage_dir

STATE_FILENAME = "capabilities.toml"
_PLUGIN_ID_RE = re.compile(r"^[a-z0-9]+(\.[a-z0-9-]+)+$")

_services: dict[str, dict[str, Any]] = {}
_order: list[str] = []


def reset() -> None:
    _services.clear()
    _order.clear()


def register(plugin_id: str, capability: str, service: Any) -> None:
    _services.setdefault(plugin_id, {})[capability] = service
    if plugin_id not in _order:
        _order.append(plugin_id)


def unregister(plugin_id: str) -> None:
    _services.pop(plugin_id, None)
    if plugin_id in _order:
        _order.remove(plugin_id)


def state_path() -> Path:
    return workspace_storage_dir(current_workspace_id()) / STATE_FILENAME


def configured(capability: str) -> str | None:
    """用户为该能力选定的插件 id；缺失/损坏/非法一律当没配过。"""
    table = state_store.load_table(state_path()).get("capabilities")
    value = table.get(capability) if isinstance(table, dict) else None
    if not isinstance(value, str) or _PLUGIN_ID_RE.match(value) is None:
        return None
    return value


def set_active(capability: str, plugin_id: str) -> None:
    """写入能力偏好；调用方负责先校验插件是否具备该能力。"""
    table = state_store.load_table(state_path())
    capabilities = table.get("capabilities")
    if not isinstance(capabilities, dict):
        capabilities = {}
    capabilities = {**capabilities, capability: plugin_id}
    state_store.save(state_path(), {**table, "capabilities": capabilities})


def _installed() -> dict[str, dict[str, Any]]:
    from app.core.plugins.registry import discover_plugins

    try:
        found = discover_plugins()
    except Exception:  # noqa: BLE001 - 发现层坏了不能把运行中的能力一起带下水
        return {}
    return {item["id"]: item for item in found.get("plugins", []) or []}


def _eligible(plugin: dict[str, Any] | None, capability: str) -> bool:
    return plugin is not None and capability in (plugin.get("capabilities") or [])


def default_id(capability: str) -> str:
    """默认能力插件：先看已装载顺序，再看已装清单的稳定排序。"""
    for plugin_id in _order:
        if capability in _services.get(plugin_id, {}):
            return plugin_id
    installed = _installed()
    for plugin_id in sorted(installed):
        if _eligible(installed[plugin_id], capability):
            return plugin_id
    return ""


def resolve(capability: str) -> dict[str, Any]:
    """解析能力当前生效的插件，附回退原因；不静默换到第三支插件。"""
    installed = _installed()
    default = default_id(capability)
    requested = configured(capability) or default
    plugin = installed.get(requested)
    # 测试/单进程装配时插件可能已 register 但未走 discover；已登记即视为可解析。
    registered = capability in _services.get(requested, {})
    reason = ""
    active = requested
    if plugin is None and not registered:
        reason = f"配置的插件 {requested} 未安装" if requested else "没有声明该能力的已装插件"
        active = default
        plugin = installed.get(active)
    elif plugin is not None and not _eligible(plugin, capability):
        reason = f"插件 {requested} 未声明 {capability} 能力"
        active = default
        plugin = installed.get(active)
    return {
        "plugin_id": active,
        "requested_id": requested,
        "default_id": default,
        "is_default": active == default,
        "installed": active in installed or capability in _services.get(active, {}),
        "capability": capability,
        "name": (plugin or {}).get("name") or active,
        "version": (plugin or {}).get("version") or "",
        "fallback_reason": reason,
    }


def candidates(capability: str) -> list[dict[str, Any]]:
    """可被选为该能力的已装插件（只按清单声明筛，不猜）。"""
    out = []
    for plugin in _installed().values():
        if not _eligible(plugin, capability):
            continue
        out.append({
            "id": plugin["id"],
            "name": plugin.get("name") or plugin["id"],
            "version": plugin.get("version") or "",
            "writable": "questions:write" in (plugin.get("permissions") or []),
        })
    return sorted(out, key=lambda item: item["id"])


def active(capability: str) -> str | None:
    plugin_id = str(resolve(capability).get("plugin_id") or "")
    if plugin_id and capability in _services.get(plugin_id, {}):
        return plugin_id
    for candidate in _order:
        if capability in _services.get(candidate, {}):
            return candidate
    return plugin_id or None


def get(plugin_id: str, capability: str) -> Any | None:
    return _services.get(plugin_id, {}).get(capability)


def provider(capability: str) -> tuple[str, Any] | None:
    plugin_id = active(capability)
    if plugin_id is None:
        return None
    return plugin_id, get(plugin_id, capability)


__all__ = [
    "STATE_FILENAME",
    "active",
    "candidates",
    "configured",
    "default_id",
    "get",
    "provider",
    "register",
    "reset",
    "resolve",
    "set_active",
    "state_path",
    "unregister",
]
