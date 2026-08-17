import asyncio
import os
import sys
import time
import statistics
import redis.asyncio as redis
import redis.exceptions as redis_exc

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from src.lua.loader import LuaScriptLoader, RedisTokenBucket
from src.services.key_authenticator import APIKeyAuthenticator
from src.services.circuit_breaker import RateLimiterCircuitBreaker
from src.core.base import AbstractRateLimiter
from src.db.database import async_session_factory

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
NUM_ITERATIONS = 5000


class FailingLimiter(AbstractRateLimiter):
    """Mock limiter simulating Redis outage."""
    async def allow_request_async(self, key: str = "default", tokens: float = 1.0):
        raise redis_exc.ConnectionError("Simulated Redis outage for SLA benchmark")

    def allow_request(self, key: str = "default", tokens: float = 1.0):
        raise redis_exc.ConnectionError("Simulated Redis outage for SLA benchmark")


def calculate_percentile(data: list[float], p: float) -> float:
    sorted_data = sorted(data)
    k = (len(sorted_data) - 1) * (p / 100.0)
    f = int(k)
    c = f + 1 if f + 1 < len(sorted_data) else f
    d = k - f
    return sorted_data[f] + d * (sorted_data[c] - sorted_data[f])


async def measure_pure_rate_limiter_latency():
    r = redis.from_url(REDIS_URL, decode_responses=True)
    await r.ping()

    loader = LuaScriptLoader()
    await loader.register_scripts(r)

    limiter = RedisTokenBucket(redis_client=r, capacity=10000.0, refill_rate=100.0, loader=loader)
    authenticator = APIKeyAuthenticator(session_factory=async_session_factory)

    # Warmup cache & Lua script
    await authenticator.authenticate_key("test_key_enterprise")
    await limiter.allow_request_async("test_key_enterprise", 1.0)

    print("=" * 75)
    print("[BENCHMARK] PURE RATE LIMITER ENGINE SLA & PERFORMANCE SUITE")
    print("=" * 75)

    # -------------------------------------------------------------------------
    # TEST 1: Latency Percentiles (p50 < 0.8ms, p99 < 2.5ms)
    # -------------------------------------------------------------------------
    print(f"\n[Test 1/4] Measuring Pure Engine Latency ({NUM_ITERATIONS:,} iterations)...")
    latencies_ms = []

    for _ in range(NUM_ITERATIONS):
        t0 = time.perf_counter()
        auth_data = await authenticator.authenticate_key("test_key_enterprise")
        await limiter.allow_request_async(
            key="test_key_enterprise",
            tokens=1.0,
            capacity=auth_data["capacity"],
            refill_rate=auth_data["refill_rate"]
        )
        t1 = time.perf_counter()
        latencies_ms.append((t1 - t0) * 1000.0)

    p50 = calculate_percentile(latencies_ms, 50)
    p90 = calculate_percentile(latencies_ms, 90)
    p95 = calculate_percentile(latencies_ms, 95)
    p99 = calculate_percentile(latencies_ms, 99)
    avg = statistics.mean(latencies_ms)

    # -------------------------------------------------------------------------
    # TEST 2: Concurrent Single Worker Max Throughput (> 4,000 req/sec)
    # -------------------------------------------------------------------------
    print(f"\n[Test 2/4] Measuring Concurrent Single Worker Max Throughput...")
    total_tp_reqs = 10000
    concurrency_workers = 50
    reqs_per_worker = total_tp_reqs // concurrency_workers

    async def tp_worker():
        for _ in range(reqs_per_worker):
            await limiter.allow_request_async("test_key_enterprise", 1.0, capacity=10000.0, refill_rate=100.0)

    t0_tp = time.perf_counter()
    await asyncio.gather(*[tp_worker() for _ in range(concurrency_workers)])
    t1_tp = time.perf_counter()

    tp_elapsed = t1_tp - t0_tp
    rps = total_tp_reqs / tp_elapsed if tp_elapsed > 0 else 0

    # -------------------------------------------------------------------------
    # TEST 3: Memory Footprint for 100,000 Active Users (< 15 MB RAM Dataset)
    # -------------------------------------------------------------------------
    print(f"\n[Test 3/4] Profiling Memory Footprint for 100,000 Active Users...")
    await r.flushdb()
    info_before = await r.info("memory")
    mem_before = int(info_before.get("used_memory_dataset", info_before["used_memory"]))

    pipe = r.pipeline(transaction=False)
    now_ts = time.time()
    num_users = 100000

    for i in range(num_users):
        key = f"rate_limit:test_mem:user_{i}"
        pipe.hset(key, mapping={"tokens": "10.0", "last_refill": str(now_ts)})
        pipe.expire(key, 3600)
        if (i + 1) % 5000 == 0:
            await pipe.execute()
            pipe = r.pipeline(transaction=False)

    if len(pipe):
        await pipe.execute()

    info_after = await r.info("memory")
    mem_after = int(info_after.get("used_memory_dataset", info_after["used_memory"]))
    total_mem_mb = (mem_after - mem_before) / (1024 * 1024)

    # -------------------------------------------------------------------------
    # TEST 4: Circuit Breaker Failover Latency (< 100 ms)
    # -------------------------------------------------------------------------
    print(f"\n[Test 4/4] Measuring Circuit Breaker Failover Latency...")
    failing = FailingLimiter()
    cb = RateLimiterCircuitBreaker(limiter=failing, mode="FAIL_OPEN", failure_threshold=2)

    cb_latencies_ms = []
    for _ in range(100):
        t0_cb = time.perf_counter()
        allowed, remaining, _ = await cb.allow_request_async("user_cb")
        t1_cb = time.perf_counter()
        cb_latencies_ms.append((t1_cb - t0_cb) * 1000.0)

    max_cb_latency = max(cb_latencies_ms)

    # -------------------------------------------------------------------------
    # FINAL SLA METRICS SUMMARY & ASSERTIONS REPORT
    # -------------------------------------------------------------------------
    print("\n" + "=" * 75)
    print("[REPORT] COMPREHENSIVE SLA METRICS & TARGET VERIFICATION")
    print("=" * 75)
    print(f"  Metric                             | Result           | Target SLA   | Status")
    print(f"  -----------------------------------+------------------+--------------+-------")
    print(f"  p50 (Median) Latency               | {p50:6.3f} ms     | < 0.8 ms     | {'[PASS]' if p50 < 0.8 else '[FAIL]'}")
    print(f"  p99 Latency                        | {p99:6.3f} ms     | < 2.5 ms     | {'[PASS]' if p99 < 2.5 else '[FAIL]'}")
    print(f"  Single Worker Max Throughput       | {rps:6.1f} req/s | > 4,000 req/s| {'[PASS]' if rps > 4000 else '[FAIL]'}")
    print(f"  100,000 Users RAM Footprint        | {total_mem_mb:6.2f} MB     | < 15 MB      | {'[PASS]' if total_mem_mb < 15.0 else '[FAIL]'}")
    print(f"  Circuit Breaker Failover Latency  | {max_cb_latency:6.3f} ms     | < 100 ms     | {'[PASS]' if max_cb_latency < 100.0 else '[FAIL]'}")
    print("=" * 75 + "\n")

    await r.flushdb()
    await r.aclose()


if __name__ == "__main__":
    asyncio.run(measure_pure_rate_limiter_latency())
