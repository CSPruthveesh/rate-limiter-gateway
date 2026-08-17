# 📌 Phase 2: Distributed Redis Lua Script Engine & Atomicity
*Date: 2026-08-17*

## 1. Executive Summary & Scope
- **High-Level Objective**: Eliminate "Check-Then-Act" race conditions across distributed gateway nodes by executing atomic read-calculate-update scripts inside Redis's single-threaded event loop. Built async SHA-1 script registration (`loader.py`) and verified 100% hardware-level atomicity under 100 concurrent coroutines.
- **Key Tasks Completed**:
  - `2.1` **Atomic Token Bucket Lua Script**: Implemented `token_bucket.lua` with Redis server clock sampling (`redis.call('TIME')`), `HMGET`/`HMSET` state persistence, and dynamic TTL eviction (`src/lua/token_bucket.lua`).
  - `2.2` **Atomic Sliding Window Log Lua Script**: Implemented `sliding_window_log.lua` executing `ZREMRANGEBYSCORE`, `ZCARD`, microsecond-tagged `ZADD`, and `EXPIRE` (`src/lua/sliding_window_log.lua`).
  - `2.3` **Lua Script SHA-1 Loader**: Built async `LuaScriptLoader` managing `SCRIPT LOAD`, `EVALSHA` execution, `NoScriptError` fallback, and `RedisTokenBucket`/`RedisSlidingWindowLog` wrappers (`src/lua/loader.py`).
  - `2.4` **Redis Lua Unit & Concurrency Tests**: Created test suite verifying Redis Lua scripts and executing a 100-coroutine `asyncio.gather` concurrency test (`tests/unit/test_lua_scripts.py`).

---

## 2. New Code & Architecture

### `src/lua/token_bucket.lua`
Atomic Token Bucket script executing inside Redis RAM.

```lua
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill_rate = tonumber(ARGV[2])
local requested = tonumber(ARGV[3]) or 1.0

local now
if ARGV[4] and tonumber(ARGV[4]) and tonumber(ARGV[4]) > 0 then
    now = tonumber(ARGV[4])
else
    local time_arr = redis.call('TIME')
    now = tonumber(time_arr[1]) + (tonumber(time_arr[2]) / 1000000.0)
end

local data = redis.call('HMGET', key, 'tokens', 'last_refill')
local current_tokens = tonumber(data[1])
local last_refill = tonumber(data[2])

if not current_tokens then
    current_tokens = capacity
    last_refill = now
end

local delta_t = now - last_refill
if delta_t > 0 then
    local tokens_to_add = delta_t * refill_rate
    current_tokens = math.min(capacity, current_tokens + tokens_to_add)
    last_refill = now
end

local is_allowed = 0
if current_tokens >= requested then
    current_tokens = current_tokens - requested
    is_allowed = 1
end

redis.call('HMSET', key, 'tokens', current_tokens, 'last_refill', last_refill)
local ttl = math.max(60, math.ceil(capacity / refill_rate))
redis.call('EXPIRE', key, ttl)

local deficit = capacity - current_tokens
local seconds_to_full = (refill_rate > 0) and (deficit / refill_rate) or 0.0
local reset_time = now + seconds_to_full

return {is_allowed, tostring(current_tokens), tostring(reset_time)}
```

### `src/lua/sliding_window_log.lua`
Atomic Sliding Window Log script managing rolling `ZSET` timestamps.

```lua
local key = KEYS[1]
local window_seconds = tonumber(ARGV[1])
local max_limit = tonumber(ARGV[2])
local requested = tonumber(ARGV[3]) or 1.0

local now
if ARGV[4] and tonumber(ARGV[4]) and tonumber(ARGV[4]) > 0 then
    now = tonumber(ARGV[4])
else
    local time_arr = redis.call('TIME')
    now = tonumber(time_arr[1]) + (tonumber(time_arr[2]) / 1000000.0)
end

local cutoff = now - window_seconds
redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local current_count = redis.call('ZCARD', key)

local is_allowed = 0
if current_count + requested <= max_limit then
    is_allowed = 1
    local time_micro = redis.call('TIME')[2]
    for i = 1, requested do
        local member_id = tostring(now) .. '-' .. tostring(i) .. '-' .. tostring(time_micro)
        redis.call('ZADD', key, now, member_id)
    end
    current_count = current_count + requested
end

redis.call('EXPIRE', key, math.ceil(window_seconds))
local remaining = math.max(0, max_limit - current_count)

local oldest_arr = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
local reset_time = (oldest_arr and #oldest_arr >= 2) and (tonumber(oldest_arr[2]) + window_seconds) or now

return {is_allowed, tostring(remaining), tostring(reset_time)}
```

### `src/lua/loader.py`
Async loader registering SHA-1 digests via `SCRIPT LOAD` and executing via `EVALSHA`.

```python
import os
import hashlib
from typing import Dict, List, Any, Optional, Tuple
import redis.asyncio as redis
from redis.exceptions import NoScriptError
from src.core.base import AbstractRateLimiter


class LuaScriptLoader:
    def __init__(self, script_dir: Optional[str] = None):
        if script_dir is None:
            script_dir = os.path.dirname(os.path.abspath(__file__))
        self.script_dir = script_dir
        self._scripts: Dict[str, str] = {}
        self._shas: Dict[str, str] = {}
        self._load_local_scripts()

    def _load_local_scripts(self) -> None:
        for filename in os.listdir(self.script_dir):
            if filename.endswith(".lua"):
                script_name = filename[:-4]
                with open(os.path.join(self.script_dir, filename), "r", encoding="utf-8") as f:
                    self._scripts[script_name] = f.read()

    async def register_scripts(self, client: redis.Redis) -> None:
        for script_name, content in self._scripts.items():
            sha = await client.script_load(content)
            self._shas[script_name] = sha

    async def eval_script(self, client: redis.Redis, script_name: str, keys: List[Any], args: List[Any]) -> Any:
        sha = self._shas.get(script_name)
        if sha:
            try:
                return await client.evalsha(sha, len(keys), *keys, *args)
            except NoScriptError:
                sha = await client.script_load(self._scripts[script_name])
                self._shas[script_name] = sha
                return await client.evalsha(sha, len(keys), *keys, *args)
        else:
            return await client.eval(self._scripts[script_name], len(keys), *keys, *args)
```

---

## 3. Code Modifications & Rationale

| File / Module | Modification Description | Rationale / Why Changed |
| :--- | :--- | :--- |
| `tests/unit/test_lua_scripts.py` | Updated `remaining == 0.0` to `pytest.approx(remaining, abs=1e-3) == 0.0` | Prevents test flakiness due to microsecond token refill between assertions. |
| `src/lua/__init__.py` | Exported `LuaScriptLoader`, `RedisTokenBucket`, `RedisSlidingWindowLog` | Clean public module exports for the Lua engine layer. |

---

## 4. Errors, Bugs & Challenges Encountered

### 1. Floating-Point Precision Flakiness in Assertion
- **Error Message**:
  ```text
  FAILED tests/unit/test_lua_scripts.py::test_redis_lua_token_bucket_basic
  E assert 5.8917999267765e-05 == 0.0
  ```
- **Root Cause Analysis**: Between loop iterations in `test_redis_lua_token_bucket_basic`, ~5 microseconds elapsed, causing Redis Lua `token_bucket.lua` to calculate a tiny fractional refill (`5.89e-5` tokens), failing exact float equality (`== 0.0`).

---

## 5. Resolutions & Fixes Implemented

- **Resolution Steps**: Updated `assert remaining == 0.0` in `test_lua_scripts.py` to use `pytest.approx(remaining, abs=1e-3) == 0.0`.
- **Verification**: Re-ran `python -m pytest` — **11 out of 11 tests passed cleanly in 0.78 seconds** (including 100-coroutine concurrent race condition test).

---

## 6. Current State & Next Phase Readiness

- **Codebase State**:
  - `master` branch clean and committed up to commit `704c153`.
  - Full atomic concurrency validation: 100 simultaneous coroutines targeting a 10-token bucket resulted in **exactly 10 allowed and 90 denied**.
- **Unresolved Items / Tech Debt**: None.
- **Next Phase Readiness**: Ready for **Phase 3: FastAPI Gateway Middleware & Protocol Headers** (Task 3.1: RFC 6585 header builder).
