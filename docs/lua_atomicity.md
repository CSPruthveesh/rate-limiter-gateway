# ⚡ Redis Lua Execution Engine & Atomicity Deep Dive

## The Race Condition Problem

In multi-threaded or multi-instance API Gateway deployments, standard Redis commands like `GET` and `SET` introduce a critical **Check-Then-Act Race Condition**:

```text
Node A (Thread 1) ──► GET user_key (Count = 99) ──► Check 99 < 100 (True) ──► SET count = 100
Node B (Thread 2) ──► GET user_key (Count = 99) ──► Check 99 < 100 (True) ──► SET count = 100
```

Both nodes read count 99 simultaneously and permit the request, allowing 101+ requests through a 100-request limit.

---

## The Redis Lua Atomicity Solution

Redis executes Lua scripts atomically on its single-threaded event loop. While a Lua script is running, no other client command or script can execute.

```text
Node A ──┐
         ├─► [ Redis Single-Threaded Event Loop ] ──► [ EVALSHA token_bucket.lua ] ──► Atomic Execution
Node B ──┘
```

### `token_bucket.lua` Execution Breakdown

1. **Clock Sampling**: Calls `redis.call('TIME')` to fetch the central Redis server timestamp, eliminating host machine NTP clock drift.
2. **NTP Clock Skew Protection**: Guards against backward time steps: `if delta_t < 0 then delta_t = 0 end`.
3. **State Retrieval**: Executes `redis.call('HMGET', key, 'tokens', 'last_refill')`.
4. **Refill Computation**: Calculates fractional tokens added:
   $$\text{tokens} = \min(\text{capacity}, \text{tokens} + \Delta t \times \text{refill\_rate})$$
5. **Quota Deduction**: Checks if $\text{tokens} \ge \text{requested}$. If true, deducts tokens and sets `is_allowed = 1`.
6. **State Persistence**: Updates Redis hash via `redis.call('HMSET', key, 'tokens', tokens, 'last_refill', last_refill)`.
7. **Dynamic TTL Eviction**: Refreshes expiration TTL via `redis.call('EXPIRE', key, ttl)` to automatically evict inactive scraper IPs from RAM.
