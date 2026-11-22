"""插件后端上下文：底座交给插件工厂的只读环境。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PluginContext:
    plugin_id: str
    plugin_dir: Path
    workspace_data_dir: Path
    workspace_id: str
    host_version: str
    logger: logging.Logger
    root_data_dir: Path | None = None
