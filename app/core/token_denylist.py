from datetime import UTC, datetime
from typing import Any

from redis import Redis


def _key(jti: str) -> str:
    return f"denylist:jti:{jti}"


def revoke_token(redis_client: Redis, payload: dict[str, Any]) -> None:
    """Block a token until it would have expired anyway.

    JWTs are stateless, so "logout" means remembering the token id (jti)
    until its natural expiry. After that the entry removes itself.
    Tokens without a jti (issued before this feature) cannot be revoked.
    """

    jti = payload.get("jti")

    if not jti:
        return

    seconds_left = int(payload["exp"] - datetime.now(UTC).timestamp())

    if seconds_left > 0:
        redis_client.set(_key(jti), "1", ex=seconds_left)


def is_token_revoked(redis_client: Redis, payload: dict[str, Any]) -> bool:
    """Return True when this token was revoked by a logout."""

    jti = payload.get("jti")

    if not jti:
        return False

    return bool(redis_client.exists(_key(jti)))
