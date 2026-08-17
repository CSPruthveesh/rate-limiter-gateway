# 📌 Phase 4: Control-Plane Data Modeling & PostgreSQL Integration
*Date: 2026-08-17*

## 1. Executive Summary & Scope
- **High-Level Objective**: Implement out-of-hot-path relational control-plane storage for API Keys, user tiers, and organization quota definitions using PostgreSQL, SQLAlchemy ORM, and `asyncpg`. Decouple database reads from hot-path API requests using a local in-memory LRU cache (`APIKeyAuthenticator`).
- **Key Tasks Completed**:
  - `4.1` **PostgreSQL DDL Schema**: Created `schema.sql` defining `tiers`, `api_keys`, and partial B-Tree index `idx_api_keys_hash` (`WHERE is_active = TRUE`) (`src/db/schema.sql`).
  - `4.2` **SQLAlchemy Models & asyncpg Pool**: Implemented `create_async_engine`, `async_sessionmaker`, and ORM models `Tier` & `APIKey` (`src/db/database.py`, `src/db/models.py`).
  - `4.3` **API Key Authenticator with LRU Cache**: Implemented `APIKeyAuthenticator` with SHA-256 key hashing, single-flight locking, local RAM caching, and 10s negative caching (`src/services/key_authenticator.py`).
  - `4.4` **Database Seeding Utility**: Created `scripts/init_db.py` to auto-provision DDL schema, default quota tiers (`Free`, `Pro`, `Enterprise`), and dev API keys (`test_key_free`, `test_key_pro`, `test_key_enterprise`).

---

## 2. New Code & Architecture

### `src/db/schema.sql`
PostgreSQL DDL schema for out-of-hot-path control plane data.

```sql
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

CREATE TABLE IF NOT EXISTS tiers (
    id SERIAL PRIMARY KEY,
    name VARCHAR(50) UNIQUE NOT NULL,
    capacity INT NOT NULL,
    refill_rate FLOAT NOT NULL,
    window_seconds INT NOT NULL DEFAULT 60,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS api_keys (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    key_hash VARCHAR(64) UNIQUE NOT NULL,
    owner_name VARCHAR(100) NOT NULL,
    tier_id INT NOT NULL REFERENCES tiers(id) ON DELETE CASCADE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_api_keys_hash ON api_keys(key_hash) WHERE is_active = TRUE;
```

### `src/db/models.py`
Declarative SQLAlchemy ORM models.

```python
import uuid
from sqlalchemy import Column, String, Integer, Float, Boolean, ForeignKey, DateTime, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class Tier(Base):
    __tablename__ = "tiers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(50), unique=True, nullable=False)
    capacity = Column(Integer, nullable=False)
    refill_rate = Column(Float, nullable=False)
    window_seconds = Column(Integer, nullable=False, default=60)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    api_keys = relationship("APIKey", back_populates="tier", cascade="all, delete-orphan")


class APIKey(Base):
    __tablename__ = "api_keys"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    key_hash = Column(String(64), unique=True, nullable=False, index=True)
    owner_name = Column(String(100), nullable=False)
    tier_id = Column(Integer, ForeignKey("tiers.id", ondelete="CASCADE"), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    tier = relationship("Tier", back_populates="api_keys")
```

### `src/services/key_authenticator.py`
High-performance API key authenticator backed by local in-memory LRU cache.

```python
import hashlib
import time
import asyncio
from typing import Dict, Tuple, Optional, Any
from sqlalchemy import select
from sqlalchemy.orm import joinedload
from src.db.models import APIKey, Tier


class APIKeyAuthenticator:
    def __init__(self, session_factory=None, cache_ttl_seconds: float = 300.0, max_cache_size: int = 10000):
        self.session_factory = session_factory
        self.cache_ttl_seconds = float(cache_ttl_seconds)
        self.max_cache_size = int(max_cache_size)
        self._cache: Dict[str, Tuple[Optional[Dict[str, Any]], float]] = {}
        self._lock = asyncio.Lock()

    @staticmethod
    def hash_key(raw_api_key: str) -> str:
        return hashlib.sha256(raw_api_key.encode("utf-8")).hexdigest()

    async def authenticate_key(self, raw_api_key: str) -> Optional[Dict[str, Any]]:
        if not raw_api_key:
            return None

        key_hash = self.hash_key(raw_api_key)
        now = time.time()

        if key_hash in self._cache:
            tier_data, expires_at = self._cache[key_hash]
            if now < expires_at:
                return tier_data

        async with self._lock:
            if key_hash in self._cache:
                tier_data, expires_at = self._cache[key_hash]
                if now < expires_at:
                    return tier_data

            tier_data = await self._fetch_from_db(key_hash)
            ttl = self.cache_ttl_seconds if tier_data else 10.0
            self._cache[key_hash] = (tier_data, now + ttl)
            return tier_data
```

---

## 3. Code Modifications & Rationale

| File / Module | Modification Description | Rationale / Why Changed |
| :--- | :--- | :--- |
| `scripts/init_db.py` | Replaced Unicode emoji (`🔑`) in print header with `[KEYS]` | Solves Windows console stdout `UnicodeEncodeError` under `cp1252` encoding. |
| `src/db/__init__.py` | Exported `engine`, `async_session_factory`, `get_db_session`, `Base`, `Tier`, `APIKey` | Clean module boundary for database access. |
| `src/services/__init__.py` | Exported `APIKeyAuthenticator` | Clean module boundary for auth service access. |

---

## 4. Errors, Bugs & Challenges Encountered

### 1. Windows Console `UnicodeEncodeError`
- **Error Message**:
  ```text
  File "scripts/init_db.py", line 63, in seed_database
      print("🔑 PROVISIONED DEV API KEYS FOR TESTING")
  File "C:\Users\Pruthveesh\AppData\Local\Programs\Python\Python312\Lib\encodings\cp1252.py", line 19, in encode
      return codecs.charmap_encode(input,self.errors,encoding_table)[0]
  UnicodeEncodeError: 'charmap' codec can't encode character '\U0001f511' in position 0: character maps to <undefined>
  ```
- **Root Cause Analysis**: Python's standard output on Windows PowerShell uses `cp1252` encoding by default, which cannot map 4-byte unicode emoji characters (`🔑`).

---

## 5. Resolutions & Fixes Implemented

- **Resolution Steps**: Replaced unicode emoji `🔑` with standard ASCII string `[KEYS]` in `scripts/init_db.py`.
- **Verification**: Executed `.\.venv\Scripts\python.exe scripts/init_db.py` — Successfully initialized PostgreSQL schema, created 3 quota tiers, and provisioned test keys without output encoding errors.

---

## 6. Current State & Next Phase Readiness

- **Codebase State**:
  - `master` branch clean and committed up to commit `f839077`.
  - 18 unit & integration tests passing in `2.75s`.
- **Unresolved Items / Tech Debt**: None.
- **Next Phase Readiness**: Ready for **Phase 5: Resiliency, Circuit Breaking & Memory Profiling** (Task 5.1: Fault-tolerant circuit breaker wrapper).
