import pytest
from src.services.key_authenticator import APIKeyAuthenticator


@pytest.mark.asyncio
async def test_authenticator_hash_key():
    """Verify SHA-256 hashing format."""
    raw_key = "test_secret_key_123"
    hashed = APIKeyAuthenticator.hash_key(raw_key)
    assert len(hashed) == 64
    assert hashed == APIKeyAuthenticator.hash_key(raw_key)


@pytest.mark.asyncio
async def test_authenticator_empty_key():
    """Verify empty/None raw key returns None."""
    auth = APIKeyAuthenticator()
    result = await auth.authenticate_key("")
    assert result is None

    result = await auth.authenticate_key(None)
    assert result is None
