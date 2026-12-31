from __future__ import annotations
import logging
import re
import threading
from pathlib import Path
from typing import Any
from app.core import state_store
from app.core.config import current_workspace_id, workspace_storage_dir
from app.core.plugins.registry import discover_plugins
logger = logging.getLogger("jzo.startup")
STATE_FILENAME = "startup.toml"
PLUGIN_PREFIX = "plugin:"
_PLUGIN_ID_RE = re.compile(r"^[a-z0-9]+(\.[a-z0-9-]+)+$")
_lock = threading.Lock()
class StartupRejected(Exception):
    """用户要设置的启动目标不合格：形状非法、插件没装、或已被停用。"""
def state_path() -> Path:
    return workspace_storage_dir(current_workspace_id()) / STATE_FILENAME
def _load_raw() -> dict[str, Any]:
    return state_store.load_table(state_path())
def normalize(target: Any) -> str | None:
    if not isinstance(target, str):
        return None
    value = target.strip()
    if value.startswith(PLUGIN_PREFIX):
        plugin_id = value[len(PLUGIN_PREFIX):]
        if _PLUGIN_ID_RE.match(plugin_id):
            return PLUGIN_PREFIX + plugin_id
    return None
def read_target() -> str:
    return normalize(_load_raw().get("target")) or default_target()
def _probe_plugin(plugin_id: str) -> tuple[bool, str, str]:
    plugin = next((p for p in installed_plugins() if p.get("id") == plugin_id), None)
    if plugin is None:
        return False, "", f"启动插件 {plugin_id} 已卸载"
    if plugin.get("enabled") is False:
        return False, "", f"启动插件 {plugin_id} 已停用"
    return True, str(plugin.get("name") or plugin_id), ""
def installed_plugins() -> list[dict[str, Any]]:
    discovered = discover_plugins()
    return [item for item in (discovered.get("plugins") or []) if isinstance(item, dict)]
def default_plugin_id() -> str:
    for plugin in installed_plugins():
        if plugin.get("enabled") is False:
            continue
        if plugin.get("default_view") is True:
            return str(plugin.get("id") or "")
    return ""
def default_target() -> str:
    plugin_id = default_plugin_id()
    return PLUGIN_PREFIX + plugin_id if plugin_id else ""
def candidates() -> list[dict[str, Any]]:
    out = []
    for plugin in installed_plugins():
        if plugin.get("enabled") is False:
            continue
        out.append({
            "target": PLUGIN_PREFIX + str(plugin.get("id")),
            "id": plugin.get("id"),
            "name": plugin.get("name") or plugin.get("id"),
            "version": plugin.get("version") or "",
            "show_in_sidebar": plugin.get("show_in_sidebar") is not False,
            "has_stage": bool(plugin.get("stage")), })
    return sorted(out, key=lambda item: str(item.get("name") or ""))
def set_target(target: Any) -> str:
    value = normalize(target)
    if value is None:
        raise StartupRejected("启动目标不合法：只接受 plugin:<插件 id>")
    if value.startswith(PLUGIN_PREFIX):
        plugin_id = value[len(PLUGIN_PREFIX):]
        plugin = next((p for p in installed_plugins() if p.get("id") == plugin_id), None)
        if plugin is None:
            raise StartupRejected(f"插件 {plugin_id} 未安装，不能作为启动界面")
        if plugin.get("enabled") is False:
            raise StartupRejected(f"插件 {plugin_id} 已停用，先启用它再设为启动界面")
    with _lock:
        state_store.save(state_path(), {"target": value})
    return value
def resolve() -> dict[str, Any]:
    configured = normalize(_load_raw().get("target"))
    fallback_id = default_plugin_id()
    fallback_target = PLUGIN_PREFIX + fallback_id if fallback_id else ""
    target = configured or fallback_target
    effective = target
    reason = ""
    plugin_name = ""
    if target.startswith(PLUGIN_PREFIX):
        plugin_id = target[len(PLUGIN_PREFIX):]
        usable, name, why = _probe_plugin(plugin_id)
        if usable:
            plugin_name = name
        else:
            fallback_usable, fallback_name, _ = (
                _probe_plugin(fallback_id) if fallback_id else (False, "", "") )
            if fallback_id and plugin_id != fallback_id and fallback_usable:
                effective = fallback_target
                plugin_name = fallback_name
                reason = f"{why}，改用默认启动页「{fallback_name}」"
            else:
                effective = ""
                reason = f"{why}，本次开机画布留白"
            logger.warning("%s（配置 %s 原地保留）", reason, target)
    return {
        "target": target,
        "configured": configured is not None,
        "default_target": fallback_target,
        "effective": effective,
        "kind": "plugin" if effective.startswith(PLUGIN_PREFIX) else "none",
        "plugin_id": effective[len(PLUGIN_PREFIX):] if effective.startswith(PLUGIN_PREFIX) else "",
        "plugin_name": plugin_name,
        "fallback_reason": reason,
        "candidates": candidates(), }
