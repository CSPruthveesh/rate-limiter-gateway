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
