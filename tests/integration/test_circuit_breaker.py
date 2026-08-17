import time
import pytest
import redis.exceptions as redis_exc
from src.core.base import AbstractRateLimiter
from src.services.circuit_breaker import RateLimiterCircuitBreaker



class FailingRateLimiter(AbstractRateLimiter):
    """Mock rate limiter that raises Redis connection error to simulate infrastructure outage."""
    def allow_request(self, key: str = "default", tokens: float = 1.0):
        raise redis_exc.ConnectionError("Simulated Redis network failure")

    async def allow_request_async(self, key: str = "default", tokens: float = 1.0):
        raise redis_exc.ConnectionError("Simulated Redis network failure")


@pytest.mark.asyncio
async def test_circuit_breaker_fail_open():
    """Verify Fail-Open policy permits traffic during Redis outage."""
    failing_limiter = FailingRateLimiter()
    cb = RateLimiterCircuitBreaker(
        limiter=failing_limiter,
        mode="FAIL_OPEN",
        failure_threshold=2,
        recovery_timeout=1.0
    )

    assert cb.state == "CLOSED"

    # Request 1 fails -> Fail-Open allows
    is_allowed, remaining, _ = await cb.allow_request_async("user_1")
    assert is_allowed is True
    assert remaining == 100.0

    # Request 2 fails -> Trips circuit state to OPEN
    is_allowed, remaining, _ = await cb.allow_request_async("user_1")
    assert is_allowed is True
    assert cb.state == "OPEN"


@pytest.mark.asyncio
async def test_circuit_breaker_fail_closed():
    """Verify Fail-Closed policy blocks traffic during Redis outage."""
    failing_limiter = FailingRateLimiter()
    cb = RateLimiterCircuitBreaker(
        limiter=failing_limiter,
        mode="FAIL_CLOSED",
        failure_threshold=2,
        recovery_timeout=1.0
    )

    is_allowed, remaining, _ = await cb.allow_request_async("user_1")
    assert is_allowed is False
    assert remaining == 0.0


class RecoverableRateLimiter(AbstractRateLimiter):
    """Mock rate limiter whose failure status can be toggled to test circuit recovery."""
    def __init__(self):
        self.should_fail = True

    async def allow_request_async(self, key: str = "default", tokens: float = 1.0):
        if self.should_fail:
            raise redis_exc.ConnectionError("Simulated Redis network failure")
        return True, 5.0, time.time() + 60.0

    def allow_request(self, key: str = "default", tokens: float = 1.0):
        if self.should_fail:
            raise redis_exc.ConnectionError("Simulated Redis network failure")
        return True, 5.0, time.time() + 60.0


@pytest.mark.asyncio
async def test_circuit_breaker_state_transitions():
    """Verify circuit state machine transitions: CLOSED -> OPEN -> HALF_OPEN -> CLOSED."""
    import asyncio
    limiter = RecoverableRateLimiter()
    cb = RateLimiterCircuitBreaker(
        limiter=limiter,
        mode="FAIL_OPEN",
        failure_threshold=2,
        recovery_timeout=0.1
    )

    assert cb.state == "CLOSED"

    # Fail twice -> trip circuit state to OPEN
    await cb.allow_request_async("user_1")
    await cb.allow_request_async("user_1")
    assert cb.state == "OPEN"

    # Sleep past recovery timeout
    await asyncio.sleep(0.15)

    # Restore mock Redis connection
    limiter.should_fail = False

    # Probing call transitions through HALF_OPEN -> CLOSED on success
    allowed, remaining, _ = await cb.allow_request_async("user_1")
    assert allowed is True
    assert cb.state == "CLOSED"


@pytest.mark.asyncio
async def test_circuit_breaker_middleware_integration():
    """Verify FastAPI Gateway Middleware handles Redis outage via Circuit Breaker Fail-Open."""
    import httpx
    from fastapi import FastAPI
    from src.middleware.rate_limit_middleware import RateLimitMiddleware

    failing_limiter = FailingRateLimiter()
    cb = RateLimiterCircuitBreaker(limiter=failing_limiter, mode="FAIL_OPEN")

    test_app = FastAPI()
    test_app.add_middleware(RateLimitMiddleware, limiter=cb, capacity=10.0, refill_rate=1.0)

    @test_app.get("/test")
    async def test_endpoint():
        return {"status": "ok"}

    transport = httpx.ASGITransport(app=test_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/test")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}

