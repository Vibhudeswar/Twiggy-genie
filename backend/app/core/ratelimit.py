"""Lightweight pure-ASGI sliding-window rate limiter and security headers middleware."""

from collections import defaultdict, deque
import threading
import time

from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

DEFAULT_RULES: dict[str, tuple[int, int]] = {
    "/api/auth/login": (30, 60),
    "/api/auth/register": (30, 60),
    "/api/eval/token": (60, 60),
    "/api/agent/chat": (30, 60),
    "/api/agent/chat/stream": (30, 60),
    "/api/cart/items": (60, 60),
    "/api/orders": (30, 60),
    "/mcp": (120, 60),
}
_PRUNE_INTERVAL = 256
_MAX_BUCKET_TTL_S = 300.0


class RateLimiterStore:
    """Thread-safe in-memory sliding window request counter with periodic stale-bucket eviction."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._ops = 0

    def _prune_stale_locked(self, now: float) -> None:
        stale_keys = [
            key for key, q in self._buckets.items() if (not q) or (now - q[-1] > _MAX_BUCKET_TTL_S)
        ]
        for key in stale_keys:
            del self._buckets[key]

    def allow(self, key: str, path: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        bucket_key = (key, path)
        with self._lock:
            self._ops += 1
            if self._ops % _PRUNE_INTERVAL == 0 or len(self._buckets) > 2048:
                self._prune_stale_locked(now)
            q = self._buckets[bucket_key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= max_requests:
                retry_after = max(1, int(window_seconds - (now - q[0])))
                return False, retry_after
            q.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._ops = 0


rate_limit_store = RateLimiterStore()


class SecurityAndRateLimitMiddleware:
    """Pure-ASGI middleware adding standard security headers and route rate limiting."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        enabled: bool = True,
        rules: dict[str, tuple[int, int]] | None = None,
        trusted_proxy_hops: int = 1,
    ) -> None:
        self.app = app
        self.enabled = enabled
        self.rules = rules if rules is not None else DEFAULT_RULES
        self.trusted_proxy_hops = max(0, trusted_proxy_hops)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "").rstrip("/")
        if self.enabled and path in self.rules:
            headers = {k.lower(): v for k, v in scope.get("headers", [])}
            forwarded_raw = headers.get(b"x-forwarded-for", b"").decode("latin-1")
            hops = [h.strip() for h in forwarded_raw.split(",") if h.strip()]
            client = scope.get("client")
            if self.trusted_proxy_hops > 0 and hops:
                idx = -self.trusted_proxy_hops if len(hops) >= self.trusted_proxy_hops else 0
                client_ip = hops[idx]
            else:
                client_ip = client[0] if client else "unknown"
            limit, window = self.rules[path]
            allowed, retry_after = rate_limit_store.allow(client_ip, path, limit, window)
            if not allowed:
                resp = JSONResponse(
                    status_code=429,
                    content={
                        "detail": {
                            "code": "RATE_LIMITED",
                            "message": f"Too many requests. Please retry in {retry_after}s.",
                        }
                    },
                    headers={"Retry-After": str(retry_after)},
                )
                await resp(scope, receive, send)
                return

        is_docs_route = path in ("/docs", "/redoc", "/openapi.json")
        is_https = scope.get("scheme") == "https"

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                raw_headers = list(message.get("headers", []))
                raw_headers.extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"x-frame-options", b"DENY"),
                        (b"referrer-policy", b"strict-origin-when-cross-origin"),
                    ]
                )
                if not is_docs_route:
                    raw_headers.append(
                        (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'")
                    )
                if is_https:
                    raw_headers.append(
                        (b"strict-transport-security", b"max-age=31536000; includeSubDomains")
                    )
                message["headers"] = raw_headers
            await send(message)

        await self.app(scope, receive, send_with_headers)
