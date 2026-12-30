"""Process-local sliding-window API throttling for SIGNAL's single-instance free deployment."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
import math
import threading
import time
from typing import Callable

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.core.config import settings
from app.core.security import decode_access_token


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    remaining: int
    retry_after: int


class SlidingWindowRateLimiter:
    def __init__(
        self,
        *,
        window_seconds: int = 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if window_seconds < 1:
            raise ValueError("Rate-limit window must be positive.")
        self.window_seconds = window_seconds
        self.clock = clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._last_cleanup = 0.0
        self._lock = threading.Lock()

    def consume(self, key: str, limit: int) -> RateLimitDecision:
        if limit < 1:
            raise ValueError("Rate limit must be positive.")

        now = self.clock()
        cutoff = now - self.window_seconds
        with self._lock:
            # Reclaim inactive principals periodically. Keep the active key's
            # deque referenced so this request can safely append after cleanup.
            if now - self._last_cleanup >= self.window_seconds:
                empty_keys: list[str] = []
                for existing_key, bucket in self._events.items():
                    while bucket and bucket[0] <= cutoff:
                        bucket.popleft()
                    if not bucket and existing_key != key:
                        empty_keys.append(existing_key)
                for existing_key in empty_keys:
                    self._events.pop(existing_key, None)
                self._last_cleanup = now

            events = self._events[key]
            while events and events[0] <= cutoff:
                events.popleft()

            if len(events) >= limit:
                retry_after = max(
                    1,
                    math.ceil(self.window_seconds - (now - events[0])),
                )
                return RateLimitDecision(False, 0, retry_after)

            events.append(now)
            return RateLimitDecision(True, limit - len(events), 0)


class RateLimitMiddleware(BaseHTTPMiddleware):
    AUTH_PATHS = {
        "/auth/login", "/auth/register", "/auth/verify-email",
        "/auth/resend-verification", "/auth/password-reset/request",
        "/auth/password-reset/confirm",
    }
    EXEMPT_PATHS = {"/health"}

    def __init__(
        self,
        app,
        *,
        api_limit: int | None = None,
        auth_limit: int | None = None,
        window_seconds: int = 60,
    ) -> None:
        super().__init__(app)
        self.api_limit = (
            settings.API_RATE_LIMIT_PER_MINUTE if api_limit is None else api_limit
        )
        self.auth_limit = (
            settings.AUTH_RATE_LIMIT_PER_MINUTE if auth_limit is None else auth_limit
        )
        if self.api_limit < 1 or self.auth_limit < 1:
            raise ValueError("Configured rate limits must be positive.")
        self.limiter = SlidingWindowRateLimiter(window_seconds=window_seconds)

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        path = request.url.path
        if request.method == "OPTIONS" or path in self.EXEMPT_PATHS:
            return await call_next(request)

        is_auth = path in self.AUTH_PATHS
        limit = self.auth_limit if is_auth else self.api_limit
        client_ip = request.client.host if request.client else "unknown"
        principal = f"ip:{client_ip}"

        # Login and registration remain IP-limited. Other endpoints use the
        # verified JWT subject when available, so token changes do not reset it.
        if not is_auth:
            authorization = request.headers.get("authorization", "")
            scheme, _, token = authorization.partition(" ")
            if scheme.casefold() == "bearer" and token.strip():
                try:
                    principal = f"user:{decode_access_token(token.strip())}"
                except Exception:
                    pass

        bucket = "auth" if is_auth else "api"
        decision = self.limiter.consume(f"{bucket}:{principal}", limit)
        headers = {
            "X-RateLimit-Limit": str(limit),
            "X-RateLimit-Remaining": str(decision.remaining),
        }
        if not decision.allowed:
            headers["Retry-After"] = str(decision.retry_after)
            headers["X-RateLimit-Reset-After"] = str(decision.retry_after)
            return JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded. Retry after the indicated window."},
                headers=headers,
            )

        response = await call_next(request)
        response.headers.update(headers)
        return response
