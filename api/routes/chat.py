"""In-app training chat. POST /api/chat when CHAT_SECRET is set."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Any

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.training_tools import TOOL_SCHEMAS, call_tool
from utils.pipeline.workout_summaries.athlete_profile import load_profile, profile_text

logger = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])

_MAX_MESSAGES = 20
_MAX_TOOL_ROUNDS = 4
_MAX_TOOL_RESULT_CHARS = 12000
_MAX_OUTPUT_TOKENS = 1024
_DEFAULT_TIMEOUT_S = 45.0
_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="chat")


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(default_factory=list)


def chat_secret() -> str | None:
    value = os.getenv("CHAT_SECRET")
    if value is None or value.strip() == "":
        return None
    return value


def chat_enabled() -> bool:
    return chat_secret() is not None


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def _secret_matches(provided: str | None) -> bool:
    expected = chat_secret()
    if expected is None:
        return False
    presented = provided if provided is not None else ""
    return hmac.compare_digest(_digest(presented), _digest(expected)) and provided is not None


def _timeout_s() -> float:
    raw = os.getenv("CHAT_TIMEOUT_S", "").strip()
    if not raw:
        return _DEFAULT_TIMEOUT_S
    try:
        value = float(raw)
    except ValueError:
        return _DEFAULT_TIMEOUT_S
    return max(5.0, min(value, 120.0))


def _system_prompt() -> str:
    profile = load_profile()
    lines = [
        "You are the training assistant inside Lucas's Garmin Stats app.",
        "Answer in the user's language.",
        "Every number in the answer must come from a tool result. State units.",
        "Never invent activities, dates, distances, paces, heart rates, or power.",
        "If a tool does not return a figure, say that the data is not available.",
        "Tools are read-only. Do not claim to change training data.",
        "Distance is kilometers, duration is seconds unless you convert and say so, "
        "heart rate is beats per minute, elevation gain is meters, power is watts.",
        "",
        profile_text(profile),
    ]
    bike = profile.get("bike") or {}
    if bike.get("weight_kg"):
        lines.append(f"Weight: {bike['weight_kg']} kg")
    return "\n".join(lines)


def _normalize_messages(messages: list[ChatMessage]) -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    for item in messages:
        role = (item.role or "").strip().lower()
        content = (item.content or "").strip()
        if role not in {"user", "assistant"} or not content:
            continue
        cleaned.append({"role": role, "content": content})
    if not cleaned:
        raise HTTPException(status_code=400, detail="messages must include at least one user or assistant turn")
    return cleaned[-_MAX_MESSAGES:]


def _cap_tool_result(result: dict[str, Any]) -> dict[str, Any]:
    encoded = json.dumps(result, ensure_ascii=False, default=str)
    if len(encoded) <= _MAX_TOOL_RESULT_CHARS:
        return result
    return {
        "truncated": True,
        "preview": encoded[:_MAX_TOOL_RESULT_CHARS],
        "note": "Tool result was truncated. Ask a narrower question if needed.",
    }


def _gemini_tools() -> list[Any]:
    from google.genai import types

    declarations = [
        types.FunctionDeclaration(
            name=spec["name"],
            description=spec["description"],
            parameters_json_schema=spec["parameters"],
        )
        for spec in TOOL_SCHEMAS
    ]
    return [types.Tool(function_declarations=declarations)]


def _contents_from_history(history: list[dict[str, Any]]) -> list[Any]:
    from google.genai import types

    contents: list[Any] = []
    pending_responses: list[Any] = []

    def flush_responses() -> None:
        nonlocal pending_responses
        if pending_responses:
            contents.append(types.Content(role="user", parts=pending_responses))
            pending_responses = []

    for item in history:
        kind = item.get("kind")
        if kind == "tool":
            pending_responses.append(
                types.Part(
                    function_response=types.FunctionResponse(
                        name=item["name"],
                        response=item["result"],
                    )
                )
            )
            continue
        flush_responses()
        if kind == "model_content":
            contents.append(item["content"])
            continue
        role = "user" if item.get("role") == "user" else "model"
        contents.append(types.Content(role=role, parts=[types.Part(text=item.get("content") or "")]))
    flush_responses()
    return contents


def _extract_calls(response: Any) -> list[tuple[str, dict[str, Any]]]:
    calls: list[tuple[str, dict[str, Any]]] = []
    raw_calls = getattr(response, "function_calls", None) or []
    for call in raw_calls:
        name = getattr(call, "name", None)
        if not name:
            continue
        args = getattr(call, "args", None) or {}
        if not isinstance(args, dict):
            args = dict(args)
        calls.append((str(name), args))
    if calls:
        return calls
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return []
    content = getattr(candidates[0], "content", None)
    for part in getattr(content, "parts", None) or []:
        function_call = getattr(part, "function_call", None)
        if function_call is None or not getattr(function_call, "name", None):
            continue
        args = getattr(function_call, "args", None) or {}
        if not isinstance(args, dict):
            args = dict(args)
        calls.append((str(function_call.name), args))
    return calls


def _response_text(response: Any) -> str:
    text = (getattr(response, "text", None) or "").strip()
    if text:
        return text
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return ""
    content = getattr(candidates[0], "content", None)
    chunks: list[str] = []
    for part in getattr(content, "parts", None) or []:
        piece = getattr(part, "text", None)
        if piece:
            chunks.append(piece)
    return "".join(chunks).strip()


def _model_content(response: Any) -> Any | None:
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return None
    return getattr(candidates[0], "content", None)


class _StubResponse:
    def __init__(self, *, text: str | None = None, calls: list[tuple[str, dict[str, Any]]] | None = None):
        self.text = text or ""
        self.function_calls = [
            type("Call", (), {"name": name, "args": args})() for name, args in (calls or [])
        ]
        self.candidates = []


def _stub_generate(history: list[dict[str, Any]], allow_tools: bool) -> Any:
    """Deterministic stand-in: first turn requests recent_activities, then answers."""
    tool_results = [item for item in history if item.get("kind") == "tool"]
    if tool_results or not allow_tools:
        names: list[str] = []
        for item in tool_results:
            activities = (item.get("result") or {}).get("activities") or []
            names.extend(str(row.get("name")) for row in activities if row.get("name"))
        listed = ", ".join(names) if names else "no activities"
        return _StubResponse(text=f"From your recent training: {listed}.")
    return _StubResponse(calls=[("recent_activities", {"days": 7})])


def _live_generate(history: list[dict[str, Any]], allow_tools: bool) -> Any:
    from utils.gemini_client import generate_with_tools_fallbacks

    response, _model = generate_with_tools_fallbacks(
        _contents_from_history(history),
        system_instruction=_system_prompt(),
        tools=_gemini_tools() if allow_tools else None,
        max_output_tokens=_MAX_OUTPUT_TOKENS,
    )
    return response


def _generate(history: list[dict[str, Any]], allow_tools: bool) -> Any:
    if os.getenv("CHAT_STUB_LLM") == "1":
        return _stub_generate(history, allow_tools)
    return _live_generate(history, allow_tools)


def _run_with_timeout(history: list[dict[str, Any]], allow_tools: bool, deadline: float) -> Any:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("chat timed out")
    future = _executor.submit(_generate, history, allow_tools)
    try:
        return future.result(timeout=remaining)
    except FutureTimeout as exc:
        future.cancel()
        raise TimeoutError("chat timed out") from exc


def run_chat_turn(messages: list[dict[str, str]]) -> str:
    history: list[dict[str, Any]] = [
        {"role": item["role"], "content": item["content"]} for item in messages
    ]
    deadline = time.monotonic() + _timeout_s()
    tool_rounds = 0

    while True:
        allow_tools = tool_rounds < _MAX_TOOL_ROUNDS
        response = _run_with_timeout(history, allow_tools, deadline)
        calls = _extract_calls(response) if allow_tools else []
        if calls:
            content = _model_content(response)
            if content is not None:
                history.append({"kind": "model_content", "content": content})
            else:
                history.append(
                    {
                        "role": "assistant",
                        "content": "Calling tools: " + ", ".join(name for name, _args in calls),
                    }
                )
            for name, args in calls:
                result = _cap_tool_result(call_tool(name, args))
                history.append({"kind": "tool", "name": name, "result": result})
            tool_rounds += 1
            continue
        text = _response_text(response)
        if text:
            return text
        if allow_tools and tool_rounds > 0:
            tool_rounds = _MAX_TOOL_ROUNDS
            continue
        raise RuntimeError("empty chat response")


def _error_payload(kind: str, detail: str, status: int) -> JSONResponse:
    return JSONResponse({"error": kind, "detail": detail}, status_code=status)


@router.post("/chat")
def chat(
    body: ChatRequest,
    x_chat_secret: str | None = Header(default=None, alias="X-Chat-Secret"),
):
    if not _secret_matches(x_chat_secret):
        raise HTTPException(status_code=404, detail="Not Found")
    messages = _normalize_messages(body.messages)
    try:
        reply = run_chat_turn(messages)
    except TimeoutError:
        return _error_payload("timeout", "The chat request timed out. Try again.", 504)
    except Exception as exc:
        from utils.gemini_client import is_quota_error

        if is_quota_error(exc):
            logger.warning("Chat model quota error")
            return _error_payload("quota", "The chat model is over quota. Try again later.", 429)
        logger.exception("Chat request failed")
        return _error_payload("unavailable", "Chat is unavailable right now. Try again.", 502)
    return {"reply": reply}
