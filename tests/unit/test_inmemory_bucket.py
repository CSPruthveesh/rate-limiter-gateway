import time
import pytest
from src.core.token_bucket import TokenBucket


def test_token_bucket_invalid_params():
    """Verify invalid capacity or refill rate raises ValueError."""
    with pytest.raises(ValueError, match="Capacity must be greater than 0"):
        TokenBucket(capacity=0, refill_rate=1.0)

    with pytest.raises(ValueError, match="Refill rate must be greater than 0"):
        TokenBucket(capacity=5.0, refill_rate=-1.0)


def test_token_bucket_basic_allowance():
    """Verify basic single-token deduction and reset calculation."""
    bucket = TokenBucket(capacity=5.0, refill_rate=1.0)
    allowed, remaining, reset_time = bucket.allow_request("client_1", tokens=1.0)

    assert allowed is True
    assert pytest.approx(remaining, abs=1e-3) == 4.0
    assert reset_time >= time.time()


def test_token_bucket_quota_exhaustion():
    """Verify requests are rejected once capacity is depleted."""
    bucket = TokenBucket(capacity=3.0, refill_rate=0.01)

    # Exhaust all 3 tokens
    for i in range(3):
        allowed, remaining, _ = bucket.allow_request("client_1", tokens=1.0)
        assert allowed is True

    # 4th request should be rejected
    allowed, remaining, _ = bucket.allow_request("client_1", tokens=1.0)
    assert allowed is False
    assert pytest.approx(remaining, abs=1e-3) == 0.0


def test_token_bucket_fractional_refill_precision():
    """Verify sub-second fractional token refill precision (time.sleep(0.1))."""
    # 10 tokens/sec refill rate -> 0.1s sleep refills exactly ~1.0 token
    bucket = TokenBucket(capacity=10.0, refill_rate=10.0)

    # Drain all 10 tokens
    allowed, remaining, _ = bucket.allow_request("client_1", tokens=10.0)
    assert allowed is True
    assert pytest.approx(remaining, abs=1e-3) == 0.0

    # Immediate request should fail
    allowed, _, _ = bucket.allow_request("client_1", tokens=1.0)
    assert allowed is False

    # Sleep 100ms to allow ~1.0 token refill
    time.sleep(0.1)

    # Now 1.0 token request should succeed
    allowed, remaining, _ = bucket.allow_request("client_1", tokens=1.0)
    assert allowed is True


def test_token_bucket_capacity_cap_enforcement():
    """Verify tokens never exceed maximum bucket capacity regardless of elapsed time."""
    # High refill rate (100 tokens/sec)
    bucket = TokenBucket(capacity=5.0, refill_rate=100.0)

    # Consume 2 tokens
    bucket.allow_request("client_1", tokens=2.0)

    # Sleep 0.1s (would generate 10 tokens if uncapped)
    time.sleep(0.1)

    # Request 1 token -> bucket should be capped at 5.0, so remaining after 1 token is 4.0
    allowed, remaining, _ = bucket.allow_request("client_1", tokens=1.0)
    assert allowed is True
    assert pytest.approx(remaining, abs=1e-2) == 4.0


def test_token_bucket_multithread_safety():
    """Verify multi-threaded concurrent access yields zero race condition quota leaks."""
    import threading

    # Capacity = 100, Refill rate = 0.0001 (negligible refill during test execution)
    bucket = TokenBucket(capacity=100.0, refill_rate=0.0001)

    results = []
    results_lock = threading.Lock()

    def worker():
        for _ in range(15):
            allowed, _, _ = bucket.allow_request("concurrent_client", tokens=1.0)
            with results_lock:
                results.append(allowed)

    # Launch 10 concurrent threads (10 threads * 15 requests = 150 requests total)
    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 150
    allowed_count = sum(1 for r in results if r is True)
    denied_count = sum(1 for r in results if r is False)

    # Exactly 100 allowed, 50 denied
    assert allowed_count == 100
    assert denied_count == 50


def test_sliding_window_log_multithread_safety():
    """Verify SlidingWindowLog thread safety under 10 concurrent threads."""
    import threading
    from src.core.sliding_window_log import SlidingWindowLog

    limiter = SlidingWindowLog(window_seconds=60.0, max_limit=100)

    results = []
    results_lock = threading.Lock()

    def worker():
        for _ in range(15):
            allowed, _, _ = limiter.allow_request("concurrent_client", tokens=1.0)
            with results_lock:
                results.append(allowed)

    # Launch 10 concurrent threads (150 requests total)
    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 150
    allowed_count = sum(1 for r in results if r is True)
    denied_count = sum(1 for r in results if r is False)

    assert allowed_count == 100
    assert denied_count == 50

