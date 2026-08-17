import time
from src.middleware.header_builder import build_rate_limit_headers


def test_build_rate_limit_headers_allowed():
    """Verify headers generated when request is allowed (no Retry-After)."""
    now = 1700000000.0
    reset_time = 1700000060.0
    headers = build_rate_limit_headers(
        limit=100.0,
        remaining=42.7,
        reset_time=reset_time,
        is_allowed=True,
        now=now
    )

    assert headers["X-RateLimit-Limit"] == "100"
    assert headers["X-RateLimit-Remaining"] == "42"
    assert headers["X-RateLimit-Reset"] == "1700000060"
    assert "Retry-After" not in headers


def test_build_rate_limit_headers_denied():
    """Verify headers generated when request is denied (includes Retry-After)."""
    now = 1700000000.0
    reset_time = 1700000018.2
    headers = build_rate_limit_headers(
        limit=10.0,
        remaining=0.0,
        reset_time=reset_time,
        is_allowed=False,
        now=now
    )

    assert headers["X-RateLimit-Limit"] == "10"
    assert headers["X-RateLimit-Remaining"] == "0"
    assert headers["X-RateLimit-Reset"] == "1700000019"
    assert headers["Retry-After"] == "19"
