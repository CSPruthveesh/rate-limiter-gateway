-- Atomic Token Bucket Rate Limiter Script with Clock Skew Guard & Dynamic TTL
-- KEYS[1]: Bucket key in Redis (e.g. "rate_limit:token_bucket:user_123")
-- ARGV[1]: Capacity (max burst quota allowed)
-- ARGV[2]: Refill Rate (tokens added per second)
-- ARGV[3]: Requested Tokens (default 1.0)
-- ARGV[4]: Optional override timestamp (if nil or <= 0, central redis.call('TIME') is used)

local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill_rate = tonumber(ARGV[2])
local requested = tonumber(ARGV[3]) or 1.0

-- Distributed Clock Skew Guard: Sample central Redis server clock
local now
if ARGV[4] and tonumber(ARGV[4]) and tonumber(ARGV[4]) > 0 then
    now = tonumber(ARGV[4])
else
    local time_arr = redis.call('TIME')
    now = tonumber(time_arr[1]) + (tonumber(time_arr[2]) / 1000000.0)
end

-- Retrieve current state from Redis Hash
local data = redis.call('HMGET', key, 'tokens', 'last_refill')
local current_tokens = tonumber(data[1])
local last_refill = tonumber(data[2])

if not current_tokens then
    current_tokens = capacity
    last_refill = now
end

-- Calculate time elapsed with NTP backward clock-drift protection
local delta_t = now - last_refill
if delta_t > 0 then
    local tokens_to_add = delta_t * refill_rate
    current_tokens = math.min(capacity, current_tokens + tokens_to_add)
    last_refill = now
elseif delta_t < 0 then
    -- Guard against NTP clock drift moving backwards: keep last_refill timestamp
    delta_t = 0
end

-- Evaluate quota allowance
local is_allowed = 0
if current_tokens >= requested then
    current_tokens = current_tokens - requested
    is_allowed = 1
end

-- Update bucket state in Redis
redis.call('HMSET', key, 'tokens', current_tokens, 'last_refill', last_refill)

-- Dynamic TTL calculation: 2x duration required for full bucket refill (min 60s)
-- Guarantees stale scraper IPs & abandoned keys are automatically evicted from RAM
local fill_duration = capacity / refill_rate
local dynamic_ttl = math.max(60, math.ceil(fill_duration * 2.0))
redis.call('EXPIRE', key, dynamic_ttl)

-- Calculate reset epoch timestamp
local deficit = capacity - current_tokens
local seconds_to_full = 0.0
if refill_rate > 0 then
    seconds_to_full = deficit / refill_rate
end
local reset_time = now + seconds_to_full

-- Return array: {allowed_flag (1/0), remaining_tokens_str, reset_time_str}
return {is_allowed, tostring(current_tokens), tostring(reset_time)}
