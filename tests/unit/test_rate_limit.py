import pytest
from fastapi import HTTPException
from redis.exceptions import RedisError

from app.core.rate_limit import enforce_rate_limit


def hit(redis_client, identifier="user-1", limit=3):
    enforce_rate_limit(
        redis_client,
        scope="test",
        identifier=identifier,
        limit=limit,
        window_seconds=60,
    )


def test_calls_within_the_limit_are_allowed(redis_client):
    for _ in range(3):
        hit(redis_client)


def test_call_over_the_limit_is_rejected_with_retry_after(redis_client):
    for _ in range(3):
        hit(redis_client)

    with pytest.raises(HTTPException) as exc_info:
        hit(redis_client)

    assert exc_info.value.status_code == 429
    assert int(exc_info.value.headers["Retry-After"]) >= 1


def test_limits_are_tracked_per_identifier(redis_client):
    for _ in range(3):
        hit(redis_client, identifier="alice")

    # Bob has not used any of his own allowance.
    hit(redis_client, identifier="bob")


def test_counter_always_has_an_expiry(redis_client):
    hit(redis_client)

    assert redis_client.ttl("ratelimit:test:user-1") > 0


def test_redis_outage_fails_open():
    class BrokenRedis:
        def pipeline(self, *args, **kwargs):
            raise RedisError("connection refused")

    # Must not raise: an outage should not block users.
    enforce_rate_limit(
        BrokenRedis(),
        scope="test",
        identifier="user-1",
        limit=1,
    )
