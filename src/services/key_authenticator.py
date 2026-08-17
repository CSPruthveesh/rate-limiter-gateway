import hashlib
import time
import asyncio
from typing import Dict, Tuple, Optional, Any
from sqlalchemy import select
from sqlalchemy.orm import joinedload
from src.db.models import APIKey, Tier


class APIKeyAuthenticator:
    """
    High-performance API Key Authenticator backed by a local in-memory LRU cache.
    Decouples PostgreSQL from the hot path by serving active key lookups from RAM
    and querying PostgreSQL control plane strictly on cache misses.
    """

    def __init__(
        self,
        session_factory=None,
        cache_ttl_seconds: float = 300.0,
        max_cache_size: int = 10000
    ):
        """
        Initialize API Key Authenticator.

        Args:
            session_factory: SQLAlchemy async_sessionmaker instance.
            cache_ttl_seconds: Cache TTL duration in seconds (default 300s).
            max_cache_size: Maximum entries stored in local RAM cache.
        """
        self.session_factory = session_factory
        self.cache_ttl_seconds = float(cache_ttl_seconds)
        self.max_cache_size = int(max_cache_size)

        # In-Memory Cache: key_hash -> (tier_metadata_dict_or_None, expiration_epoch)
        self._cache: Dict[str, Tuple[Optional[Dict[str, Any]], float]] = {}
        self._lock = asyncio.Lock()

    @staticmethod
    def hash_key(raw_api_key: str) -> str:
        """Compute SHA-256 hex digest for a raw API key string."""
        return hashlib.sha256(raw_api_key.encode("utf-8")).hexdigest()

    async def authenticate_key(self, raw_api_key: str) -> Optional[Dict[str, Any]]:
        """
        Validate raw API key against local LRU cache or PostgreSQL control plane.

        Args:
            raw_api_key: Raw plaintext API key string from client request header.

        Returns:
            Optional[Dict[str, Any]]: Tier quota metadata dict if valid, else None.
        """
        if not raw_api_key:
            return None

        key_hash = self.hash_key(raw_api_key)
        now = time.time()

        # Hot Path: Fast lookup from local in-memory LRU cache
        if key_hash in self._cache:
            tier_data, expires_at = self._cache[key_hash]
            if now < expires_at:
                return tier_data

        # Cold Path: Single-flight query to PostgreSQL control plane
        async with self._lock:
            # Re-check cache in case another coroutine populated it while waiting
            if key_hash in self._cache:
                tier_data, expires_at = self._cache[key_hash]
                if now < expires_at:
                    return tier_data

            tier_data = await self._fetch_from_db(key_hash)

            # Evict oldest entry if cache capacity reached
            if len(self._cache) >= self.max_cache_size:
                oldest_key = next(iter(self._cache))
                del self._cache[oldest_key]

            # Cache hit or negative hit (10s negative TTL for bad keys to prevent DB stampedes)
            ttl = self.cache_ttl_seconds if tier_data else 10.0
            self._cache[key_hash] = (tier_data, now + ttl)

            return tier_data

    async def _fetch_from_db(self, key_hash: str) -> Optional[Dict[str, Any]]:
        """Query PostgreSQL control plane for active API key and tier parameters."""
        if self.session_factory is None:
            return None

        try:
            async with self.session_factory() as session:
                stmt = (
                    select(APIKey)
                    .options(joinedload(APIKey.tier))
                    .where(APIKey.key_hash == key_hash, APIKey.is_active == True)
                )
                result = await session.execute(stmt)
                api_key_obj = result.scalar_one_or_none()

                if api_key_obj and api_key_obj.tier:
                    tier = api_key_obj.tier
                    return {
                        "owner": api_key_obj.owner_name,
                        "tier_name": tier.name,
                        "capacity": float(tier.capacity),
                        "refill_rate": float(tier.refill_rate),
                        "window_seconds": float(tier.window_seconds),
                    }
        except Exception as e:
            print(f"[Authenticator Warning] Failed DB lookup ({e})")
            return None

        return None
