"""题目公共契约门面：版本与难度口径只有底座一份事实来源。"""

from __future__ import annotations

from app.core.contract import (
    CONTRACT_VERSION,
    DIFFICULTY_LABELS,
    DIFFICULTY_LEVELS,
    LEGACY_DIFFICULTY,
    LEGACY_SCHEMA_VERSIONS,
    normalize_contract_version,
    normalize_difficulty,
)

__all__ = [
    "CONTRACT_VERSION",
    "DIFFICULTY_LABELS",
    "DIFFICULTY_LEVELS",
    "LEGACY_DIFFICULTY",
    "LEGACY_SCHEMA_VERSIONS",
    "normalize_contract_version",
    "normalize_difficulty",
]
