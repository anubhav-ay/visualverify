import json
import redis.asyncio as aioredis
from config import get_settings

settings = get_settings()


class CacheService:
    def __init__(self):
        self._client = None

    async def _get_client(self):
        if self._client is None:
            self._client = await aioredis.from_url(
                settings.REDIS_URL, decode_responses=True
            )
        return self._client

    async def get(self, key: str):
        client = await self._get_client()
        val = await client.get(key)
        if val:
            return json.loads(val)
        return None

    async def set(self, key: str, value: dict, ttl: int = None):
        client = await self._get_client()
        ttl = ttl or settings.CACHE_TTL_SECONDS
        await client.setex(key, ttl, json.dumps(value, default=str))

    async def delete(self, key: str):
        client = await self._get_client()
        await client.delete(key)

    async def acquire_lock(self, key: str, ttl: int = 300) -> bool:
        """Distributed lock to prevent duplicate processing."""
        client = await self._get_client()
        return await client.set(f"lock:{key}", "1", nx=True, ex=ttl)

    async def release_lock(self, key: str):
        client = await self._get_client()
        await client.delete(f"lock:{key}")

    async def count(self, pattern: str) -> int:
        client = await self._get_client()
        keys = await client.keys(pattern)
        return len(keys)
