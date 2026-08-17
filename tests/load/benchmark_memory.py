import asyncio
import os
import sys
import time
from typing import Tuple
import redis.asyncio as redis

# Ensure root directory in python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from src.lua.loader import LuaScriptLoader

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
NUM_USERS = 5000  # Test population size
REQUESTS_PER_USER = 50


async def get_redis_memory(client: redis.Redis) -> int:
    """Fetch current used memory in bytes from Redis INFO memory."""
    info = await client.info("memory")
    return int(info["used_memory"])


async def benchmark_token_bucket(client: redis.Redis, num_users: int) -> Tuple[int, float]:
    """Profile Redis memory footprint for Token Bucket (O(1) HSET state)."""
    print(f"\n[Benchmarking Token Bucket] Populating {num_users:,} active users...")
    await client.flushdb()
    mem_before = await get_redis_memory(client)

    start_time = time.time()
    pipe = client.pipeline(transaction=False)

    for i in range(num_users):
        key = f"rate_limit:bench_tb:user_{i}"
        # HSET fields: tokens=10.0, last_refill=timestamp
        pipe.hset(key, mapping={"tokens": "10.0", "last_refill": str(start_time)})
        pipe.expire(key, 3600)

        if (i + 1) % 1000 == 0:
            await pipe.execute()
            pipe = client.pipeline(transaction=False)

    if len(pipe):
        await pipe.execute()

    elapsed = time.time() - start_time
    mem_after = await get_redis_memory(client)
    total_bytes = mem_after - mem_before
    bytes_per_user = total_bytes / num_users
    print(f"  Total RAM Consumed: {total_bytes / (1024 * 1024):.2f} MB")
    print(f"  Average Bytes / User: {bytes_per_user:.1f} bytes")
    print(f"  Population Time: {elapsed:.2f}s")

    return total_bytes, bytes_per_user


async def benchmark_sliding_window_log(client: redis.Redis, num_users: int, req_per_user: int) -> Tuple[int, float]:
    """Profile Redis memory footprint for Sliding Window Log (O(N) ZSET state)."""
    print(f"\n[Benchmarking Sliding Window Log] Populating {num_users:,} users ({req_per_user} requests/user)...")
    await client.flushdb()
    mem_before = await get_redis_memory(client)

    start_time = time.time()
    now = time.time()
    pipe = client.pipeline(transaction=False)

    for i in range(num_users):
        key = f"rate_limit:bench_swl:user_{i}"
        mapping = {}
        for req in range(req_per_user):
            member = f"{now}-{req}"
            mapping[member] = now
        pipe.zadd(key, mapping)
        pipe.expire(key, 3600)

        if (i + 1) % 250 == 0:
            await pipe.execute()
            pipe = client.pipeline(transaction=False)

    if len(pipe):
        await pipe.execute()

    elapsed = time.time() - start_time
    mem_after = await get_redis_memory(client)
    total_bytes = mem_after - mem_before
    bytes_per_user = total_bytes / num_users
    print(f"  Total RAM Consumed: {total_bytes / (1024 * 1024):.2f} MB")
    print(f"  Average Bytes / User: {bytes_per_user:.1f} bytes")
    print(f"  Population Time: {elapsed:.2f}s")

    return total_bytes, bytes_per_user


async def run_memory_profiler():
    client = redis.from_url(REDIS_URL, decode_responses=True)
    try:
        await client.ping()

        print("=" * 70)
        print("[PROFILER] REDIS MEMORY COMPARISON: O(1) Token Bucket vs O(N) Sliding Log")
        print("=" * 70)

        tb_bytes, tb_per_user = await benchmark_token_bucket(client, NUM_USERS)
        swl_bytes, swl_per_user = await benchmark_sliding_window_log(client, NUM_USERS, REQUESTS_PER_USER)

        savings_ratio = (1.0 - (tb_bytes / max(1, swl_bytes))) * 100.0

        print("\n" + "=" * 70)
        print("[REPORT] COMPARATIVE MEMORY PROFILING SUMMARY")
        print("=" * 70)
        print(f"  Algorithm               | RAM per User | 10M Users RAM Footprint")
        print(f"  ------------------------+--------------+------------------------")
        print(f"  Token Bucket (O(1))     | {tb_per_user:6.1f} B     | {(tb_per_user * 10000000) / (1024**3):6.2f} GB")
        print(f"  Sliding Log  (O(N))     | {swl_per_user:6.1f} B     | {(swl_per_user * 10000000) / (1024**3):6.2f} GB")
        print(f"  ------------------------+--------------+------------------------")
        print(f"  Memory Savings: {savings_ratio:.2f}% RAM reduction achieved with Token Bucket!\n")

    finally:
        await client.flushdb()
        await client.aclose()


if __name__ == "__main__":
    asyncio.run(run_memory_profiler())
