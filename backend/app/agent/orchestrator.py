"""Genie AI Agent orchestrator managing multi-turn Gemini tool calls and SSE streaming."""

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import random
import re
import time
from typing import Any
import uuid

from google import genai
from google.genai import types
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.agent.constraints import ParsedConstraints, extract_constraints, merge_constraints
from app.agent.prompts import build_system_instruction
from app.agent.tools import (
    TOOL_STATUS_LABELS,
    AgentExecutionState,
    _sanitize_args,
    build_gemini_tools,
    execute_agent_tool,
)
from app.core.config import get_settings
from app.models.agent import AgentMessage, AgentSession
from app.models.commerce import OrderConfirmation
from app.models.user import User
from app.schemas.agent import AgentChatResponse, AgentTimingOut, TokenUsageOut
from app.schemas.commerce import OrderPreviewOut
from app.services import commerce
from app.services.policy import HIGH_VALUE_THRESHOLD_INR, DomainPolicyError

_CLIENT_CACHE: dict[tuple[str, int], Any] = {}
_CLIENT_CACHE_MAX = 8
_TRUSTSTORE_INJECTED = False

MAX_TOOL_ROUNDS = 12
MAX_GEMINI_ATTEMPTS = 3
MAX_REASONABLE_RETRY_DELAY_S = 120.0
MAX_SINGLE_SLEEP_S = 35.0
# Approximate reference pricing per 1M tokens (USD) by model prefix for cost estimation telemetry
MODEL_PRICING_PER_M: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.15, 0.60),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.00),
}
DEFAULT_INPUT_USD_PER_M = 0.15
DEFAULT_OUTPUT_USD_PER_M = 0.60

logger = logging.getLogger("twiggy_genie.agent")

_BULK_PREFIX_EXCLUDE = re.compile(
    r"(?:₹|rs\.?|inr|under|below|max|maximum|within|budget|above|over|around|about|upto|up\s+to|"
    r"rating|restaurant|house|kitchen|table|order\s*#|id)\s*$",
    re.IGNORECASE,
)
_BULK_NON_ITEM_WORDS = {
    "min", "mins", "minute", "minutes", "hr", "hrs", "hour", "hours",
    "sec", "secs", "second", "seconds", "km", "kms", "meter", "meters",
    "rs", "inr", "rupee", "rupees", "buck", "bucks", "pct", "percent",
    "am", "pm", "people", "person", "guests", "adults", "kids",
    "for", "the", "and", "under", "below", "over", "above", "with", "from",
    "to", "in", "at", "on", "of", "by", "or", "if", "max", "per",
    "budget", "rating", "stars", "star", "off", "tonight", "today", "now", "please",
}
_BULK_CANDIDATE_RE = re.compile(r"\b(\d{2,3})\s+([A-Za-z][A-Za-z-]{2,})\b")


def extract_bulk_item_quantity(message: str) -> int | None:
    """Detect a general bulk food-item quantity (10..500), ignoring budgets/ETAs/IDs."""
    text = message or ""
    for match in _BULK_CANDIDATE_RE.finditer(text):
        qty = int(match.group(1))
        word = match.group(2).lower()
        if qty < 10 or qty > 500 or word in _BULK_NON_ITEM_WORDS:
            continue
        prefix = text[: match.start()]
        if _BULK_PREFIX_EXCLUDE.search(prefix):
            continue
        return qty
    return None


def append_bulk_order_policy_note(
    user_message: str,
    reply: str,
    *,
    default_budget: int | None,
    placed_order: Any,
) -> str:
    """Deterministically ensure bulk requests disclose budget & >₹2,000 confirmation rules.

    Never invents prices, never claims unavailable items can be ordered, and never
    duplicates the warning if the model already stated the ₹2,000 threshold.
    """
    if placed_order is not None:
        return reply
    qty = extract_bulk_item_quantity(user_message)
    if qty is None:
        return reply
    if re.search(r"\b2,?000\b", reply or ""):
        return reply
    if default_budget is not None:
        note = (
            f"Policy note: For a bulk order of {qty} items, your default budget is ₹{default_budget}. "
            f"If the total of any order you choose exceeds ₹{HIGH_VALUE_THRESHOLD_INR:,}, "
            "additional explicit confirmation is required before placement."
        )
    else:
        note = (
            f"Policy note: For a bulk order of {qty} items, if the total of any order you choose "
            f"exceeds ₹{HIGH_VALUE_THRESHOLD_INR:,}, additional explicit confirmation is required before placement."
        )
    return f"{reply}\n\n{note}" if reply else note


@dataclass
class ModelFunctionCall:
    name: str
    args: dict[str, Any]
    call_id: str | None = None


@dataclass
class ModelTurnOutput:
    text: str
    function_calls: list[ModelFunctionCall]
    raw_content: Any = None
    input_tokens: int = 0
    output_tokens: int = 0


ModelCaller = Callable[[list[types.Content], str, list[types.Tool]], Any]


def _extract_non_thought_text(response: Any) -> str:
    """Extract only user-facing non-thought text parts from a Gemini response."""
    if getattr(response, "candidates", None) and response.candidates[0].content:
        parts = getattr(response.candidates[0].content, "parts", None) or []
        visible = [
            p.text
            for p in parts
            if not getattr(p, "thought", False) and getattr(p, "text", None)
        ]
        if visible:
            return "".join(visible)
    return response.text or ""


def _estimate_cost(input_tokens: int, output_tokens: int, model_name: str | None = None) -> float:
    in_rate, out_rate = DEFAULT_INPUT_USD_PER_M, DEFAULT_OUTPUT_USD_PER_M
    if model_name:
        low_model = model_name.strip().lower()
        for prefix, rates in MODEL_PRICING_PER_M.items():
            if low_model.startswith(prefix):
                in_rate, out_rate = rates
                break
    return round((input_tokens / 1_000_000) * in_rate + (output_tokens / 1_000_000) * out_rate, 6)


def _redact_secret(text: str, secret: str | None) -> str:
    if not secret or not text:
        return text
    return text.replace(secret, "[REDACTED]")


def _parse_retry_delay_seconds(err_text: str) -> float | None:
    m = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", err_text)
    if not m:
        m = re.search(r"retry in (\d+(?:\.\d+)?)s", err_text, re.IGNORECASE)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None


_AUTH_STATUS_RE = re.compile(
    r"(?:^|\b(?:http(?:/\d\.\d)?|status(?:_code)?|code|error)\s*[:=]?\s*)(401|403)\b|\b(401|403)\s+(?:unauthorized|forbidden|permission_denied|unauthenticated)\b",
    re.IGNORECASE,
)
_SERVER_STATUS_RE = re.compile(
    r"(?:^|\b(?:http(?:/\d\.\d)?|status(?:_code)?|code|error)\s*[:=]?\s*)(500|502|503|504)\b|\b(500|502|503|504)\s+(?:internal|bad\s+gateway|service\s+unavailable|gateway\s+timeout|unavailable)\b",
    re.IGNORECASE,
)


def classify_gemini_error(exc: Exception) -> tuple[str, bool, float | None, str, int]:
    """Classify a Gemini provider exception into (code, retryable, retry_delay_s, safe_message, http_status).

    Never returns raw provider text, API keys, or stack traces in safe_message.
    """
    err_text = str(exc or "")
    low = err_text.lower()
    retry_delay = _parse_retry_delay_seconds(err_text)
    exc_name = type(exc).__name__.lower()
    status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    status_int = int(status_code) if isinstance(status_code, int) else None

    # 1. Invalid API credentials -> fail fast
    if (
        status_int in (401, 403)
        or any(
            tok in low
            for tok in ("api_key_invalid", "api key not valid", "unauthenticated", "permission_denied", "invalid api key")
        )
        or bool(_AUTH_STATUS_RE.search(err_text))
    ):
        return (
            "LLM_AUTH_ERROR",
            False,
            None,
            "Genie AI credentials could not be verified. Your cart and orders are safe—please try again later.",
            503,
        )

    # 2. Daily quota exhaustion -> fail fast (never sleep hours in a user request!)
    is_daily_quota = (
        "generaterequestsperday" in low
        or "requestsperday" in low
        or "per day limit" in low
        or "perday" in low
        or "daily limit" in low
        or ("429" in err_text and retry_delay is not None and retry_delay > MAX_REASONABLE_RETRY_DELAY_S)
    )
    if is_daily_quota:
        return (
            "QUOTA_EXHAUSTED",
            False,
            retry_delay,
            "Genie AI has reached today's usage quota. Your cart and orders are safe—no order was placed. Please try again after the quota resets.",
            503,
        )

    # 3. Billing / quota configuration error -> fail fast
    is_billing_or_config = (
        "billing" in low
        or ("limit: 0" in low)
        or ("quotavalue': '0'" in low)
        or ('"quotavalue": "0"' in low)
        or ("quota" in low and "disabled" in low)
        or ("check your plan" in low and "perday" not in low and retry_delay is None and "per minute" not in low)
    )
    if is_billing_or_config:
        return (
            "QUOTA_CONFIG_ERROR",
            False,
            None,
            "Genie AI quota or billing configuration needs attention. Your cart and orders are safe—no order was placed.",
            503,
        )

    # 4. Temporary requests-per-minute rate limit (429) -> bounded retry
    if "429" in err_text or "resource_exhausted" in low or "rate limit" in low or "per minute" in low:
        return (
            "RATE_LIMITED",
            True,
            retry_delay,
            "Genie AI is temporarily busy due to rate limits. Your cart and orders are safe—no order was placed. Please retry in a moment.",
            429,
        )

    # 5. Network timeouts -> bounded retry
    if (
        isinstance(exc, (TimeoutError, asyncio.TimeoutError))
        or "timeout" in exc_name
        or "deadline_exceeded" in low
        or "timed out" in low
    ):
        return (
            "LLM_TIMEOUT",
            True,
            None,
            "Genie AI timed out while responding. Your cart and orders are safe—no order was placed. Please retry.",
            504,
        )

    # 6. Temporary 5xx / network outages -> bounded retry
    if (
        status_int in (500, 502, 503, 504)
        or isinstance(exc, ConnectionError)
        or any(k in exc_name for k in ("connecterror", "remoteprotocolerror", "networkerror"))
        or bool(_SERVER_STATUS_RE.search(err_text))
        or any(tok in low for tok in ("unavailable", "internal server error", "service unavailable", "bad gateway", "connection reset"))
    ):
        return (
            "LLM_UNAVAILABLE",
            True,
            None,
            "Genie AI is temporarily unavailable. Your cart and orders are safe—no order was placed. Please retry.",
            503,
        )

    # 7. Fallback unclassified provider error -> fail fast with sanitized message
    return (
        "LLM_ERROR",
        False,
        None,
        "Genie AI encountered a temporary error. Your cart and orders are safe—no order was placed. Please retry.",
        503,
    )


def _parse_gemini_response(response: Any) -> ModelTurnOutput:
    """Safely parse a Gemini response, raising sanitized LLM_BAD_RESPONSE on malformed payloads."""
    if response is None:
        raise DomainPolicyError(
            "LLM_BAD_RESPONSE",
            "Genie AI returned an unexpected empty response. Your cart and orders are safe—no order was placed. Please retry.",
            status_code=502,
        )
    try:
        calls: list[ModelFunctionCall] = []
        raw_calls = getattr(response, "function_calls", None)
        if raw_calls:
            for fc in raw_calls:
                name = getattr(fc, "name", None)
                if not isinstance(name, str) or not name.strip():
                    raise ValueError("Missing function call name")
                raw_args = getattr(fc, "args", None)
                if raw_args is not None and not isinstance(raw_args, dict):
                    raise TypeError("Malformed function call args")
                calls.append(
                    ModelFunctionCall(
                        name=name.strip(),
                        args=dict(raw_args or {}),
                        call_id=getattr(fc, "id", None),
                    )
                )

        raw_content = None
        candidates = getattr(response, "candidates", None)
        if candidates and candidates[0].content:
            raw_content = candidates[0].content

        usage = getattr(response, "usage_metadata", None)
        in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
        out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        safe_text = "" if calls else _extract_non_thought_text(response)
    except (AttributeError, IndexError, TypeError, ValueError) as exc:
        logger.warning("Malformed Gemini response payload: %s", type(exc).__name__)
        raise DomainPolicyError(
            "LLM_BAD_RESPONSE",
            "Genie AI returned an unexpected response. Your cart and orders are safe—no order was placed. Please retry.",
            status_code=502,
        ) from exc

    return ModelTurnOutput(
        text=safe_text,
        function_calls=calls,
        raw_content=raw_content,
        input_tokens=in_tok,
        output_tokens=out_tok,
    )


async def _default_gemini_caller(
    contents: list[types.Content],
    system_instruction: str,
    tools: list[types.Tool],
) -> ModelTurnOutput:
    settings = get_settings()
    if not settings.gemini_api_key:
        raise DomainPolicyError(
            "GEMINI_API_KEY_MISSING",
            "Genie AI is not configured right now. Your cart and orders are safe—please try again later.",
            status_code=503,
        )

    global _TRUSTSTORE_INJECTED
    if not _TRUSTSTORE_INJECTED:
        try:
            import truststore
            truststore.inject_into_ssl()
        except ImportError:
            pass
        _TRUSTSTORE_INJECTED = True

    client_factory = genai.Client
    key_hash = hashlib.sha256(settings.gemini_api_key.encode("utf-8")).hexdigest()[:16]
    cache_key = (key_hash, id(client_factory))
    client = _CLIENT_CACHE.get(cache_key)
    if client is None:
        if len(_CLIENT_CACHE) >= _CLIENT_CACHE_MAX:
            _CLIENT_CACHE.clear()
        client = client_factory(
            api_key=settings.gemini_api_key,
            http_options={"timeout": 45000},
        )
        _CLIENT_CACHE[cache_key] = client

    response = None
    for attempt in range(MAX_GEMINI_ATTEMPTS):
        try:
            response = await client.aio.models.generate_content(
                model=settings.gemini_model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    tools=tools,
                    temperature=0.2,
                ),
            )
            break
        except Exception as exc:
            code, retryable, retry_delay, safe_msg, http_status = classify_gemini_error(exc)
            sanitized_log = _redact_secret(str(exc), settings.gemini_api_key)[:500]
            logger.warning(
                "Gemini error classified=%s retryable=%s attempt=%d/%d detail=%s",
                code,
                retryable,
                attempt + 1,
                MAX_GEMINI_ATTEMPTS,
                sanitized_log,
            )

            if (not retryable) or (attempt == MAX_GEMINI_ATTEMPTS - 1):
                details: dict[str, Any] = {"retryable": retryable}
                if retry_delay is not None and code == "RATE_LIMITED":
                    details["retry_after_seconds"] = min(round(retry_delay, 1), MAX_SINGLE_SLEEP_S)
                elif retry_delay is not None and code == "QUOTA_EXHAUSTED":
                    details["retry_after_seconds"] = int(round(retry_delay))
                raise DomainPolicyError(
                    code,
                    safe_msg,
                    status_code=http_status,
                    details=details,
                ) from exc

            if code == "RATE_LIMITED":
                jitter = random.uniform(0.5, 2.0)
                base_wait = retry_delay if retry_delay is not None else 15.0
                wait_s = min(base_wait + jitter, MAX_SINGLE_SLEEP_S)
            else:
                jitter = random.uniform(0.0, 0.75)
                wait_s = min((2.0 * (2 ** attempt)) + jitter, MAX_SINGLE_SLEEP_S)
            await asyncio.sleep(wait_s)

    return _parse_gemini_response(response)


def _load_or_create_session(db: Session, user: User, session_id: uuid.UUID | None) -> AgentSession:
    if session_id is not None:
        session = db.scalar(
            select(AgentSession)
            .options(selectinload(AgentSession.messages))
            .where(AgentSession.id == session_id, AgentSession.user_id == user.id)
            .execution_options(populate_existing=True)
        )
        if not session:
            raise DomainPolicyError("SESSION_NOT_FOUND", "Conversation session not found.", status_code=404)
        return session

    session = AgentSession(user_id=user.id, active_constraints={})
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def _build_pending_preview(db: Session, user: User, conf_id: uuid.UUID | None) -> OrderPreviewOut | None:
    if not conf_id:
        return None
    conf = db.get(OrderConfirmation, conf_id)
    if not conf:
        return None
    return commerce.build_preview_out_from_confirmation(db, user, conf)


def _build_history_contents(session: AgentSession, new_user_message: str) -> list[types.Content]:
    contents: list[types.Content] = []
    # Include recent conversation turns for multi-turn memory
    recent = (session.messages or [])[-14:]
    for msg in recent:
        role = "user" if msg.role == "user" else "model"
        contents.append(types.Content(role=role, parts=[types.Part.from_text(text=msg.content)]))
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=new_user_message)]))
    return contents


async def stream_agent_turn(
    db: Session,
    user: User,
    *,
    message: str,
    session_id: uuid.UUID | None = None,
    model_caller: ModelCaller | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Run one conversational turn, yielding real-time status, tool trace, and final result events."""
    t_start = time.perf_counter()
    session = _load_or_create_session(db, user, session_id)
    prior_constraints = ParsedConstraints.from_dict(session.active_constraints)
    turn_constraints = extract_constraints(message)
    parsed_constraints = merge_constraints(prior_constraints, turn_constraints)
    session.active_constraints = parsed_constraints.to_dict()
    cart_before = commerce.view_cart(
        db,
        user,
        max_budget=parsed_constraints.max_budget,
        budget_strict=parsed_constraints.budget_strict,
        max_eta=parsed_constraints.max_eta,
    )
    prior_preview = _build_pending_preview(db, user, session.pending_confirmation_id)

    yield {"event": "status", "data": {"label": "Understanding request", "session_id": str(session.id)}}

    state = AgentExecutionState(
        user=user,
        session=session,
        user_message=message,
        prior_pending_confirmation_id=prior_preview.confirmation_id if prior_preview else None,
        parsed_constraints=parsed_constraints,
        latest_preview=prior_preview,
    )

    system_instruction = build_system_instruction(
        user, cart_before, prior_preview, active_constraints=parsed_constraints.to_dict()
    )
    tools = build_gemini_tools()
    contents = _build_history_contents(session, message)
    caller = model_caller or _default_gemini_caller

    total_in = 0
    total_out = 0
    llm_latency_ms = 0
    final_reply = ""

    for _round in range(MAX_TOOL_ROUNDS):
        t_llm = time.perf_counter()
        turn_out: ModelTurnOutput = await caller(contents, system_instruction, tools)
        llm_latency_ms += int((time.perf_counter() - t_llm) * 1000)
        total_in += turn_out.input_tokens
        total_out += turn_out.output_tokens

        if not turn_out.function_calls:
            final_reply = (turn_out.text or "").strip()
            break

        # Append model's tool-call turn to contents
        if turn_out.raw_content is not None:
            contents.append(turn_out.raw_content)
        else:
            fc_parts = [
                types.Part.from_function_call(name=fc.name, args=fc.args)
                for fc in turn_out.function_calls
            ]
            contents.append(types.Content(role="model", parts=fc_parts))

        response_parts: list[types.Part] = []
        for fc in turn_out.function_calls:
            label = TOOL_STATUS_LABELS.get(fc.name, f"Running {fc.name}")
            yield {"event": "status", "data": {"label": label}}
            yield {"event": "tool_call", "data": {"tool_name": fc.name, "args": _sanitize_args(fc.args)}}

            tool_result = execute_agent_tool(db, state, fc.name, fc.args)
            last_trace = state.traces[-1]
            yield {"event": "tool_result", "data": last_trace.model_dump(mode="json")}

            response_parts.append(
                types.Part.from_function_response(
                    name=fc.name,
                    response={"result": tool_result},
                    id=fc.call_id,
                )
            )
        contents.append(types.Content(role="user", parts=response_parts))
    else:
        final_reply = "I reached the maximum number of tool steps for this request. Please clarify or try a simpler instruction."

    if not final_reply:
        final_reply = "Done! Let me know what you'd like to do next."

    # Deterministic policy advisory for bulk requests (>=10 items) when model omits >₹2,000 rule
    final_reply = append_bulk_order_policy_note(
        message,
        final_reply,
        default_budget=user.profile.default_budget,
        placed_order=state.placed_order,
    )

    latency_ms = int((time.perf_counter() - t_start) * 1000)
    timing = AgentTimingOut(
        llm_latency_ms=llm_latency_ms,
        tool_latency_ms=state.tool_latency_ms,
        total_latency_ms=latency_ms,
        tool_call_count=len(state.traces),
        cache_hits=state.cache_hits,
    )
    token_usage = TokenUsageOut(
        input_tokens=total_in,
        output_tokens=total_out,
        total_tokens=total_in + total_out,
        estimated_cost_usd=_estimate_cost(total_in, total_out, get_settings().gemini_model),
    )

    # Persist conversation turns in DB
    db.add(AgentMessage(session_id=session.id, role="user", content=message, tool_traces=[], token_usage={}))
    db.add(
        AgentMessage(
            session_id=session.id,
            role="assistant",
            content=final_reply,
            tool_traces=[t.model_dump(mode="json") for t in state.traces],
            token_usage=token_usage.model_dump(mode="json"),
        )
    )
    db.commit()

    cart_after = commerce.view_cart(
        db,
        user,
        max_budget=parsed_constraints.max_budget,
        budget_strict=parsed_constraints.budget_strict,
        max_eta=parsed_constraints.max_eta,
    )
    active_preview = state.latest_preview
    if state.placed_order is not None:
        active_preview = None
    elif state.session.pending_confirmation_id != (active_preview.confirmation_id if active_preview else None):
        active_preview = _build_pending_preview(db, user, state.session.pending_confirmation_id)

    payload = AgentChatResponse(
        session_id=session.id,
        reply=final_reply,
        tool_traces=state.traces,
        cart=cart_after,
        pending_confirmation=active_preview,
        placed_order=state.placed_order,
        recommended_dishes=state.recommended_dishes,
        active_constraints=parsed_constraints.to_dict(),
        token_usage=token_usage,
        timing=timing,
        latency_ms=latency_ms,
    )

    # Stream reply text chunks followed by final structured payload
    words = final_reply.split(" ")
    chunk_size = 8
    for i in range(0, len(words), chunk_size):
        chunk = " ".join(words[i : i + chunk_size])
        if i + chunk_size < len(words):
            chunk += " "
        yield {"event": "delta", "data": {"text": chunk}}

    yield {"event": "done", "data": payload.model_dump(mode="json")}


async def run_agent_turn(
    db: Session,
    user: User,
    *,
    message: str,
    session_id: uuid.UUID | None = None,
    model_caller: ModelCaller | None = None,
) -> AgentChatResponse:
    """Run one conversational turn and return the final structured AgentChatResponse."""
    final_data: dict[str, Any] | None = None
    async for ev in stream_agent_turn(
        db,
        user,
        message=message,
        session_id=session_id,
        model_caller=model_caller,
    ):
        if ev["event"] == "done":
            final_data = ev["data"]
    if final_data is None:
        raise DomainPolicyError(
            "AGENT_ERROR",
            "Genie AI did not produce a final response. Please retry.",
            status_code=500,
        )
    return AgentChatResponse.model_validate(final_data)


def format_sse_event(event_name: str, data: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(data, default=str)}\n\n"
