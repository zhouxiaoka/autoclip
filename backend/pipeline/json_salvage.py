"""Dirty and truncated LLM JSON salvage helpers for clip discovery pipelines.

Recovers valid clip lists from common Gemini / Ollama / OpenAI-compatible formatting
issues (markdown fences, trailing commas, raw unescaped newlines inside strings, or
max_tokens truncation mid-array) before failing with ``invalid_response``.
"""
from __future__ import annotations

import json
import re
from typing import Any

_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)
_TRAILING_COMMA_RE = re.compile(r",(\s*[}\]])")


def _escape_raw_string_newlines(text: str) -> str:
    """Escape literal newline/CR characters that appear inside double-quoted JSON strings."""
    out: list[str] = []
    in_str = False
    escaped = False
    for ch in text:
        if escaped:
            out.append(ch)
            escaped = False
            continue
        if ch == "\\" and in_str:
            out.append(ch)
            escaped = True
            continue
        if ch == '"':
            in_str = not in_str
            out.append(ch)
            continue
        if in_str and ch == "\n":
            out.append("\\n")
            continue
        if in_str and ch == "\r":
            out.append("\\r")
            continue
        out.append(ch)
    return "".join(out)


def _strip_wrapper(raw: str) -> str:
    text = raw.strip()
    fence = _FENCE_RE.search(text)
    if fence:
        text = fence.group(1).strip()
    elif text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE).strip()
        if text.endswith("```"):
            text = text[:-3].strip()
    return text


def _try_parse_json(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    cleaned = _TRAILING_COMMA_RE.sub(r"\1", _escape_raw_string_newlines(text))
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        return None


def _salvage_truncated_clip_objects(text: str) -> list[dict[str, Any]]:
    """Extract every complete JSON dict object emitted before truncation inside a clips array."""
    cleaned = _TRAILING_COMMA_RE.sub(r"\1", _escape_raw_string_newlines(text))
    clips_anchor = re.search(r'"clips"\s*:\s*\[', cleaned)
    if clips_anchor:
        pos = clips_anchor.end()
    else:
        bracket = cleaned.find("[")
        if bracket < 0:
            return []
        pos = bracket + 1

    decoder = json.JSONDecoder()
    salvaged: list[dict[str, Any]] = []
    n = len(cleaned)
    while pos < n:
        ch = cleaned[pos]
        if ch in " \t\r\n,":
            pos += 1
            continue
        if ch == "]":
            break
        if ch != "{":
            next_brace = cleaned.find("{", pos)
            if next_brace < 0:
                break
            pos = next_brace
        try:
            obj, end_pos = decoder.raw_decode(cleaned, pos)
        except json.JSONDecodeError:
            break
        if isinstance(obj, dict):
            salvaged.append(obj)
        pos = end_pos
    return salvaged


def salvage_json_payload(raw: Any) -> Any:
    """Parse or salvage a JSON dict/list from *raw* LLM output.

    Returns a parsed ``dict`` or ``list`` (or ``{"clips": [...]}`` when truncated
    arrays are salvaged). Raises ``ValueError`` only when nothing valid can be recovered.
    """
    if isinstance(raw, (dict, list)):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("empty json string")

    stripped = _strip_wrapper(raw)
    parsed = _try_parse_json(stripped)
    if isinstance(parsed, (dict, list)):
        return parsed

    # Try trimming leading/trailing prose outside outermost { ... } or [ ... ]
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        lo = stripped.find(open_ch)
        hi = stripped.rfind(close_ch)
        if lo >= 0 and hi > lo:
            sub = _try_parse_json(stripped[lo : hi + 1])
            if isinstance(sub, (dict, list)):
                return sub

    # Last resort: salvage complete clip dicts emitted before max_tokens truncation
    salvaged = _salvage_truncated_clip_objects(stripped)
    if salvaged:
        return {"clips": salvaged}

    raise ValueError("invalid json string: unable to parse or salvage clip objects")
