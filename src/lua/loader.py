import os
import hashlib
from typing import Dict, List, Any, Optional, Tuple
import redis.asyncio as redis
from redis.exceptions import NoScriptError
from src.core.base import AbstractRateLimiter


class LuaScriptLoader:
    """
    Asynchronous Redis Lua script loader and SHA-1 hash manager.
    Registers Lua scripts with Redis via SCRIPT LOAD and executes them
    using EVALSHA for sub-millisecond hot-path performance.
    """

    def __init__(self, script_dir: Optional[str] = None):
        if script_dir is None:
            script_dir = os.path.dirname(os.path.abspath(__file__))
        self.script_dir = script_dir
        self._scripts: Dict[str, str] = {}
        self._shas: Dict[str, str] = {}
        self._load_local_scripts()

    def _load_local_scripts(self) -> None:
        """Read all .lua files in script_dir into memory."""
        for filename in os.listdir(self.script_dir):
            if filename.endswith(".lua"):
                script_name = filename[:-4]
                file_path = os.path.join(self.script_dir, filename)
                with open(file_path, "r", encoding="utf-8") as f:
                    self._scripts[script_name] = f.read()

    async def register_scripts(self, client: redis.Redis) -> None:
        """
        Register all loaded Lua scripts with Redis using SCRIPT LOAD.
        Stores returned SHA-1 digests for subsequent EVALSHA executions.
        """
        for script_name, content in self._scripts.items():
            sha = await client.script_load(content)
            self._shas[script_name] = sha

    async def eval_script(
        self,
        client: redis.Redis,
        script_name: str,
        keys: List[Any],
        args: List[Any]
    ) -> Any:
        """
        Execute a Lua script via EVALSHA with automatic fallback and reload
        if a NOSCRIPT error occurs (e.g. after Redis server reboot).
        """
        if script_name not in self._scripts:
            raise KeyError(f"Lua script '{script_name}' not found in loader.")

        sha = self._shas.get(script_name)

        if sha:
            try:
                return await client.evalsha(sha, len(keys), *keys, *args)
            except NoScriptError:
                # Reload script if evicted from Redis RAM script cache
                sha = await client.script_load(self._scripts[script_name])
                self._shas[script_name] = sha
                return await client.evalsha(sha, len(keys), *keys, *args)
        else:
            # Fallback if register_scripts wasn't called explicitly
            result = await client.eval(self._scripts[script_name], len(keys), *keys, *args)
            sha = hashlib.sha1(self._scripts[script_name].encode("utf-8")).hexdigest()
            self._shas[script_name] = sha
            return result


class RedisTokenBucket(AbstractRateLimiter):
    """
    Async Distributed Token Bucket Rate Limiter backed by Redis and atomic Lua scripting.
    """

    def __init__(
        self,
        redis_client: redis.Redis,
        capacity: float,
        refill_rate: float,
        loader: Optional[LuaScriptLoader] = None,
        key_prefix: str = "rate_limit:token_bucket:"
    ):
        self.client = redis_client
        self.capacity = float(capacity)
        self.refill_rate = float(refill_rate)
        self.key_prefix = key_prefix
        self.loader = loader or LuaScriptLoader()

    async def allow_request_async(
        self,
        key: str = "default",
        tokens: float = 1.0,
        timestamp: Optional[float] = None,
        capacity: Optional[float] = None,
        refill_rate: Optional[float] = None
    ) -> Tuple[bool, float, float]:
        """
        Execute atomic Token Bucket Lua script in Redis.

        Returns:
            Tuple[bool, float, float]: (is_allowed, remaining_tokens, reset_time)
        """
        redis_key = f"{self.key_prefix}{key}"
        ts_arg = str(timestamp) if timestamp and timestamp > 0 else "0"
        cap_str = str(capacity) if capacity is not None and capacity > 0 else str(self.capacity)
        refill_str = str(refill_rate) if refill_rate is not None and refill_rate > 0 else str(self.refill_rate)

        res = await self.loader.eval_script(
            self.client,
            "token_bucket",
            keys=[redis_key],
            args=[cap_str, refill_str, str(tokens), ts_arg]
        )

        is_allowed = bool(int(res[0]))
        remaining_tokens = float(res[1])
        reset_time = float(res[2])

        return is_allowed, remaining_tokens, reset_time


    def allow_request(self, key: str = "default", tokens: float = 1.0) -> Tuple[bool, float, float]:
        """Synchronous wrapper guard for async Redis token bucket."""
        raise NotImplementedError("RedisTokenBucket requires async allow_request_async()")


class RedisSlidingWindowLog(AbstractRateLimiter):
    """
    Async Distributed Sliding Window Log Rate Limiter backed by Redis ZSET and atomic Lua scripting.
    """

    def __init__(
        self,
        redis_client: redis.Redis,
        window_seconds: float,
        max_limit: int,
        loader: Optional[LuaScriptLoader] = None,
        key_prefix: str = "rate_limit:sliding_log:"
    ):
        self.client = redis_client
        self.window_seconds = float(window_seconds)
        self.max_limit = int(max_limit)
        self.key_prefix = key_prefix
        self.loader = loader or LuaScriptLoader()

    async def allow_request_async(
        self,
        key: str = "default",
        tokens: float = 1.0,
        timestamp: Optional[float] = None
    ) -> Tuple[bool, float, float]:
        """
        Execute atomic Sliding Window Log Lua script in Redis.

        Returns:
            Tuple[bool, float, float]: (is_allowed, remaining_quota, reset_time)
        """
        redis_key = f"{self.key_prefix}{key}"
        ts_arg = str(timestamp) if timestamp and timestamp > 0 else "0"

        res = await self.loader.eval_script(
            self.client,
            "sliding_window_log",
            keys=[redis_key],
            args=[str(self.window_seconds), str(self.max_limit), str(tokens), ts_arg]
        )

        is_allowed = bool(int(res[0]))
        remaining_quota = float(res[1])
        reset_time = float(res[2])

        return is_allowed, remaining_quota, reset_time

    def allow_request(self, key: str = "default", tokens: float = 1.0) -> Tuple[bool, float, float]:
        """Synchronous wrapper guard for async Redis sliding window log."""
        raise NotImplementedError("RedisSlidingWindowLog requires async allow_request_async()")
