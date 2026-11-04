from functools import lru_cache

import redis

from app.core.config import settings


@lru_cache
def get_redis() -> redis.Redis:
    """Return one shared Redis client (connections are pooled internally).

    decode_responses=True means we work with str instead of bytes.
    The short timeouts stop a slow Redis from hanging every request.
    """
    return redis.Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_timeout=2,
        socket_connect_timeout=2,
        health_check_interval=30,
    )
