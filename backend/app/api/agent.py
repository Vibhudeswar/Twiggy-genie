"""Genie AI Agent REST and SSE streaming endpoints."""

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.agent.orchestrator import format_sse_event, run_agent_turn, stream_agent_turn
from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.agent import AgentSession
from app.models.user import User
from app.schemas.agent import AgentChatRequest, AgentChatResponse, AgentSessionOut
from app.services.policy import DomainPolicyError

router = APIRouter(prefix="/api/agent", tags=["agent"])
logger = logging.getLogger("twiggy_genie.agent")


@router.post("/chat", response_model=AgentChatResponse)
async def chat(
    payload: AgentChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentChatResponse:
    """Execute one conversational turn with Genie AI Agent."""
    return await run_agent_turn(
        db,
        current_user,
        message=payload.message,
        session_id=payload.session_id,
    )


@router.post("/chat/stream")
async def chat_stream(
    payload: AgentChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Stream real-time status stages, tool traces, text deltas, and final cart/order state via SSE."""

    async def event_generator():
        try:
            async for ev in stream_agent_turn(
                db,
                current_user,
                message=payload.message,
                session_id=payload.session_id,
            ):
                yield format_sse_event(ev["event"], ev["data"])
        except DomainPolicyError as exc:
            yield format_sse_event(
                "error",
                {"code": exc.code, "message": exc.message, "details": exc.details},
            )
        except Exception as exc:
            logger.exception("Unhandled error in SSE agent stream", exc_info=exc)
            yield format_sse_event(
                "error",
                {"code": "AGENT_ERROR", "message": "An internal error occurred while processing your request."},
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/sessions", response_model=list[AgentSessionOut])
def list_sessions(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AgentSession]:
    """List agent conversation sessions belonging strictly to the authenticated user."""
    sessions = db.scalars(
        select(AgentSession)
        .options(selectinload(AgentSession.messages))
        .where(AgentSession.user_id == current_user.id)
        .order_by(AgentSession.updated_at.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return list(sessions)


@router.get("/sessions/{session_id}", response_model=AgentSessionOut)
def get_session(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentSession:
    """Retrieve one user-owned conversation session and message history."""
    session = db.scalar(
        select(AgentSession)
        .options(selectinload(AgentSession.messages))
        .where(AgentSession.id == session_id, AgentSession.user_id == current_user.id)
    )
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "SESSION_NOT_FOUND", "message": "Session not found."},
        )
    return session
