import os
import time
from typing import Optional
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
    """Delegates rate limiting evaluation to active global limiter (Redis or In-Memory)."""
    async def allow_request_async(
        self,
        key: str,
        tokens: float = 1.0,
        capacity: Optional[float] = None,
        refill_rate: Optional[float] = None
    ):
        active_limiter = get_active_limiter()
        if hasattr(active_limiter, "allow_request_async"):
            try:
                return await active_limiter.allow_request_async(key, tokens, capacity=capacity, refill_rate=refill_rate)
            except TypeError:
                return await active_limiter.allow_request_async(key, tokens)
        return active_limiter.allow_request(key, tokens)




@asynccontextmanager
async def lifespan(app: FastAPI):
    global redis_client, limiter

    # Startup: Connect to Redis, load atomic Lua scripts
    try:
        redis_client = redis.from_url(REDIS_URL, decode_responses=True)
        await redis_client.ping()

        loader = LuaScriptLoader()
        await loader.register_scripts(redis_client)

        limiter = RedisTokenBucket(
            redis_client=redis_client,
            capacity=DEFAULT_CAPACITY,
            refill_rate=DEFAULT_REFILL_RATE,
            loader=loader
        )
        print(f"[Gateway] Connected to Redis at {REDIS_URL}. Atomic Lua Engine active.")
    except Exception as e:
        print(f"[Gateway Warning] Could not connect to Redis ({e}). Falling back to pure Python TokenBucket.")
        limiter = TokenBucket(capacity=DEFAULT_CAPACITY, refill_rate=DEFAULT_REFILL_RATE)
        redis_client = None

    yield

    # Shutdown: Clean up connection pool
    if redis_client:
        await redis_client.aclose()
        print("[Gateway] Redis connection pool closed.")


app = FastAPI(
    title="Distributed Rate Limiter API Gateway",
    description="High-performance ASGI API Gateway Rate Limiter powered by Redis Lua scripts.",
    version="1.0.0",
    lifespan=lifespan
)

from src.db.database import async_session_factory
from src.services.key_authenticator import APIKeyAuthenticator

authenticator = APIKeyAuthenticator(session_factory=async_session_factory)

# Register Starlette Rate Limit Middleware with Control-Plane Authenticator
app.add_middleware(
    RateLimitMiddleware,
    limiter=DynamicLimiterWrapper(),
    capacity=DEFAULT_CAPACITY,
    refill_rate=DEFAULT_REFILL_RATE,
    authenticator=authenticator
)



@app.get("/")
async def root():
    return {
        "status": "online",
        "service": "Distributed Rate Limiter API Gateway",
        "version": "1.0.0"
    }


@app.get("/api/v1/health")
async def health_check():
    redis_status = "connected" if redis_client else "in_memory_fallback"
    return {
        "status": "healthy",
        "backend": redis_status,
        "capacity": DEFAULT_CAPACITY,
        "refill_rate": DEFAULT_REFILL_RATE
    }


@app.get("/api/v1/resource")
async def protected_resource(request: Request):
    return {
        "message": "Access granted to protected API resource",
        "timestamp": time.time(),
        "client": request.client.host if request.client else "unknown"
    }
