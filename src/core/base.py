from abc import ABC, abstractmethod
from typing import Tuple


class AbstractRateLimiter(ABC):
    """
    Abstract Base Class defining the contract for all rate limiter implementations
    (both pure in-memory and distributed Redis backends).
    """

    @abstractmethod
    def allow_request(self, key: str, tokens: float = 1.0) -> Tuple[bool, float, float]:
        """
        Evaluate whether a request is permitted for the specified key.

        Args:
            key: Unique identifier for the rate limit bucket (e.g., API key, client IP).
            tokens: Number of tokens required for this request (defaults to 1.0).

        Returns:
            Tuple[bool, float, float]:
                - is_allowed (bool): True if request is permitted, False if limit exceeded.
                - remaining_tokens (float): Number of tokens remaining after this request.
                - reset_time (float): Unix epoch timestamp when the quota fully resets.
        """
        pass
