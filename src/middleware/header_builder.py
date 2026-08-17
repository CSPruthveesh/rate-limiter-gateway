import math
import time
from typing import Dict, Optional


def build_rate_limit_headers(
    limit: float,
    remaining: float,
    reset_time: float,
    is_allowed: bool = True,
    now: Optional[float] = None
) -> Dict[str, str]:
    """
    Construct RFC 6585 compliant HTTP rate-limiting headers.

    Args:
        limit: Total capacity or maximum limit allowed per window.
        remaining: Available tokens/quota remaining after request.
        reset_time: Unix epoch timestamp when quota is fully refilled.
        is_allowed: True if request was permitted, False if 429 rate limited.
        now: Optional current epoch timestamp (defaults to time.time()).

    Returns:
        Dict[str, str]: Map of HTTP header names to string formatted values:
            - X-RateLimit-Limit: Total limit capacity.
            - X-RateLimit-Remaining: Available quota (floored integer).
            - X-RateLimit-Reset: Unix epoch timestamp for full reset.
            - Retry-After: Seconds to wait before retrying (sent if is_allowed is False).
    """
    if now is None:
        now = time.time()

    # Base RFC 6585 rate limit headers
    headers = {
        "X-RateLimit-Limit": str(int(limit)),
        "X-RateLimit-Remaining": str(max(0, int(math.floor(remaining)))),
        "X-RateLimit-Reset": str(int(math.ceil(reset_time))),
    }

    # Add Retry-After header if quota exceeded (429 status response)
    if not is_allowed:
        seconds_until_reset = max(1, math.ceil(reset_time - now))
        headers["Retry-After"] = str(seconds_until_reset)

    return headers
