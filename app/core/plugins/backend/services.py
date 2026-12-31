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
    table = state_store.load_table(state_path()).get("capabilities")
    value = table.get(capability) if isinstance(table, dict) else None
    if not isinstance(value, str) or _PLUGIN_ID_RE.match(value) is None:
        return None
    return value
def set_active(capability: str, plugin_id: str) -> None:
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
    for plugin_id in _order:
        if capability in _services.get(plugin_id, {}):
            return plugin_id
    installed = _installed()
    for plugin_id in sorted(installed):
        if _eligible(installed[plugin_id], capability):
            return plugin_id
    return ""
def resolve(capability: str) -> dict[str, Any]:
    installed = _installed()
    default = default_id(capability)
    requested = configured(capability) or default
    plugin = installed.get(requested)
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
        "fallback_reason": reason, }
def candidates(capability: str) -> list[dict[str, Any]]:
    out = []
    for plugin in _installed().values():
        if not _eligible(plugin, capability):
            continue
        out.append({
            "id": plugin["id"],
            "name": plugin.get("name") or plugin["id"],
            "version": plugin.get("version") or "",
            "writable": "questions:write" in (plugin.get("permissions") or []), })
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
    "unregister", ]
