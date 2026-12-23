"""Main FastAPI application factory hosting REST APIs and remote Streamable HTTP MCP server."""

from contextlib import asynccontextmanager
import logging

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api import agent, auth, cart, eval as eval_api, orders, profile, restaurants
from app.core.config import get_settings
from app.core.database import get_db
from app.core.ratelimit import SecurityAndRateLimitMiddleware
from app.core.security import TokenError, decode_access_token
from app.mcp.server import build_mcp_asgi_app, mcp_server
from app.services.policy import DomainPolicyError

logger = logging.getLogger("twiggy_genie")


class MCPBearerGateMiddleware:
    """Pure-ASGI pre-check on /mcp returning spec-compliant 401 JSONResponse for bad tokens."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path", "").rstrip("/") == "/mcp":
            headers = {k.lower(): v for k, v in scope.get("headers", [])}
            auth_header = headers.get(b"authorization", b"").decode("latin-1")
            if not auth_header.lower().startswith("bearer "):
                resp = JSONResponse(
                    {"error": "invalid_token", "error_description": "Authentication required"},
                    status_code=401,
                    headers={"WWW-Authenticate": 'Bearer realm="mcp"'},
                )
                await resp(scope, receive, send)
                return
            token = auth_header[7:].strip()
            try:
                decode_access_token(token)
            except TokenError as exc:
                safe_msg = exc.message.replace('"', "").replace("\r", "").replace("\n", "")
                resp = JSONResponse(
                    {"error": "invalid_token", "error_description": safe_msg},
                    status_code=401,
                    headers={"WWW-Authenticate": f'Bearer error="invalid_token", error_description="{safe_msg}"'},
                )
                await resp(scope, receive, send)
                return
        await self.app(scope, receive, send)


def create_app() -> FastAPI:
    """Create a fresh FastAPI application instance with a fresh MCP session manager."""
    settings = get_settings()
    mcp_asgi_app = build_mcp_asgi_app()
    session_manager = mcp_server.session_manager

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with session_manager.run():
            yield

    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="Twiggy Genie — Commerce API, Remote MCP Server, and Genie AI Agent",
        lifespan=lifespan,
    )

    application.add_middleware(MCPBearerGateMiddleware)
    application.add_middleware(
        SecurityAndRateLimitMiddleware,
        enabled=settings.rate_limit_enabled,
        trusted_proxy_hops=settings.trusted_proxy_hops,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Accept", "Mcp-Session-Id", "Last-Event-ID"],
        expose_headers=["Mcp-Session-Id"],
    )

    @application.exception_handler(DomainPolicyError)
    async def domain_policy_exception_handler(_request: Request, exc: DomainPolicyError) -> JSONResponse:
        """Return structured JSON errors for business and security policy rejections."""
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "detail": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
        )

    @application.exception_handler(SQLAlchemyError)
    async def db_exception_handler(_request: Request, exc: SQLAlchemyError) -> JSONResponse:
        """Return sanitized 503 response on database errors without leaking internals."""
        logger.exception("Database error encountered", exc_info=exc)
        return JSONResponse(
            status_code=503,
            content={
                "detail": {
                    "code": "DATABASE_UNAVAILABLE",
                    "message": "Database service is temporarily unavailable. Please retry.",
                }
            },
        )

    application.include_router(auth.router)
    application.include_router(profile.router)
    application.include_router(eval_api.router)
    application.include_router(restaurants.router)
    application.include_router(cart.router)
    application.include_router(orders.router)
    application.include_router(agent.router)

    @application.get("/health", tags=["system"])
    def health_check(db: Session = Depends(get_db)) -> JSONResponse:
        """Readiness check verifying database connectivity."""
        try:
            db.execute(text("SELECT 1"))
            return JSONResponse(status_code=200, content={"status": "ok", "service": "twiggy-genie", "database": "ok"})
        except SQLAlchemyError as exc:
            logger.exception("Health check DB ping failed", exc_info=exc)
            return JSONResponse(
                status_code=503,
                content={"status": "degraded", "service": "twiggy-genie", "database": "unavailable"},
            )

    application.mount("/", mcp_asgi_app)
    return application


app = create_app()
