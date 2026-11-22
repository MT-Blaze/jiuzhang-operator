"""试卷名称拼装：实现已上收到 ``jzo_plugin_sdk.naming``，这里只做原地再导出。

旧 core-bank 与待审链路继续 ``from app.core.bank.exam_name import ...``；
题库插件则直接依赖 SDK，不再 import 底座。
"""

from __future__ import annotations

from jzo_plugin_sdk.naming import (
    MOCK_ROUND_RE,
    compose_exam_name,
    parse_mock_round,
    round_label,
)

__all__ = ["MOCK_ROUND_RE", "compose_exam_name", "parse_mock_round", "round_label"]
