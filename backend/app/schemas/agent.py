"""Pydantic schemas for Genie AI Agent chat, streaming events, and tool traces."""

from datetime import datetime
from typing import Any
import uuid

from pydantic import BaseModel, Field

from app.schemas.commerce import CartOut, DishOut, OrderOut, OrderPreviewOut


class AgentChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: uuid.UUID | None = None


class ToolTraceOut(BaseModel):
    tool_name: str
    status: str  # "ok" | "blocked" | "error"
    summary: str
    args: dict[str, Any] = Field(default_factory=dict)
    duration_ms: int = 0


class TokenUsageOut(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0


class AgentTimingOut(BaseModel):
    llm_latency_ms: int = 0
    tool_latency_ms: int = 0
    total_latency_ms: int = 0
    tool_call_count: int = 0
    cache_hits: int = 0


class AgentChatResponse(BaseModel):
    session_id: uuid.UUID
    reply: str
    tool_traces: list[ToolTraceOut] = Field(default_factory=list)
    cart: CartOut
    pending_confirmation: OrderPreviewOut | None = None
    placed_order: OrderOut | None = None
    recommended_dishes: list[DishOut] = Field(default_factory=list)
    active_constraints: dict[str, Any] = Field(default_factory=dict)
    token_usage: TokenUsageOut = Field(default_factory=TokenUsageOut)
    timing: AgentTimingOut = Field(default_factory=AgentTimingOut)
    latency_ms: int = 0


class AgentMessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    tool_traces: list[dict[str, Any]] = Field(default_factory=list)
    token_usage: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime

    model_config = {"from_attributes": True}


class AgentSessionOut(BaseModel):
    id: uuid.UUID
    pending_confirmation_id: uuid.UUID | None = None
    messages: list[AgentMessageOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
