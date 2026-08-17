import time
from typing import Optional, Callable, Any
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
        authenticator: Optional[Any] = None,
        key_func: Optional[Callable[[Request], str]] = None
    ):
        super().__init__(app)
        self.limiter = limiter
        self.capacity = float(capacity)
        self.refill_rate = float(refill_rate)
        self.authenticator = authenticator
        self.key_func = key_func or self._default_extract_key

    @staticmethod
    def _default_extract_key(request: Request) -> str:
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
        capacity = self.capacity
        refill_rate = self.refill_rate
        client_key = self.key_func(request)

        # Dynamic Auth Check: Look up API Key in PostgreSQL / Local LRU Cache if present
        api_key = request.headers.get("x-api-key") or request.headers.get("X-API-Key")
        if self.authenticator and api_key:
            auth_info = await self.authenticator.authenticate_key(api_key)
            if auth_info:
                capacity = float(auth_info["capacity"])
                refill_rate = float(auth_info["refill_rate"])
                client_key = f"api_key:{api_key}"

        # Support both async Redis limiters and sync in-memory limiters
        if hasattr(self.limiter, "allow_request_async"):
            try:
                is_allowed, remaining, reset_time = await self.limiter.allow_request_async(
                    key=client_key,
                    tokens=1.0,
                    capacity=capacity,
                    refill_rate=refill_rate
                )
            except TypeError:
                is_allowed, remaining, reset_time = await self.limiter.allow_request_async(client_key, 1.0)
        else:
            is_allowed, remaining, reset_time = self.limiter.allow_request(client_key, 1.0)

        headers = build_rate_limit_headers(
            limit=capacity,
            remaining=remaining,
            reset_time=reset_time,
            is_allowed=is_allowed
        )

        if not is_allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too Many Requests. Rate limit exceeded."},
                headers=headers
            )

        response = await call_next(request)
        for header_name, header_value in headers.items():
            response.headers[header_name] = header_value

        return response

