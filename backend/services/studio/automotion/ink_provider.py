"""One injected chat call. Never infer credentials, retry, log or execute output."""

from __future__ import annotations

import inspect
import json
import re
from time import monotonic

from .director import require


def _object(pairs):
    result = dict(pairs)
    require(len(pairs) == len(result), "duplicate_key")
    return result


_REASONING_PREFIX_RE = re.compile(r"^<(think|thought|reasoning)\b[^>]*>", re.IGNORECASE)


def _json(value):
    if not isinstance(value, str):
        return value
    require(len(value) <= 65536, "large_response")
    text = value.strip("\ufeff \r\n\t")
    # Reasoning models may prepend a separate, explicitly closed block (<think>, <thought>, <reasoning>).
    match = _REASONING_PREFIX_RE.match(text)
    if match:
        tag = match.group(1)
        close_re = re.compile(rf"</{re.escape(tag)}\s*>", re.IGNORECASE)
        close_match = close_re.search(text, match.end())
        require(close_match is not None, "unfinished_reasoning")
        text = text[close_match.end() :].strip()
    fence = re.fullmatch(r"(?:```|~~~)(?:json)?\s*(.*?)\s*(?:```|~~~)", text, re.IGNORECASE | re.DOTALL)
    if fence:
        return json.loads(fence[1], object_pairs_hook=_object)
    # Some models prepend a brief lead-in sentence before a single fenced JSON block.
    # Count line-level fence delimiters (both ``` and ~~~) using horizontal whitespace only.
    if len(re.findall(r"(?m)^[ \t]*(?:```|~~~)", text)) == 2:
        fences = re.findall(
            r"(?m)^[ \t]*(?:```|~~~)(?:json)?[ \t]*\r?\n\s*(\{.*?\})\s*\r?\n[ \t]*(?:```|~~~)[ \t]*$",
            text,
            re.IGNORECASE | re.DOTALL,
        )
        if len(fences) == 1:
            return json.loads(fences[0], object_pairs_hook=_object)
    try:
        return json.loads(text, object_pairs_hook=_object)
    except json.JSONDecodeError:
        # Some models prepend a short prose lead-in before an unfenced JSON object (e.g. "Here is the JSON:\n{...}").
        start = text.find("{")
        end = text.rfind("}")
        if start > 0 and end > start:
            lead = text[:start].strip()
            tail = text[end + 1 :].strip()
            if len(lead) <= 200 and not any(ch in lead for ch in "{}") and not tail:
                return json.loads(text[start : end + 1], object_pairs_hook=_object)
        raise


def _normalize_scene_array(value):
    if (
        isinstance(value, list)
        and 1 <= len(value) <= 6
        and all(isinstance(item, dict) and "window" in item and "beats" in item for item in value)
    ):
        return {"scenes": value}
    return value


def decision(response):
    if hasattr(response, "model_dump"):
        response = response.model_dump(exclude_none=True)
    body = _normalize_scene_array(_json(response))
    require(isinstance(body, dict) and not body.get("error"), "invalid_response")
    if "scenes" in body:
        return body
    if body.get("object") == "response":
        # Responses can contain reasoning alongside the assistant answer.
        # Do not mistake a partial JSON prefix, refusal or tool output for a plan.
        require(
            body.get("status") == "completed" and not body.get("incomplete_details"),
            "incomplete",
        )
        (message,) = (item for item in body["output"] if item["type"] != "reasoning")
        require(
            message["type"] == "message"
            and message["role"] == "assistant"
            and message["status"] == "completed",
            "invalid_message",
        )
        parts = message["content"]
        require(all(p["type"] == "output_text" for p in parts), "non_text")
        text = "".join(p["text"] for p in parts)
    elif "candidates" in body:
        (candidate,) = body["candidates"]
        require(
            candidate.get("finishReason", candidate.get("finish_reason"))
            in (None, "STOP"),
            "incomplete",
        )
        parts = candidate["content"]["parts"]
        text = "".join(p["text"] for p in parts if not p.get("thought"))
    elif "choices" in body:
        (choice,) = body["choices"]
        require(choice.get("finish_reason") in (None, "stop"), "incomplete")
        msg = choice["message"]
        require(not msg.get("refusal") and not msg.get("tool_calls"), "refused")
        text = msg["content"]
        if isinstance(text, list):
            require(all(p["type"] == "text" for p in text), "non_text")
            text = "".join(p["text"] for p in text)
    else:
        return body
    parsed = _normalize_scene_array(_json(text))
    require(isinstance(parsed, dict) and not parsed.get("error"), "invalid_response")
    return parsed


def invoke(call, prompt, data, deadline):
    from backend.core.llm_degrade import fail_fast_on_timeout, single_attempt_cap

    # Select the signature *before* dispatch. A provider TypeError must
    # never become a second, potentially billable call.
    sig = inspect.signature(call)
    try:
        sig.bind(prompt, data, timeout_s=1.0)
        timed = True
    except TypeError:
        sig.bind(prompt, data)
        timed = False
    with single_attempt_cap(), fail_fast_on_timeout():
        left = deadline - monotonic()
        if left <= 0:
            raise TimeoutError
        return call(prompt, data, **({"timeout_s": left} if timed else {}))
