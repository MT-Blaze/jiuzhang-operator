from __future__ import annotations
from typing import Any
def text_health(text: str) -> dict[str, Any]:
    raw = str(text or "")
    total = len(raw)
    replacement = raw.count("\ufffd")
    control = sum(1 for char in raw if ord(char) < 32 and char not in "\n\r\t")
    bad = replacement + control
    ratio = (bad / total) if total else 0.0
    return {
        "text_chars": total,
        "missing_chars": bad,
        "has_text_layer": total >= 20,
        "garbled": bad >= 3 or (total >= 100 and ratio >= 0.01), }
