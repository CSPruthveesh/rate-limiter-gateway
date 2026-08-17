import time
import threading
from collections import deque
from typing import Dict, Tuple
from src.core.base import AbstractRateLimiter


class SlidingWindowLog(AbstractRateLimiter):
    """
    Thread-safe in-memory Sliding Window Log rate limiter using collections.deque.

    Space Complexity: O(N) per key, where N is the number of request timestamps
    stored within the window. Demonstrates memory footprint scaling compared to TokenBucket.
    """

    def __init__(self, window_seconds: float, max_limit: int):
        """
        Initialize Sliding Window Log parameters.

        Args:
            window_seconds: Duration of the rolling window in seconds.
            max_limit: Maximum requests permitted within the rolling window.
        """
        if window_seconds <= 0:
            raise ValueError("Window seconds must be greater than 0")
        if max_limit <= 0:
            raise ValueError("Max limit must be greater than 0")

        self.window_seconds = float(window_seconds)
        self.max_limit = int(max_limit)

        # Map of key -> deque of timestamp floats (O(N) memory consumption)
        self._logs: Dict[str, deque] = {}
        self._lock = threading.Lock()

    def allow_request(self, key: str = "default", tokens: float = 1.0) -> Tuple[bool, float, float]:
        """
        Evaluate whether a request is permitted by maintaining a granular timestamp log.

        Args:
            key: Unique identifier for the client bucket (e.g. API key or client IP).
            tokens: Number of tokens/requests required (default 1.0).

        Returns:
            Tuple[bool, float, float]:
                - is_allowed (bool): True if request count is within limit, False otherwise.
                - remaining_quota (float): Remaining request quota within rolling window.
                - reset_time (float): Unix epoch timestamp when earliest log entry expires.
        """
        now = time.time()
        cutoff = now - self.window_seconds

        with self._lock:
            if key not in self._logs:
                self._logs[key] = deque()

            log = self._logs[key]

            # Evict expired timestamps older than the cutoff threshold
            while log and log[0] <= cutoff:
                log.popleft()

            count = len(log)
            tokens_int = max(1, int(tokens))

            if count + tokens_int <= self.max_limit:
                for _ in range(tokens_int):
                    log.append(now)
                is_allowed = True
            else:
                is_allowed = False

            remaining_quota = float(max(0, self.max_limit - len(log)))

            # Calculate reset timestamp (when earliest timestamp in window expires)
            if log:
                reset_time = log[0] + self.window_seconds
            else:
                reset_time = now

            return is_allowed, remaining_quota, reset_time
