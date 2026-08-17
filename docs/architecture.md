# 🏗️ Distributed Rate Limiter & API Gateway Architecture

## System Overview

The **Distributed Rate Limiter & API Gateway** is a high-throughput, low-latency middleware component designed to protect backend microservices against denial-of-service (DoS) attacks, brute-force scraping, and API quota abuse.

```
                                  [ CLIENT REQUEST ]
                                          │
                                          ▼
                         ┌─────────────────────────────────┐
                         │   FastAPI Gateway Middleware    │
                         └─────────────────────────────────┘
                                          │
                  ┌───────────────────────┴───────────────────────┐
                  ▼                                               ▼
      [ Local In-Memory Cache ]                         [ PostgreSQL Database ]
      (API Key & Tier Metadata)                        (Control-Plane Storage)
                  │                                               │
                  └───────────────────────┬───────────────────────┘
                                          │
                                          ▼
                         ┌─────────────────────────────────┐
                         │   Atomic Redis Lua Engine       │
                         │   (Token Bucket / ZSET Log)     │
                         └─────────────────────────────────┘
                                          │
                 ┌────────────────────────┴────────────────────────┐
                 ▼                                                 ▼
        [ Quota Exceeded ]                                [ Quota Available ]
                 │                                                 │
                 ▼                                                 ▼
   HTTP 429 Too Many Requests                           Forward to Downstream
   + Retry-After Header                                  Service (HTTP 200 OK)
```

---

## Key Architectural Principles

### 1. Decoupled Control-Plane vs Hot-Path State
* **Hot Path (Sub-millisecond State Reads & Updates)**: All rate limit quota evaluations occur strictly in **Redis** via atomic Lua scripts or local memory caches. No disk reads are performed during hot-path HTTP request interception.
* **Control Plane (Relational Metadata Storage)**: **PostgreSQL** stores persistent organization tiers, user accounts, and API keys. The Gateway queries PostgreSQL only on cold startup or cache misses.

### 2. Zero Check-Then-Act Race Conditions
By executing rate-limiting logic inside **Redis Lua Scripts** (`token_bucket.lua`), the entire read-calculate-update sequence runs as an uninterrupted single-threaded hardware instruction in Redis RAM.

### 3. Sub-Millisecond Overhead & SLA Targets
- **p50 Latency**: $<0.8\text{ ms}$
- **p99 Latency**: $<2.5\text{ ms}$
- **RAM Footprint (10M Active Users)**: $1.72\text{ GB RAM}$ (Token Bucket $\mathcal{O}(1)$ space)

---

## Component Breakdown

1. **Starlette `RateLimitMiddleware`**: ASGI middleware intercepting HTTP requests, extracting client keys (`X-API-Key` or IP address), and decorating responses with RFC 6585 headers.
2. **`APIKeyAuthenticator`**: Key validation service backed by a local in-memory LRU cache with SHA-256 key hashing and negative caching.
3. **`LuaScriptLoader`**: Asynchronous manager that registers Lua scripts with Redis using `SCRIPT LOAD` and executes them via SHA-1 hashes using `EVALSHA`.
4. **`RateLimiterCircuitBreaker`**: Resiliency wrapper implementing state machine transitions (`CLOSED`, `OPEN`, `HALF_OPEN`) with configurable `FAIL_OPEN` and `FAIL_CLOSED` outage policies.
