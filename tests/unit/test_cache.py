from redis.exceptions import RedisError

from app.core.cache import (
    bump_corpus_version,
    cache_get_json,
    cache_set_json,
    get_corpus_version,
)


class BrokenRedis:
    def get(self, *args, **kwargs):
        raise RedisError("down")

    def set(self, *args, **kwargs):
        raise RedisError("down")

    def incr(self, *args, **kwargs):
        raise RedisError("down")


def test_json_round_trip(redis_client):
    cache_set_json(redis_client, "k", {"answer": "42", "n": [1, 2]}, 60)

    assert cache_get_json(redis_client, "k") == {"answer": "42", "n": [1, 2]}


def test_missing_key_is_a_miss(redis_client):
    assert cache_get_json(redis_client, "missing") is None


def test_cache_entries_expire(redis_client):
    cache_set_json(redis_client, "k", {"a": 1}, 30)

    assert 0 < redis_client.ttl("k") <= 30


def test_corpus_version_starts_at_zero_and_increases(redis_client):
    assert get_corpus_version(redis_client) == "0"

    bump_corpus_version(redis_client)
    bump_corpus_version(redis_client)

    assert get_corpus_version(redis_client) == "2"


def test_cache_failures_never_raise():
    broken = BrokenRedis()

    assert cache_get_json(broken, "k") is None
    cache_set_json(broken, "k", {"a": 1}, 10)
    bump_corpus_version(broken)
    assert get_corpus_version(broken) == "unavailable"
