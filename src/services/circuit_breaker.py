import time
import logging
from typing import Tuple
import redis.exceptions as redis_exc
from src.core.base import AbstractRateLimiter

logger = logging.getLogger("gateway.circuit_breaker")


class RateLimiterCircuitBreaker(AbstractRateLimiter):
    """
    Fault-tolerant Circuit Breaker wrapper protecting the API Gateway against Redis outages.

    Modes:
      - FAIL_OPEN (Default): On Redis failure, log warning and allow request to protect availability.
      - FAIL_CLOSED: On Redis failure, log error and block request to protect downstream services.
    """

    def __init__(
        self,
        limiter: AbstractRateLimiter,
        mode: str = "FAIL_OPEN",
        failure_threshold: int = 3,
        recovery_timeout: float = 10.0
    ):
        """
        Initialize RateLimiterCircuitBreaker.

        Args:
            limiter: Target rate limiter instance (e.g. RedisTokenBucket).
            mode: 'FAIL_OPEN' or 'FAIL_CLOSED' resiliency policy.
            failure_threshold: Consecutive failures before tripping to OPEN.
            recovery_timeout: Seconds to remain OPEN before probing in HALF_OPEN.
        """
        self.limiter = limiter
        self.mode = mode.upper()
        if self.mode not in ("FAIL_OPEN", "FAIL_CLOSED"):
            raise ValueError("Mode must be 'FAIL_OPEN' or 'FAIL_CLOSED'")

        self.failure_threshold = int(failure_threshold)
        self.recovery_timeout = float(recovery_timeout)

        self._consecutive_failures = 0
        self._state = "CLOSED"  # States: CLOSED, OPEN, HALF_OPEN
        self._last_state_change = time.time()

    @property
    def state(self) -> str:
        """Return current circuit state: CLOSED, OPEN, or HALF_OPEN."""
        return self._state

    def _handle_failure(self, now: float) -> Tuple[bool, float, float]:
        """Determine fallback response during Redis outage."""
        self._consecutive_failures += 1
        if self._consecutive_failures >= self.failure_threshold:
            if self._state != "OPEN":
                logger.critical(f"[CircuitBreaker] Tripped to OPEN state after {self._consecutive_failures} failures.")
                self._state = "OPEN"
                self._last_state_change = now

        if self.mode == "FAIL_OPEN":
            logger.warning("[CircuitBreaker] Redis outage detected. Fail-Open engaged: allowing request.")
            # Allow request with fallback quota
            return True, 100.0, now + 60.0
        else:
            logger.error("[CircuitBreaker] Redis outage detected. Fail-Closed engaged: rejecting request.")
            return False, 0.0, now + 60.0

    def _handle_success(self):
        """Reset failure counts on successful Redis execution."""
        if self._state != "CLOSED":
            logger.info("[CircuitBreaker] Connection restored. Circuit reset to CLOSED.")
        self._consecutive_failures = 0
        self._state = "CLOSED"

    async def allow_request_async(self, key: str = "default", tokens: float = 1.0) -> Tuple[bool, float, float]:
        """Async execution wrapper with circuit breaker protection."""
        now = time.time()

        if self._state == "OPEN":
            if now - self._last_state_change > self.recovery_timeout:
                self._state = "HALF_OPEN"
                logger.info("[CircuitBreaker] Recovery timeout elapsed. Probing HALF_OPEN state.")
            else:
                return self._handle_failure(now)

        try:
            if hasattr(self.limiter, "allow_request_async"):
                res = await self.limiter.allow_request_async(key, tokens)
            else:
                res = self.limiter.allow_request(key, tokens)

            self._handle_success()
            return res
        except (redis_exc.RedisError, redis_exc.ConnectionError, redis_exc.TimeoutError, OSError) as exc:
            logger.error(f"[CircuitBreaker] Exception during rate limit check: {exc}")
            return self._handle_failure(now)

    def allow_request(self, key: str = "default", tokens: float = 1.0) -> Tuple[bool, float, float]:
        """Sync execution wrapper with circuit breaker protection."""
        now = time.time()

        if self._state == "OPEN":
            if now - self._last_state_change > self.recovery_timeout:
                self._state = "HALF_OPEN"
            else:
                return self._handle_failure(now)

        try:
            res = self.limiter.allow_request(key, tokens)
            self._handle_success()
            return res
        except (redis_exc.RedisError, redis_exc.ConnectionError, redis_exc.TimeoutError, OSError) as exc:
            logger.error(f"[CircuitBreaker] Exception during rate limit check: {exc}")
            return self._handle_failure(now)
