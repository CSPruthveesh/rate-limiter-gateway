# 🛡️ Distributed Rate Limiter & API Gateway

Production-grade, sub-millisecond **Distributed Rate Limiter & API Gateway** built from scratch using **Python 3.11**, **FastAPI**, **Redis** (atomic Lua scripting), and **PostgreSQL** (control plane). 

Designed to demonstrate deep computer science principles—concurrency control, hardware atomicity, memory footprint optimization ($\mathcal{O}(1)$ space), and system resiliency—for Staff SDE placement interviews.

---

## ⚡ Highlights & Key Features

* **Zero "Vibecoding" Base Core**: Pure Python thread-safe `TokenBucket` and `SlidingWindowLog` built from scratch without black-box libraries.
* **Sub-Millisecond Atomic Execution**: Server-side Redis Lua scripts (`token_bucket.lua`, `sliding_window_log.lua`) executed via SHA-1 hashes (`EVALSHA`) to eliminate "Check-Then-Act" race conditions.
* **93.1% Memory Footprint Savings**: Token Bucket consumes only **185.0 bytes / user** (extrapolates to **1.72 GB RAM for 10M active users**) compared to **24.98 GB RAM** for Sliding Window Log.
* **Decoupled Control Plane**: PostgreSQL handles API key hashing (SHA-256) and user tier policies out of the hot path, backed by a local in-memory LRU cache (`APIKeyAuthenticator`).
* **Resiliency Circuit Breaker**: `RateLimiterCircuitBreaker` protecting API availability with configurable **Fail-Open** and **Fail-Closed** policies during Redis outages.
* **RFC 6585 Standard Compliance**: Decorates responses with `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`, and `Retry-After` HTTP headers on status `429 Too Many Requests`.

---

## 🏗️ System Architecture

```mermaid
sequenceDiagram
    autonumber
    participant Client as Client Application
    participant Gateway as FastAPI Gateway Middleware
    participant AuthCache as Local LRU Auth Cache
    participant Postgres as PostgreSQL (Control Plane)
    participant Redis as Redis Lua Engine (Hot Path)
    participant Backend as Protected Downstream Service

    Client->>Gateway: HTTP Request + X-API-Key
    Gateway->>AuthCache: Validate API Key & Fetch Tier
    alt Cache Miss
        AuthCache->>Postgres: Query API Key & Tier Limits
        Postgres-->>AuthCache: Tier Metadata (e.g. 100 req/min)
    end
    AuthCache-->>Gateway: Return Tier Limits

    Gateway->>Redis: EVALSHA token_bucket.lua (Key, Cap, Refill, Time)
    alt Request Allowed (Quota Available)
        Redis-->>Gateway: [Allowed=1, Remaining=42, Reset=17000000]
        Gateway->>Backend: Forward HTTP Request
        Backend-->>Gateway: 200 OK Response
        Gateway-->>Client: 200 OK + X-RateLimit Headers
    else Quota Exceeded
        Redis-->>Gateway: [Allowed=0, Remaining=0, Reset=17000000]
        Gateway-->>Client: 429 Too Many Requests + Retry-After Header
    end
```

---

## 🚀 Quick Start Guide

### Prerequisites
* Python 3.11+
* Docker & Docker Compose

### 1. Clone & Environment Setup
```powershell
cd "d:\COLLEGE PREP\Projects\rate-limiter-gateway"

# Create virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt
```

### 2. Launch Infrastructure Services
```powershell
docker compose up -d
```

### 3. Initialize Database & Seed API Keys
```powershell
python scripts/init_db.py
```

### 4. Run Test Suite
```powershell
python -m pytest
```

### 5. Start API Gateway Server
```powershell
uvicorn src.main:app --host 0.0.0.0 --port 8000 --reload
```

---

## 📊 Empirical Benchmarks & Profiling

### Redis Memory Footprint ($\mathcal{O}(1)$ vs $\mathcal{O}(N)$)
Ran `python tests/load/benchmark_memory.py` across 5,000 active users:

| Rate Limiter Algorithm | Complexity | RAM per User | 10 Million Users RAM Footprint |
| :--- | :--- | :--- | :--- |
| **Token Bucket** | **$\mathcal{O}(1)$ Space** | **185.0 Bytes** | **1.72 GB RAM** |
| **Sliding Window Log** | $\mathcal{O}(N)$ Space | 2,682.4 Bytes | 24.98 GB RAM |

> **Result**: Token Bucket achieves **93.10% RAM reduction** compared to Sliding Window Log.

---

## 📋 Protocol & Header Specification

| Header Name | Type | Description | Example |
| :--- | :--- | :--- | :--- |
| `X-RateLimit-Limit` | Integer | Total capacity allowed in current rate window | `100` |
| `X-RateLimit-Remaining` | Integer | Tokens remaining in bucket | `42` |
| `X-RateLimit-Reset` | Integer (Epoch) | Unix timestamp when bucket is fully refilled | `1776495600` |
| `Retry-After` | Integer (Seconds) | Time to wait before retrying (sent on HTTP 429) | `18` |
| **HTTP Status Code** | **429** | **Too Many Requests** (RFC 6585) | `429` |

---

## 🛡️ Hardening & Edge Case Handling

| Issue | Impact | Resolution |
| :--- | :--- | :--- |
| **Distributed Clock Skew** | App server NTP clocks drift | Use `redis.call('TIME')` inside Lua scripts for central Redis server time sampling |
| **Check-Then-Act Race** | Parallel nodes permit quota overshoots | Run read-calculate-update inside single-threaded atomic **Redis Lua script** |
| **Memory Leak (Stale Scraper IPs)** | Abandoned keys consume RAM | Dynamically calculate TTL: `EXPIRE = max(60, capacity / refill * 2)` on every update |
| **Redis Server Outage** | Database crash crashes Gateway | **Circuit Breaker**: Fail-Open to preserve API uptime (or Fail-Closed for billing routes) |

---

## 📁 Repository Directory Layout

```text
rate-limiter-gateway/
├── docker-compose.yml              # Multi-container orchestration (Gateway, Redis, Postgres)
├── Dockerfile                      # Production multi-stage Dockerfile
├── README.md                       # Project documentation
├── pyproject.toml                  # Pytest configuration
├── requirements.txt                # Python dependencies
├── .env.example                    # Environment template
│
├── src/                            # Application Source Code
│   ├── main.py                     # FastAPI entrypoint & ASGI middleware setup
│   ├── core/                       # Zero-dependency Python core (TokenBucket, SlidingLog)
│   ├── lua/                        # Redis Lua scripts & SHA-1 async loader
│   ├── middleware/                 # Starlette RateLimitMiddleware & RFC 6585 Header Builder
│   ├── db/                         # PostgreSQL schema, SQLAlchemy models, and asyncpg pool
│   └── services/                   # Key Authenticator & Resiliency Circuit Breaker
│
├── scripts/                        # Utility & Benchmark Scripts
│   ├── init_db.py                  # Database table DDL creation and tier/key seeder
│   └── run_benchmarks.py           # Throughput & latency percentile benchmark runner
│
├── tests/                          # Automated Test Suite
│   ├── unit/                       # Unit tests (math, Lua scripts, headers, auth)
│   ├── integration/                # Integration tests (Starlette middleware, circuit breaker)
│   └── load/                       # Memory & load profiling scripts
│
└── docs/                           # Documentation Architecture Guides
    ├── architecture.md             # Deep dive architecture documentation
    ├── lua_atomicity.md            # Redis Lua script atomicity breakdown
    └── phase_*.md                  # Phase Handover & Technical Log Documents
```

---

## 🎯 Whiteboard Interview Defense Guide

### Question 1: "We have 10 million active users. If you use Sliding Window Log (`ZSET`), what is the memory footprint? How do you optimize it to $\mathcal{O}(1)$?"
* **Answer**: In a Sliding Window Log, each request stores a 64-bit integer timestamp in a Redis `ZSET`. If each user makes 100 requests per window, 10M users store $10^7 \times 100 = 10^9$ elements. With `ZSET` overhead (~64 bytes/element), this consumes **~25–64 GB of RAM**.
* **Optimization**: Switch to **Token Bucket** storing only 2 numbers per user (`tokens` float, `last_refill` timestamp). Stored in a Redis `HSET`, each key takes ~185 bytes. $10\text{M users} \times 185\text{ bytes} = \mathbf{1.72\text{ GB RAM}}$, reducing memory usage by **93.1%** ($\mathcal{O}(1)$ space footprint).

### Question 2: "Why can't you write rate-limiting logic directly in Python using standard Redis `GET` and `SET` commands?"
* **Answer**: Doing `GET count` -> check `count < limit` -> `SET count (count + 1)` creates a classic **Check-Then-Act race condition**. If 50 requests arrive concurrently, all 50 threads will read `GET count` as 99, all 50 will evaluate `99 < 100` as true, and all 50 will allow the request, letting 149 requests pass through a 100-request limit. Using a **Redis Lua script** guarantees that the entire check-and-update sequence executes as a single, uninterruptible instruction on Redis's single-threaded event loop.

### Question 3: "How does your Gateway ensure that database calls don't bottleneck high-throughput traffic?"
* **Answer**: The Gateway decouples the **Control Plane** (PostgreSQL) from the **Hot Path** (Redis + Local RAM). API keys and tier limits are cached in an in-memory LRU cache on the Gateway process. Incoming HTTP requests check the local LRU cache and execute atomic Redis Lua scripts on the hot path. PostgreSQL is queried strictly on cache misses or when new keys are provisioned, preserving sub-millisecond response latency.
