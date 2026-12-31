from __future__ import annotations
import re
__all__ = ["unwrap_bare_number_dollars"]
_NUMBER = r"[+\-\u2212]?(?:\d+(?:\.\d+)?|\.\d+)(?:\\?%|°)?"
_BARE = re.compile(
    r"\$\$[\s\S]*?(?:\$\$|$)|(?<![\\$])\$(?!\$)\s*(" + _NUMBER + r")\s*\$(?!\$)" )
def unwrap_bare_number_dollars(text: str) -> tuple[str, int]:
    if not isinstance(text, str):
        return "", 0
    count = 0
    def replace(match: re.Match[str]) -> str:
        nonlocal count
        if match.group(0).startswith("$$"):
            return match.group(0)
        if re.match(r"[ \t\u00a0\u3000]*[至到]", text[match.end():]):
            return match.group(0)
        count += 1
        return match.group(1)
    return _BARE.sub(replace, text), count
