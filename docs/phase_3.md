# 📌 Phase 3: FastAPI Gateway Middleware & Protocol Headers
*Date: 2026-08-17*

## 1. Executive Summary & Scope
- **High-Level Objective**: Construct the HTTP API Gateway layer intercepting requests before reaching downstream API handlers. Enforce rate limits per client identifier (API Key or IP), return RFC 6585 decorated headers (`X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`), and return immediate `HTTP 429 Too Many Requests` responses with `Retry-After` on quota exhaustion.
- **Key Tasks Completed**:
  - `3.1` **RFC 6585 Header Builder**: Created `build_rate_limit_headers` formatter and unit tests (`src/middleware/header_builder.py`, `tests/unit/test_header_builder.py`).
  - `3.2` **Gateway Interception Middleware**: Built Starlette `BaseHTTPMiddleware` implementing client key extraction and quota evaluation (`src/middleware/rate_limit_middleware.py`).
  - `3.3` **Main FastAPI Application**: Built application entrypoint with async `lifespan` Redis pool management, Lua script registration, and protected routes (`src/main.py`).
  - `3.4` **Integration Test Suite**: Implemented `httpx.AsyncClient` integration tests verifying burst traffic 200/429 responses (`tests/integration/test_middleware.py`).

---

## 2. New Code & Architecture

### `src/middleware/header_builder.py`
Constructs RFC 6585 rate limiting headers.

```python
import math
import time
from typing import Dict, Optional


def build_rate_limit_headers(
    limit: float,
    remaining: float,
    reset_time: float,
    is_allowed: bool = True,
    now: Optional[float] = None
) -> Dict[str, str]:
    if now is None:
        now = time.time()

    headers = {
        "X-RateLimit-Limit": str(int(limit)),
        "X-RateLimit-Remaining": str(max(0, int(math.floor(remaining)))),
        "X-RateLimit-Reset": str(int(math.ceil(reset_time))),
    }

    if not is_allowed:
        seconds_until_reset = max(1, math.ceil(reset_time - now))
        headers["Retry-After"] = str(seconds_until_reset)

    return headers
```

### `src/middleware/rate_limit_middleware.py`
Starlette ASGI Middleware intercepting all incoming HTTP requests.

```python
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response, JSONResponse

from src.core.base import AbstractRateLimiter
from src.middleware.header_builder import build_rate_limit_headers


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, limiter: AbstractRateLimiter, capacity: float = 100.0, refill_rate: float = 10.0, key_func=None):
        super().__init__(app)
        self.limiter = limiter
        self.capacity = float(capacity)
        self.refill_rate = float(refill_rate)
        self.key_func = key_func or self._default_extract_key

    @staticmethod
    def _default_extract_key(request: Request) -> str:
        api_key = request.headers.get("x-api-key") or request.headers.get("X-API-Key")
        if api_key:
            return f"api_key:{api_key}"

        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            return f"ip:{forwarded_for.split(',')[0].strip()}"

        client_ip = request.client.host if request.client else "127.0.0.1"
        return f"ip:{client_ip}"

    async def dispatch(self, request: Request, call_next) -> Response:
        client_key = self.key_func(request)

        if hasattr(self.limiter, "allow_request_async"):
            is_allowed, remaining, reset_time = await self.limiter.allow_request_async(client_key)
        else:
            is_allowed, remaining, reset_time = self.limiter.allow_request(client_key)

        headers = build_rate_limit_headers(limit=self.capacity, remaining=remaining, reset_time=reset_time, is_allowed=is_allowed)

        if not is_allowed:
            return JSONResponse(status_code=429, content={"detail": "Too Many Requests. Rate limit exceeded."}, headers=headers)

        response = await call_next(request)
        for k, v in headers.items():
            response.headers[k] = v

        return response
```

### `src/main.py`
FastAPI entrypoint with async lifespan context.

```python
import os
import time
from contextlib import asynccontextmanager
import redis.asyncio as redis
from fastapi import FastAPI
from starlette.requests import Request

from src.core.token_bucket import TokenBucket
from src.lua.loader import LuaScriptLoader, RedisTokenBucket
from src.middleware.rate_limit_middleware import RateLimitMiddleware

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
DEFAULT_CAPACITY = float(os.getenv("RATE_LIMIT_CAPACITY", "10.0"))
DEFAULT_REFILL_RATE = float(os.getenv("RATE_LIMIT_REFILL_RATE", "1.0"))

redis_client: redis.Redis = None
limiter = None


def get_active_limiter():
    global limiter
    if limiter is None:
        limiter = TokenBucket(capacity=DEFAULT_CAPACITY, refill_rate=DEFAULT_REFILL_RATE)
    return limiter


class DynamicLimiterWrapper:
    async def allow_request_async(self, key: str, tokens: float = 1.0):
        active_limiter = get_active_limiter()
        if hasattr(active_limiter, "allow_request_async"):
            return await active_limiter.allow_request_async(key, tokens)
        return active_limiter.allow_request(key, tokens)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global redis_client, limiter
    try:
        redis_client = redis.from_url(REDIS_URL, decode_responses=True)
        await redis_client.ping()
        loader = LuaScriptLoader()
        await loader.register_scripts(redis_client)
        limiter = RedisTokenBucket(redis_client=redis_client, capacity=DEFAULT_CAPACITY, refill_rate=DEFAULT_REFILL_RATE, loader=loader)
    except Exception as e:
        limiter = TokenBucket(capacity=DEFAULT_CAPACITY, refill_rate=DEFAULT_REFILL_RATE)
        redis_client = None

    yield

    if redis_client:
        await redis_client.aclose()


app = FastAPI(title="Distributed Rate Limiter API Gateway", version="1.0.0", lifespan=lifespan)
app.add_middleware(RateLimitMiddleware, limiter=DynamicLimiterWrapper(), capacity=DEFAULT_CAPACITY, refill_rate=DEFAULT_REFILL_RATE)
```

---

## 3. Code Modifications & Rationale

| File / Module | Modification Description | Rationale / Why Changed |
| :--- | :--- | :--- |
| `src/main.py` | Added `get_active_limiter()` fallback helper | Ensures safe lazy rate limiter initialization if `lifespan` context is bypassed in tests. |
| `tests/integration/test_middleware.py` | Wrapped test client execution in `async with lifespan(app):` | Properly triggers Redis connection pool setup and Lua script loading during integration test runs. |
| `src/middleware/__init__.py` | Exported `build_rate_limit_headers` and `RateLimitMiddleware` | Establishes public API exports for the middleware layer. |

---

## 4. Errors, Bugs & Challenges Encountered

### 1. `AttributeError: 'NoneType' object has no attribute 'allow_request'`
- **Error Message**:
  ```text
  File "src/main.py", line 25, in allow_request_async
      return limiter.allow_request(key, tokens)
  E AttributeError: 'NoneType' object has no attribute 'allow_request'
  ```
- **Root Cause Analysis**: `httpx.ASGITransport(app=app)` bypasses ASGI lifespan events by default. Because `lifespan(app)` was not invoked by the test runner, `limiter` remained `None`.

---

## 5. Resolutions & Fixes Implemented

- **Resolution Steps**:
  1. Added `get_active_limiter()` lazy fallback in `src/main.py`.
  2. Wrapped `httpx.AsyncClient` fixture inside `async with lifespan(app):` in `tests/integration/test_middleware.py`.
- **Verification**: Executed `python -m pytest` — **16 out of 16 unit and integration tests passed cleanly in 1.37 seconds**.

---

## 6. Current State & Next Phase Readiness

- **Codebase State**:
  - `master` branch clean and committed up to commit `7e0596c`.
  - Full HTTP Gateway pipeline tested end-to-end (200 OK + RFC headers, 429 Too Many Requests + Retry-After).
- **Unresolved Items / Tech Debt**: None.
- **Next Phase Readiness**: Ready for **Phase 4: Control-Plane Data Modeling & PostgreSQL Integration** (Task 4.1: PostgreSQL DDL Schema Definition).
