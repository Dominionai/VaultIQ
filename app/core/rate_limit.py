import logging

from fastapi import HTTPException, status
from redis import Redis
from redis.exceptions import RedisError


logger = logging.getLogger(__name__)


def enforce_rate_limit(
    redis_client: Redis,
    *,
    scope: str,
    identifier: str,
    limit: int,
    window_seconds: int = 60,
) -> None:
    """Allow at most `limit` calls per `window_seconds` for one identifier.

    This is a fixed-window counter. SET ... NX creates the key with an
    expiry only if it does not exist yet, INCR counts the call, and TTL
    tells us how long the caller must wait. All three run in one
    transaction, so a crash can never leave a counter without an expiry.

    If Redis is down we fail open: a cache outage should not take the whole
    API down. Authentication still protects every route.
    """

    key = f"ratelimit:{scope}:{identifier}"

    try:
        pipe = redis_client.pipeline(transaction=True)
        pipe.set(key, 0, ex=window_seconds, nx=True)
        pipe.incr(key)
        pipe.ttl(key)
        _, count, ttl = pipe.execute()
    except RedisError:
        logger.warning("Rate limiter unavailable, allowing request", exc_info=True)
        return

    if count > limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please slow down and try again shortly.",
            headers={"Retry-After": str(max(int(ttl), 1))},
        )
