-- Atomic Sliding Window Log Rate Limiter Script
-- KEYS[1]: Log key in Redis ZSET (e.g. "rate_limit:sliding_log:user_123")
-- ARGV[1]: Window Duration in Seconds (e.g. 60.0)
-- ARGV[2]: Max Limit (max requests allowed in rolling window)
-- ARGV[3]: Requested Tokens / Items (default 1.0)
-- ARGV[4]: Optional current timestamp (if nil or <= 0, redis.call('TIME') is used)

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

-- Step 1: Evict expired timestamps older than window cutoff
redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)

-- Step 2: Query current active entry count in ZSET
local current_count = redis.call('ZCARD', key)

-- Step 3: Evaluate quota and conditionally append new timestamp member(s)
local is_allowed = 0
if current_count + requested <= max_limit then
    is_allowed = 1
    local time_micro = redis.call('TIME')[2]
    for i = 1, requested do
        -- Unique member format: "<timestamp>-<i>-<microseconds>"
        local member_id = tostring(now) .. '-' .. tostring(i) .. '-' .. tostring(time_micro)
        redis.call('ZADD', key, now, member_id)
    end
    current_count = current_count + requested
end

-- Step 4: Refresh key TTL matching rolling window duration
redis.call('EXPIRE', key, math.ceil(window_seconds))

-- Step 5: Calculate remaining quota and reset epoch timestamp
local remaining = math.max(0, max_limit - current_count)

local oldest_arr = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
local reset_time = now
if oldest_arr and #oldest_arr >= 2 then
    reset_time = tonumber(oldest_arr[2]) + window_seconds
end

-- Return array: {allowed_flag (1/0), remaining_quota_str, reset_time_str}
return {is_allowed, tostring(remaining), tostring(reset_time)}
