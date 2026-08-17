import asyncio
import os
import sys
import time
import statistics
from typing import List, Dict
import httpx

# Add project root directory to python path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

TARGET_URL = os.getenv("GATEWAY_URL", "http://localhost:8000/api/v1/resource")
CONCURRENCY = 50
TOTAL_REQUESTS = 2000
API_KEY = os.getenv("TEST_API_KEY", "test_key_free")



async def worker(client: httpx.AsyncClient, target_url: str, num_requests: int, latencies: List[float], status_codes: Dict[int, int], lock: asyncio.Lock):
    headers = {"X-API-Key": API_KEY}
    for _ in range(num_requests):

        t0 = time.perf_counter()
        try:
            resp = await client.get(target_url, headers=headers)
            t1 = time.perf_counter()
            elapsed_ms = (t1 - t0) * 1000.0

            async with lock:
                latencies.append(elapsed_ms)
                status_codes[resp.status_code] = status_codes.get(resp.status_code, 0) + 1
        except Exception:
            async with lock:
                status_codes[500] = status_codes.get(500, 0) + 1


def calculate_percentile(data: List[float], p: float) -> float:
    if not data:
        return 0.0
    sorted_data = sorted(data)
    k = (len(sorted_data) - 1) * (p / 100.0)
    f = int(k)
    c = f + 1 if f + 1 < len(sorted_data) else f
    d = k - f
    return sorted_data[f] + d * (sorted_data[c] - sorted_data[f])


async def execute_load_test(client: httpx.AsyncClient, url_path: str):
    latencies: List[float] = []
    status_codes: Dict[int, int] = {}
    lock = asyncio.Lock()
    reqs_per_worker = TOTAL_REQUESTS // CONCURRENCY

    start_time = time.perf_counter()
    tasks = [
        worker(client, url_path, reqs_per_worker, latencies, status_codes, lock)
        for _ in range(CONCURRENCY)
    ]
    await asyncio.gather(*tasks)
    end_time = time.perf_counter()

    return latencies, status_codes, end_time - start_time


async def run_benchmark():
    print("=" * 70)
    print("[BENCHMARK] API GATEWAY LATENCY PERCENTILES & THROUGHPUT SUITE")
    print("=" * 70)

    # Check if live HTTP server is running or fallback to internal ASGI engine
    use_asgi = False
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            await client.get("http://localhost:8000/api/v1/health")
            url = TARGET_URL
            print(f"Target: HTTP Server ({TARGET_URL})")
    except Exception:
        use_asgi = True
    print(f"Target:             {url}")
    print(f"Active API Key:     {API_KEY}")
    print(f"Concurrent Workers: {CONCURRENCY}")

    print(f"Total Requests:     {TOTAL_REQUESTS:,}")
    print("-" * 70)

    if use_asgi:
        from src.main import app, lifespan
        async with lifespan(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                latencies, status_codes, total_time = await execute_load_test(client, url)
    else:
        async with httpx.AsyncClient(timeout=10.0) as client:
            latencies, status_codes, total_time = await execute_load_test(client, url)

    rps = len(latencies) / total_time if total_time > 0 else 0
    p50 = calculate_percentile(latencies, 50)
    p90 = calculate_percentile(latencies, 90)
    p95 = calculate_percentile(latencies, 95)
    p99 = calculate_percentile(latencies, 99)
    max_lat = max(latencies) if latencies else 0.0
    avg_lat = statistics.mean(latencies) if latencies else 0.0

    print("\n" + "=" * 70)
    print("[REPORT] BENCHMARK RESULTS & SLA METRICS SUMMARY")
    print("=" * 70)
    print(f"  Total Time Elapsed:     {total_time:.3f} s")
    print(f"  Throughput (RPS):       {rps:,.2f} req/sec")
    print(f"  -------------------------------------------------------------")
    print(f"  Latency (p50 / Median): {p50:.2f} ms  (Target SLA: < 0.8 ms)")
    print(f"  Latency (p90):          {p90:.2f} ms")
    print(f"  Latency (p95):          {p95:.2f} ms")
    print(f"  Latency (p99):          {p99:.2f} ms  (Target SLA: < 2.5 ms)")
    print(f"  Latency (Max):          {max_lat:.2f} ms")
    print(f"  Latency (Average):      {avg_lat:.2f} ms")
    print(f"  -------------------------------------------------------------")
    print(f"  HTTP Status Breakdown:")
    for code, count in sorted(status_codes.items()):
        pct = (count / max(1, len(latencies))) * 100.0
        print(f"    HTTP {code}: {count:,} requests ({pct:.1f}%)")
    print("=" * 70 + "\n")


if __name__ == "__main__":
    asyncio.run(run_benchmark())
