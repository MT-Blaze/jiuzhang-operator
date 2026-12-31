from __future__ import annotations
import re
from typing import Any
from app.core.content import dollar_number, latex_style_dict, notation_norm
__all__ = ["normalize_for_compare"]
_CFRAC = re.compile(r"\\cfrac(?![A-Za-z])")
def _as_display_fraction(text: str) -> str:
    pieces: list[str] = []
    cursor = 0
    for start, end, _unclosed in latex_style_dict.math_spans(text):
        pieces.append(text[cursor:start])
        pieces.append(_CFRAC.sub(r"\\dfrac", text[start:end]))
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)
def normalize_for_compare(text: Any, aliases: dict | None = None,
                          symbols: dict | None = None) -> dict[str, Any]:
    if not isinstance(text, str):
        return latex_style_dict.normalize_for_compare(text, aliases, symbols)
    unwrapped_text, unwrapped = dollar_number.unwrap_bare_number_dollars(text)
    structured, family_rules = notation_norm.normalize_with_rules(unwrapped_text)
    comparable = _as_display_fraction(structured)
    out = latex_style_dict.normalize_for_compare(comparable, aliases, symbols)
    for name in family_rules:
        if name not in out["rules"]:
            out["rules"].append(name)
    if family_rules:
        out["changed"] = True
    if comparable != structured:
        if "cfrac" not in out["rules"]:
            out["rules"].append("cfrac")
        out["changed"] = True
    if unwrapped:
        if "dollar_number" not in out["rules"]:
            out["rules"].append("dollar_number")
        out["changed"] = True
    return out
