import pytest
import httpx
from src.main import app


@pytest.fixture
async def async_client():
    """ASGI HTTP client fixture for testing FastAPI application with lifespan context."""
    from src.main import lifespan
    async with lifespan(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client



@pytest.mark.asyncio
async def test_middleware_allowed_requests(async_client):
    """Verify permitted requests return HTTP 200 and RFC 6585 rate limit headers."""
    headers = {"X-API-Key": "integration_test_allowed"}

    response = await async_client.get("/api/v1/resource", headers=headers)
    assert response.status_code == 200
    assert response.json()["message"] == "Access granted to protected API resource"

    # Assert RFC 6585 headers decorated on response
    assert "X-RateLimit-Limit" in response.headers
    assert "X-RateLimit-Remaining" in response.headers
    assert "X-RateLimit-Reset" in response.headers
    assert "Retry-After" not in response.headers


@pytest.mark.asyncio
async def test_middleware_rate_limit_exceeded_429(async_client):
    """Verify quota exhaustion triggers HTTP 429 status, JSON detail, and Retry-After header."""
    headers = {"X-API-Key": "integration_test_exhaustion"}

    # Default capacity is 10. Send 15 requests in burst.
    responses = []
    for _ in range(15):
        resp = await async_client.get("/api/v1/resource", headers=headers)
        responses.append(resp)

    # First 10 requests should succeed
    for r in responses[:10]:
        assert r.status_code == 200

    # Requests 11..15 must be rejected with 429 Too Many Requests
    for r in responses[10:]:
        assert r.status_code == 429
        assert r.json() == {"detail": "Too Many Requests. Rate limit exceeded."}
        assert "Retry-After" in r.headers
        assert "X-RateLimit-Limit" in r.headers
        assert "X-RateLimit-Remaining" in r.headers
        assert r.headers["X-RateLimit-Remaining"] == "0"


@pytest.mark.asyncio
async def test_middleware_health_and_root(async_client):
    """Verify root and health check endpoints."""
    resp = await async_client.get("/")
    assert resp.status_code == 200
    assert resp.json()["service"] == "Distributed Rate Limiter API Gateway"

    resp = await async_client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "healthy"
