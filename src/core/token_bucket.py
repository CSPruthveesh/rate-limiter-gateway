import time
import threading
from typing import Dict, Tuple
from src.core.base import AbstractRateLimiter


class TokenBucket(AbstractRateLimiter):
    """
    Thread-safe in-memory Token Bucket rate limiter implementing time-based
    token refill math with zero external dependencies.

    Refill Formula:
        tokens_new = min(capacity, tokens_old + (now - last_refill) * refill_rate)
    """

    def __init__(self, capacity: float, refill_rate: float):
        """
        Initialize Token Bucket parameters.

        Args:
            capacity: Maximum bucket capacity (maximum burst quota allowed).
            refill_rate: Rate at which tokens are added to the bucket per second.
        """
        if capacity <= 0:
            raise ValueError("Capacity must be greater than 0")
        if refill_rate <= 0:
            raise ValueError("Refill rate must be greater than 0")

        self.capacity = float(capacity)
        self.refill_rate = float(refill_rate)

        # Map of key -> {"tokens": float, "last_refill": float}
        self._buckets: Dict[str, Dict[str, float]] = {}
        self._lock = threading.Lock()

    def allow_request(self, key: str = "default", tokens: float = 1.0) -> Tuple[bool, float, float]:
        """
        Evaluate whether a request requiring N tokens is allowed for the given key.

        Args:
            key: Unique identifier for the client bucket (e.g. API key or client IP).
            tokens: Number of tokens required for this operation (default 1.0).

        Returns:
            Tuple[bool, float, float]:
                - is_allowed (bool): True if quota available and subtracted, False otherwise.
                - remaining_tokens (float): Current available tokens after request.
                - reset_time (float): Unix epoch timestamp when bucket will be fully refilled.
        """
        now = time.time()

        with self._lock:
            if key not in self._buckets:
                self._buckets[key] = {
                    "tokens": self.capacity,
                    "last_refill": now,
                }

            bucket = self._buckets[key]

            # Calculate time elapsed since last refill calculation
            delta_t = now - bucket["last_refill"]
            if delta_t > 0:
                tokens_to_add = delta_t * self.refill_rate
                bucket["tokens"] = min(self.capacity, bucket["tokens"] + tokens_to_add)
                bucket["last_refill"] = now

            # Check if sufficient tokens exist
            if bucket["tokens"] >= tokens:
                bucket["tokens"] -= tokens
                is_allowed = True
            else:
                is_allowed = False

            remaining_tokens = bucket["tokens"]

            # Calculate unix epoch timestamp when bucket reaches full capacity
            deficit = self.capacity - remaining_tokens
            seconds_to_full = deficit / self.refill_rate if self.refill_rate > 0 else 0.0
            reset_time = now + seconds_to_full

            return is_allowed, remaining_tokens, reset_time
