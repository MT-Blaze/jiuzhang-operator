"""按能力登记插件后端服务：同一能力只认最先登记的那支。"""

from __future__ import annotations

from typing import Any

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


def active(capability: str) -> str | None:
    for plugin_id in _order:
        if capability in _services.get(plugin_id, {}):
            return plugin_id
    return None


def get(plugin_id: str, capability: str) -> Any | None:
    return _services.get(plugin_id, {}).get(capability)


def provider(capability: str) -> tuple[str, Any] | None:
    plugin_id = active(capability)
    if plugin_id is None:
        return None
    return plugin_id, get(plugin_id, capability)


__all__ = ["active", "get", "provider", "register", "reset", "unregister"]
