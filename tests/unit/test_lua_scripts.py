import asyncio
import pytest
import redis.asyncio as redis
from src.lua.loader import LuaScriptLoader, RedisTokenBucket, RedisSlidingWindowLog

REDIS_URL = "redis://localhost:6379/0"


@pytest.fixture
async def redis_client():
    client = redis.from_url(REDIS_URL, decode_responses=True)
    try:
        await client.ping()
        yield client
    finally:
        await client.flushdb()
        await client.aclose()


@pytest.mark.asyncio
async def test_redis_lua_token_bucket_basic(redis_client):
    """Verify basic quota enforcement for Redis Token Bucket Lua script."""
    loader = LuaScriptLoader()
    await loader.register_scripts(redis_client)

    bucket = RedisTokenBucket(
        redis_client=redis_client,
        capacity=5.0,
        refill_rate=0.01,
        loader=loader,
        key_prefix="test:tb:basic:"
    )

    # 5 allowed requests
    for _ in range(5):
        allowed, remaining, reset_time = await bucket.allow_request_async("user_1")
        assert allowed is True

    # 6th request rejected
    allowed, remaining, _ = await bucket.allow_request_async("user_1")
    assert allowed is False
    assert pytest.approx(remaining, abs=1e-3) == 0.0


@pytest.mark.asyncio
async def test_redis_lua_sliding_window_log_basic(redis_client):
    """Verify basic quota enforcement for Redis Sliding Window Log Lua script."""
    loader = LuaScriptLoader()
    await loader.register_scripts(redis_client)

    limiter = RedisSlidingWindowLog(
        redis_client=redis_client,
        window_seconds=10.0,
        max_limit=3,
        loader=loader,
        key_prefix="test:swl:basic:"
    )

    for _ in range(3):
        allowed, remaining, _ = await limiter.allow_request_async("user_1")
        assert allowed is True

    allowed, remaining, _ = await limiter.allow_request_async("user_1")
    assert allowed is False
    assert remaining == 0.0


@pytest.mark.asyncio
async def test_redis_lua_token_bucket_concurrency_100(redis_client):
    """
    Launch 100 concurrent async coroutines targeting a TokenBucket of capacity 10.
    Verify exact atomic quota enforcement (exactly 10 allowed, 90 denied).
    """
    loader = LuaScriptLoader()
    await loader.register_scripts(redis_client)

    bucket = RedisTokenBucket(
        redis_client=redis_client,
        capacity=10.0,
        refill_rate=0.0001,
        loader=loader,
        key_prefix="test:tb:concurrency:"
    )

    async def worker():
        return await bucket.allow_request_async("concurrent_user")

    # Launch 100 simultaneous coroutines
    tasks = [worker() for _ in range(100)]
    results = await asyncio.gather(*tasks)

    allowed_count = sum(1 for res in results if res[0] is True)
    denied_count = sum(1 for res in results if res[0] is False)

    assert len(results) == 100
    assert allowed_count == 10
    assert denied_count == 90


@pytest.mark.asyncio
async def test_redis_lua_noscript_fallback(redis_client):
    """Verify eval_script recovers cleanly if Redis script cache is flushed."""
    loader = LuaScriptLoader()
    await loader.register_scripts(redis_client)

    bucket = RedisTokenBucket(
        redis_client=redis_client,
        capacity=5.0,
        refill_rate=1.0,
        loader=loader,
        key_prefix="test:tb:flush:"
    )

    allowed, _, _ = await bucket.allow_request_async("user_1")
    assert allowed is True

    # Flush Redis Lua script cache
    await redis_client.script_flush()

    # Next request should trigger NoScriptError handling and succeed
    allowed, _, _ = await bucket.allow_request_async("user_1")
    assert allowed is True
