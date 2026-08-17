import time
from typing import Optional, Callable
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response, JSONResponse

from src.core.base import AbstractRateLimiter
from src.middleware.header_builder import build_rate_limit_headers


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Starlette ASGI Middleware intercepting incoming HTTP requests before reaching API handlers.
    Enforces rate limits using a configured AbstractRateLimiter backend and decorates responses
    with standard RFC 6585 headers (X-RateLimit-*, Retry-After, 429 status code).
    """

    def __init__(
        self,
        app,
        limiter: AbstractRateLimiter,
        capacity: float = 100.0,
        refill_rate: float = 10.0,
        key_func: Optional[Callable[[Request], str]] = None
    ):
        """
        Initialize rate limiting middleware.

        Args:
            app: Starlette/FastAPI application instance.
            limiter: Rate limiter backend implementing AbstractRateLimiter interface.
            capacity: Maximum bucket capacity / quota allowed per client.
            refill_rate: Refill rate per second (for Token Bucket math).
            key_func: Optional custom callable to extract rate limit key from Request.
        """
        super().__init__(app)
        self.limiter = limiter
        self.capacity = float(capacity)
        self.refill_rate = float(refill_rate)
        self.key_func = key_func or self._default_extract_key

    @staticmethod
    def _default_extract_key(request: Request) -> str:
        """
        Default client key extractor strategy:
        1. X-API-Key HTTP Header (if present)
        2. X-Forwarded-For Header (if behind reverse proxy)
        3. Raw Client Host IP address
        """
        api_key = request.headers.get("x-api-key") or request.headers.get("X-API-Key")
        if api_key:
            return f"api_key:{api_key}"

        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            client_ip = forwarded_for.split(",")[0].strip()
            return f"ip:{client_ip}"

        client_ip = request.client.host if request.client else "127.0.0.1"
        return f"ip:{client_ip}"

    async def dispatch(self, request: Request, call_next) -> Response:
        client_key = self.key_func(request)

        # Support both async Redis limiters and sync in-memory limiters
        if hasattr(self.limiter, "allow_request_async"):
            is_allowed, remaining, reset_time = await self.limiter.allow_request_async(client_key)
        else:
            is_allowed, remaining, reset_time = self.limiter.allow_request(client_key)

        headers = build_rate_limit_headers(
            limit=self.capacity,
            remaining=remaining,
            reset_time=reset_time,
            is_allowed=is_allowed
        )

        # Quota exceeded -> Return HTTP 429 Too Many Requests
        if not is_allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too Many Requests. Rate limit exceeded."},
                headers=headers
            )

        # Request allowed -> Forward to downstream handler and attach rate limit headers
        response = await call_next(request)
        for header_name, header_value in headers.items():
            response.headers[header_name] = header_value

        return response
