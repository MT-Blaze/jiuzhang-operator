from __future__ import annotations
import importlib
from typing import Any
__all__ = ['answer_forms', 'dollar_number', 'fraction_style', 'latex_compare', 'latex_diagnostics', 'latex_norm', 'latex_preflight', 'latex_rules', 'latex_style_dict', 'math_terms', 'pinyin', 'pua_structure', 'pua_symbols', 'question_images', 'question_parser', 'question_text', 'scan_text', 'text_health', 'tikz_render', 'unit_lexicon', 'unit_norm', 'vlm_notation']
def __getattr__(name: str) -> Any:
    if name in __all__:
        return importlib.import_module("." + name, __name__)
    raise AttributeError(name)
