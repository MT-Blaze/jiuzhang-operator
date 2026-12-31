from __future__ import annotations
from typing import Any
CONTRACT_VERSION = "3.2"
LEGACY_SCHEMA_VERSIONS = ("1.0", "2.0", "2.1", "3.0", "3.1")
LEGACY_DIFFICULTY = {
    "basic": "L1",
    "medium": "L2",
    "hard": "L3",
    "novel": "L4", }
DIFFICULTY_LEVELS = ("L1", "L2", "L3", "L4", "L5")
def normalize_difficulty(value: Any) -> Any:
    if isinstance(value, str) and value.strip() in LEGACY_DIFFICULTY:
        return LEGACY_DIFFICULTY[value.strip()]
    return value
def normalize_contract_version(value: Any) -> Any:
    if value is None or value in LEGACY_SCHEMA_VERSIONS:
        return CONTRACT_VERSION
    return value
