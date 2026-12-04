"""题目公共契约门面：版本、难度与题源口径只有底座一份事实来源。

3.0 起难度中文名不再由契约提供（由字典表 dict_difficulties 负责），
这里只转出版本号、L1–L5 编码、旧口径归一函数与题源五类标签。
"""

from __future__ import annotations

from app.core.contract import (
    CONTRACT_VERSION,
    DIFFICULTY_LEVELS,
    LEGACY_DIFFICULTY,
    LEGACY_SCHEMA_VERSIONS,
    SOURCE_KINDS,
    normalize_contract_version,
    normalize_difficulty,
)

__all__ = [
    "CONTRACT_VERSION",
    "DIFFICULTY_LEVELS",
    "LEGACY_DIFFICULTY",
    "LEGACY_SCHEMA_VERSIONS",
    "SOURCE_KINDS",
    "normalize_contract_version",
    "normalize_difficulty",
]
