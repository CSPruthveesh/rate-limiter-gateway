import asyncio
import time
import os
import sys
import statistics
import redis.asyncio as redis

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from src.lua.loader import LuaScriptLoader, RedisTokenBucket
from src.services.key_authenticator import APIKeyAuthenticator
from src.db.database import async_session_factory

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
NUM_ITERATIONS = 5000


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

    latencies_ms = []

    print("=" * 70)
    print("[BENCHMARK] PURE RATE LIMITER ENGINE LATENCY BENCHMARK")
    print("=" * 70)

    print(f"Iterations: {NUM_ITERATIONS:,}")

    for _ in range(NUM_ITERATIONS):
        t0 = time.perf_counter()

        # Step 1: Hot-path local LRU cache lookup
        auth_data = await authenticator.authenticate_key("test_key_enterprise")

        # Step 2: Atomic Redis Lua script execution
        allowed, remaining, reset_time = await limiter.allow_request_async(
            key="test_key_enterprise",
            tokens=1.0,
            capacity=auth_data["capacity"],
            refill_rate=auth_data["refill_rate"]
        )

        t1 = time.perf_counter()
        latencies_ms.append((t1 - t0) * 1000.0)

    p50 = calculate_percentile(latencies_ms, 50)
    p90 = calculate_percentile(latencies_ms, 90)
    p95 = calculate_percentile(latencies, 95) if 'latencies' in locals() else calculate_percentile(latencies_ms, 95)
    p99 = calculate_percentile(latencies_ms, 99)
    avg = statistics.mean(latencies_ms)
    min_lat = min(latencies_ms)
    max_lat = max(latencies_ms)

    print("\n" + "=" * 70)
    print("[REPORT] PURE ENGINE LATENCY BENCHMARK RESULTS")
    print("=" * 70)

    print(f"  Minimum Latency:       {min_lat:.3f} ms ({min_lat * 1000:.1f} µs)")
    print(f"  Average Latency:       {avg:.3f} ms ({avg * 1000:.1f} µs)")
    print(f"  -------------------------------------------------------------")
    print(f"  Latency (p50 / Median): {p50:.3f} ms ({p50 * 1000:.1f} µs) [Target: < 0.8 ms]")
    print(f"  Latency (p90):          {p90:.3f} ms ({p90 * 1000:.1f} µs)")
    print(f"  Latency (p95):          {p95:.3f} ms ({p95 * 1000:.1f} µs)")
    print(f"  Latency (p99):          {p99:.3f} ms ({p99 * 1000:.1f} µs) [Target: < 2.5 ms]")
    print(f"  Latency (Max):          {max_lat:.3f} ms ({max_lat * 1000:.1f} µs)")
    print("=" * 70 + "\n")

    await r.aclose()


if __name__ == "__main__":
    asyncio.run(measure_pure_rate_limiter_latency())
