from __future__ import annotations
import re
from typing import Any
from app.core.content import math_terms, scan_text
__all__ = ["ENABLE_VLM_NOTATION", "strip_fences", "unwrap_delimiters",
           "wrap_bare_math", "normalize_question", "normalize_formula"]
ENABLE_VLM_NOTATION = True
_FENCE_CLOSED = re.compile(r"```(?:[A-Za-z0-9_+.-]*[ \t]*\r?\n)?([\s\S]*?)```")
_FENCE_OPEN = re.compile(r"```[^\n`]*")
_DATE_LIKE = re.compile(r"\d{1,4}(?:[./:-]\d{1,4}){1,3}")
_PURE_NUMBER = re.compile(r"[+\-\u2212]?\d+(?:\.\d+)?%?")
_URL_SCHEME = re.compile(r"(?:https?|ftp)://", re.IGNORECASE)
_URL_STOP = frozenset("\"'<>$`")
_PROSE_WORD_MIN = 4
def strip_fences(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    out = _FENCE_CLOSED.sub(lambda match: match.group(1), text)
    if "```" in out:
        out = _FENCE_OPEN.sub("", out)
    return out
def _dollar_span_end(text: str, start: int) -> int:
    if text.startswith("$$", start):
        end = text.find("$$", start + 2)
        return end + 2 if end > start + 1 else -1
    end = text.find("$", start + 1)
    while end > 0 and text[end - 1] == "\\":
        end = text.find("$", end + 1)
    return end + 1 if end > 0 else -1
def unwrap_delimiters(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    out: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char == "$":
            end = _dollar_span_end(text, index)
            if end > 0:
                out.append(text[index:end])
                index = end
                continue
            out.append(char)
            index += 1
            continue
        if (char == "\\" and index + 1 < length
                and (index == 0 or text[index - 1] != "\\")):
            opener = text[index + 1]
            if opener in "([":
                closer = "\\)" if opener == "(" else "\\]"
                end = text.find(closer, index + 2)
                if end >= 0:
                    inner = text[index + 2:end]
                    out.append("$" + inner + "$" if opener == "("
                               else "$$" + inner + "$$")
                    index = end + 2
                    continue
        out.append(char)
        index += 1
    return "".join(out)
def _is_run_char(char: str) -> bool:
    if char == "\\":
        return True
    return not scan_text._is_cjk(char) and scan_text._is_math_char(char)
def _url_end(text: str, start: int) -> int:
    match = _URL_SCHEME.match(text, start)
    if match:
        index = match.end()
    elif text.startswith("www.", start):
        index = start + 4
    else:
        return -1
    while index < len(text):
        char = text[index]
        if char.isspace() or scan_text._is_cjk(char) or char in _URL_STOP:
            break
        index += 1
    return index
def _code_span_end(line: str, start: int) -> int:
    end = line.find("`", start + 1)
    return end + 1 if end > 0 else -1
def _looks_like_date(core: str) -> bool:
    return bool(_DATE_LIKE.fullmatch(core.replace(" ", "")))
def _has_prose_word(core: str) -> bool:
    for token in core.split():
        if token.isascii() and token.isalpha() and len(token) >= _PROSE_WORD_MIN:
            return True
    return False
def _should_wrap(core: str) -> bool:
    if not scan_text._is_strong_math(list(core)):
        return False
    if not any(char.isalnum() for char in core):
        return False
    if _PURE_NUMBER.fullmatch(core.replace(" ", "")):
        return False
    if _looks_like_date(core):
        return False
    if _has_prose_word(core):
        return False
    if "\\" in core and (core.count("{") != core.count("}")
                         or core.endswith("\\")):
        return False
    return True
def _wrap_line(line: str) -> str:
    out: list[str] = []
    index = 0
    length = len(line)
    while index < length:
        char = line[index]
        if char == "$":
            end = _dollar_span_end(line, index)
            if end > 0:
                out.append(line[index:end])
                index = end
                continue
            out.append(char)
            index += 1
            continue
        if char == "`":
            end = _code_span_end(line, index)
            if end > 0:
                out.append(line[index:end])
                index = end
                continue
            out.append(char)
            index += 1
            continue
        if char in ("(", "（"):
            end = line.find(")" if char == "(" else "）", index + 1)
            standalone = (end + 1 >= length
                          or not _is_run_char(line[end + 1]))
            coord = (math_terms.normalize_coordinate(line[index:end + 1])
                     if end > index and standalone else None)
            if coord:
                out.append("$" + coord + "$")
                index = end + 1
                continue
        url_end = _url_end(line, index)
        if url_end > index:
            out.append(line[index:url_end])
            index = url_end
            continue
        if _is_run_char(char):
            end = index
            while end < length and _is_run_char(line[end]):
                if _url_end(line, end) > end:
                    break
                end += 1
            run = line[index:end]
            core = run.strip(" \t")
            lead = run[:len(run) - len(run.lstrip(" \t"))]
            trail = run[len(run.rstrip(" \t")):]
            core, tail = math_terms.split_sentence_tail(core) if core else ("", "")
            coord = math_terms.normalize_coordinate(core) if core else None
            parallel = math_terms.split_parallel(core) if core else None
            if coord:
                out.append(lead + "$" + coord + "$" + tail + trail)
            elif parallel:
                out.append(lead + "，".join("$" + part + "$" for part in parallel)
                           + tail + trail)
            elif core and _should_wrap(core):
                out.append(lead + "$" + core + "$" + tail + trail)
            else:
                out.append(run)
            index = end
            continue
        out.append(char)
        index += 1
    return "".join(out)
def wrap_bare_math(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    if not ENABLE_VLM_NOTATION:
        return text
    return "\n".join(_wrap_line(line) for line in text.split("\n"))
def _normalize_text(text: Any) -> str:
    return wrap_bare_math(unwrap_delimiters(strip_fences(text))).strip()
def normalize_question(question: Any) -> Any:
    if not ENABLE_VLM_NOTATION or not isinstance(question, dict):
        return question
    result = dict(question)
    for key in ("stem", "solution"):
        value = result.get(key)
        if isinstance(value, str):
            result[key] = _normalize_text(value)
    options = result.get("options")
    if isinstance(options, list):
        cleaned: list[Any] = []
        for option in options:
            if isinstance(option, dict):
                option = dict(option)
                if isinstance(option.get("content"), str):
                    option["content"] = _normalize_text(option["content"])
            cleaned.append(option)
        result["options"] = cleaned
    return result
def normalize_formula(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    stripped = text.strip()
    if not ENABLE_VLM_NOTATION:
        return stripped.strip("$").strip()
    body = unwrap_delimiters(strip_fences(stripped)).strip()
    if body.startswith("$$") and body.endswith("$$") and len(body) >= 4:
        body = body[2:-2]
    elif body.startswith("$") and body.endswith("$") and len(body) >= 2:
        body = body[1:-1]
    return body.strip()
