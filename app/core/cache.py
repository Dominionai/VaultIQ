import json
import logging
from typing import Any

from redis import Redis
from redis.exceptions import RedisError


logger = logging.getLogger(__name__)

CORPUS_VERSION_KEY = "corpus:version"


def get_corpus_version(redis_client: Redis) -> str:
    """Return the current version of the document corpus.

    The version goes into every cached answer key. Whenever a document is
    added, re-indexed or deleted we bump it, so stale answers can never be
    served after the underlying documents change.
    """

    try:
        return str(redis_client.get(CORPUS_VERSION_KEY) or 0)
    except RedisError:
        logger.warning("Cache unavailable while reading corpus version", exc_info=True)
        return "unavailable"


def bump_corpus_version(redis_client: Redis) -> None:
    """Invalidate every cached answer by moving to a new corpus version."""

    try:
        redis_client.incr(CORPUS_VERSION_KEY)
    except RedisError:
        logger.warning("Cache unavailable while bumping corpus version", exc_info=True)


def cache_get_json(redis_client: Redis, key: str) -> Any | None:
    """Read a JSON value from the cache. Cache errors count as a miss."""

    try:
        raw = redis_client.get(key)
    except RedisError:
        logger.warning("Cache read failed", exc_info=True)
        return None

    return json.loads(raw) if raw else None


def cache_set_json(
    redis_client: Redis,
    key: str,
    value: Any,
    ttl_seconds: int,
) -> None:
    """Write a JSON value to the cache. Cache errors are logged, not raised."""

    try:
        redis_client.set(key, json.dumps(value), ex=ttl_seconds)
    except RedisError:
        logger.warning("Cache write failed", exc_info=True)
