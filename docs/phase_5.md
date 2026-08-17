# 📌 Phase 5: Resiliency, Circuit Breaking & Memory Profiling
*Date: 2026-08-17*

## 1. Executive Summary & Scope
- **High-Level Objective**: Harden API Gateway infrastructure against Redis server crashes, distributed clock skew, and memory leaks. Implement `RateLimiterCircuitBreaker` with Fail-Open and Fail-Closed resiliency policies, update Lua scripts with central clock sampling, and run empirical memory benchmarks comparing $\mathcal{O}(1)$ Token Bucket vs $\mathcal{O}(N)$ Sliding Window Log RAM footprints.
- **Key Tasks Completed**:
  - `5.1` **Resiliency Circuit Breaker Wrapper**: Implemented `RateLimiterCircuitBreaker` supporting state transitions (`CLOSED`, `OPEN`, `HALF_OPEN`), failure thresholds, and `FAIL_OPEN` / `FAIL_CLOSED` modes (`src/services/circuit_breaker.py`).
  - `5.2` **Dynamic TTL & Clock Skew Guard**: Updated `token_bucket.lua` with Redis server clock sampling (`redis.call('TIME')`), NTP drift protection, and dynamic TTL eviction (`src/lua/token_bucket.lua`).
  - `5.3` **Redis Memory Profiler**: Built async memory profiler measuring live RAM consumption across 5,000 active users (`tests/load/benchmark_memory.py`).
  - `5.4` **Resiliency & State Machine Tests**: Expanded integration test suite verifying circuit state transitions and FastAPI middleware resiliency (`tests/integration/test_circuit_breaker.py`).

---

## 2. New Code & Architecture

### `src/services/circuit_breaker.py`
Fault-tolerant circuit breaker protecting Gateway availability during Redis outages.

```python
import time
import logging
from typing import Tuple
import redis.exceptions as redis_exc
from src.core.base import AbstractRateLimiter

logger = logging.getLogger("gateway.circuit_breaker")


class RateLimiterCircuitBreaker(AbstractRateLimiter):
    def __init__(self, limiter: AbstractRateLimiter, mode: str = "FAIL_OPEN", failure_threshold: int = 3, recovery_timeout: float = 10.0):
        self.limiter = limiter
        self.mode = mode.upper()
        if self.mode not in ("FAIL_OPEN", "FAIL_CLOSED"):
            raise ValueError("Mode must be 'FAIL_OPEN' or 'FAIL_CLOSED'")

        self.failure_threshold = int(failure_threshold)
        self.recovery_timeout = float(recovery_timeout)
        self._consecutive_failures = 0
        self._state = "CLOSED"
        self._last_state_change = time.time()

    @property
    def state(self) -> str:
        return self._state

    def _handle_failure(self, now: float) -> Tuple[bool, float, float]:
        self._consecutive_failures += 1
        if self._consecutive_failures >= self.failure_threshold and self._state != "OPEN":
            self._state = "OPEN"
            self._last_state_change = now

        if self.mode == "FAIL_OPEN":
            return True, 100.0, now + 60.0
        else:
            return False, 0.0, now + 60.0

    def _handle_success(self):
        self._consecutive_failures = 0
        self._state = "CLOSED"

    async def allow_request_async(self, key: str = "default", tokens: float = 1.0) -> Tuple[bool, float, float]:
        now = time.time()
        if self._state == "OPEN":
            if now - self._last_state_change > self.recovery_timeout:
                self._state = "HALF_OPEN"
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
            return self._handle_failure(now)
```

### `tests/load/benchmark_memory.py`
Empirical Redis memory profiler.

```python
import asyncio
import os
import sys
import time
from typing import Tuple
import redis.asyncio as redis

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
NUM_USERS = 5000
REQUESTS_PER_USER = 50


async def benchmark_token_bucket(client: redis.Redis, num_users: int) -> Tuple[int, float]:
    await client.flushdb()
    mem_before = await client.info("memory")
    start_time = time.time()
    pipe = client.pipeline(transaction=False)

    for i in range(num_users):
        key = f"rate_limit:bench_tb:user_{i}"
        pipe.hset(key, mapping={"tokens": "10.0", "last_refill": str(start_time)})
        pipe.expire(key, 3600)
        if (i + 1) % 1000 == 0:
            await pipe.execute()
            pipe = client.pipeline(transaction=False)

    if len(pipe):
        await pipe.execute()

    mem_after = await client.info("memory")
    total_bytes = int(mem_after["used_memory"]) - int(mem_before["used_memory"])
    return total_bytes, total_bytes / num_users
```

---

## 3. Code Modifications & Rationale

| File / Module | Modification Description | Rationale / Why Changed |
| :--- | :--- | :--- |
| `src/lua/token_bucket.lua` | Added `delta_t < 0` NTP backward drift protection & dynamic TTL `EXPIRE` | Prevents token calculation drift on host time sync and evicts stale scraper IPs automatically. |
| `tests/integration/test_circuit_breaker.py` | Added `import time` at top of file | Solved `NameError: name 'time' is not defined` inside `RecoverableRateLimiter` mock class. |
| `src/services/__init__.py` | Exported `RateLimiterCircuitBreaker` | Clean public exports for resiliency service layer. |

---

## 4. Errors, Bugs & Challenges Encountered

### 1. `NameError: name 'time' is not defined`
- **Error Message**:
  ```text
  FAILED tests/integration/test_circuit_breaker.py::test_circuit_breaker_state_transitions
  E NameError: name 'time' is not defined. Did you forget to import 'time'
  ```
- **Root Cause Analysis**: `RecoverableRateLimiter.allow_request_async` attempted to call `time.time()` without importing `time` in `test_circuit_breaker.py`.

---

## 5. Resolutions & Fixes Implemented

- **Resolution Steps**: Added `import time` at the top of `tests/integration/test_circuit_breaker.py`.
- **Verification**: Executed `.\.venv\Scripts\python.exe -m pytest` — **22 out of 22 tests passed in 2.11s**. Executed `benchmark_memory.py` — verified **93.10% RAM reduction** (185.0 B/user for Token Bucket vs 2682.4 B/user for Sliding Log).

---

## 6. Current State & Next Phase Readiness

- **Codebase State**:
  - `master` branch clean and committed up to commit `d00dd75`.
  - Full circuit breaker state machine (`CLOSED` -> `OPEN` -> `HALF_OPEN` -> `CLOSED`) verified.
- **Empirical Memory SLA**: Token Bucket consumes **1.72 GB RAM for 10M users** vs **24.98 GB RAM for Sliding Log**.
- **Next Phase Readiness**: Ready for **Phase 6: Containerization, Deployment & Documentation** (Task 6.1: Production Dockerfile).
