import time

from app.core.security import create_access_token, decode_access_token
from app.core.token_denylist import is_token_revoked, revoke_token


def test_new_token_is_not_revoked(redis_client):
    payload = decode_access_token(create_access_token(user_id=1))

    assert is_token_revoked(redis_client, payload) is False


def test_revoked_token_is_reported_revoked(redis_client):
    payload = decode_access_token(create_access_token(user_id=1))

    revoke_token(redis_client, payload)

    assert is_token_revoked(redis_client, payload) is True


def test_revoking_one_token_does_not_affect_another(redis_client):
    first = decode_access_token(create_access_token(user_id=1))
    second = decode_access_token(create_access_token(user_id=1))

    revoke_token(redis_client, first)

    assert is_token_revoked(redis_client, first) is True
    assert is_token_revoked(redis_client, second) is False


def test_each_token_gets_a_unique_id():
    first = decode_access_token(create_access_token(user_id=1))
    second = decode_access_token(create_access_token(user_id=1))

    assert first["jti"] != second["jti"]


def test_revocation_expires_with_the_token(redis_client):
    payload = decode_access_token(create_access_token(user_id=1))

    revoke_token(redis_client, payload)

    ttl = redis_client.ttl(f"denylist:jti:{payload['jti']}")
    assert 0 < ttl <= payload["exp"] - time.time() + 1


def test_token_without_jti_cannot_be_revoked(redis_client):
    payload = {"sub": "1", "exp": int(time.time()) + 60}

    revoke_token(redis_client, payload)

    assert is_token_revoked(redis_client, payload) is False
