from __future__ import annotations
from typing import Any
from app.core.plugins.backend import services
def active(capability: str) -> str | None:
    return services.active(capability)
def resolve(capability: str) -> dict[str, Any]:
    return services.resolve(capability)
def candidates(capability: str) -> list[dict[str, Any]]:
    return services.candidates(capability)
def select(capability: str, plugin_id: str) -> None:
    services.set_active(capability, plugin_id)
__all__ = ["active", "candidates", "resolve", "select"]
